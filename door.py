"""
The door: remote-unlock an EZVIZ DL05 after a check-in.

Ported from the standalone `unlock_dl05_fast.py`, and it keeps that script's
one real insight -- **the cloud protocol needs exactly two calls**:

    PUT .../DoorLockMgr/QueryRemoteUnlockRandomCode  -> randomCode
    PUT .../DoorLockMgr/RemoteUnlockReq              bindCode + randomCode

The two the script learned to avoid are the ones that make the difference
with a client standing at the counter: a login on every run (the library
refreshes only on a real 401, so the cached session is used as-is), and a
`get_terminals()` lookup for the bind code (stable, so it is cached in a
file beside the token and re-fetched only when missing or rejected). Warm
path: two round trips, not four.

--------------------------------------------------------------------------
**The door is a step after the check-in, never a gate on it.** By the time
anything here runs, the slot is spent and the attendance is written. If the
unlock fails, nothing is lost and nothing is inconsistent -- reception opens
the door by hand, exactly as they did before this existed. Every failure
therefore comes back as `ok=False` with a sentence, and `open_door()` does
not raise: an exception on this path would turn a recorded check-in into a
500 on the kiosk.

**Outbound only.** The laptop calls EZVIZ's cloud, which calls the lock. So
`server.py` keeps binding to 127.0.0.1 and the no-authentication model is
untouched -- nothing connects *to* this machine, there is no port to
forward and no LAN exposure. That is a deliberate departure from the Pi
design CLAUDE.md used to describe, which would have needed the server on
the LAN.

**It depends on the internet**, which is the cost and is worth stating
plainly next to the rule that reception stays on SQLite precisely so the
app keeps working without it. The door is the one feature that cannot; when
the line is down the lock's own keypad, fingerprint and key all still work,
and the verdict is still on screen.

Standard library plus `pyezvizapi`, which is imported **inside** the
functions on purpose. It needs Python 3.12, so requirements.txt installs it
under a version marker and a 3.11 machine legitimately has no door: a
module-level import would turn that into an app that will not start at all.
"""

from __future__ import annotations

import base64
import json
import os
import stat
import time

import config

# The one the DL05 accepts for a phone-less remote unlock.
REMOTE_UNLOCK_TYPE = "unLinkIPC"

# Which lock on the device. The academy's DL05 is one lock, and the server's
# own schema (seen in a rejection body) defaults this to 1 with a minimum of
# 1 -- a 0 is refused by name, which is how that was established.
LOCK_NO = 1

# Long enough for two cloud round trips on a slow line, short enough that a
# receptionist is not left watching a spinner before reaching for the latch.
TIMEOUT_S = 12


# ---------------------------------------------------------------- settings
def configured() -> bool:
    """
    Is there a lock to talk to?

    One question with one answer: the serial. There is no DOOR_BACKEND
    switch, because "is a lock set up" is already answered by whether the
    academy put the settings in `.env`, and two switches for one fact
    eventually disagree. No serial means the kiosk shows no door line and no
    button, which is exactly how it behaved before any of this existed.
    """
    return bool(config.ezviz_serial())


def library_installed() -> bool:
    """
    Can this interpreter import `pyezvizapi` at all?

    Separate from `configured()`, which is only the serial, because the two
    failures read identically from the kiosk and have nothing in common. And
    asked here rather than inferred from a `pip show`: the answer that
    matters is the one the interpreter running the app gives, and those two
    came apart on the machine this was reported from -- a package installed
    into the base interpreter's site-packages, reported as present by the
    `pip` first on PATH, invisible to the venv the app runs in.
    """
    try:
        import pyezvizapi  # noqa: F401
    except ImportError:
        return False
    return True


def _bind_file(serial: str = "") -> str:
    """
    The one this app writes: beside the canonical session file.

    **With a serial, a file of that lock's own.** There is one account, one
    session and one bind -- and that held while there was one lock. Two locks
    can want different terminals (see `_fetch_bind_code`), so a single cached
    bind cannot serve both: writing the terminal that opens one would make
    the other fail on its next unlock. The shared file stays the default and
    what the sign-in script writes; a per-lock file is only created when a
    lock turns out to need a terminal the shared one does not name.
    """
    base = config.ezviz_token_file() + ".bind"
    return f"{base}.{serial}" if serial else base


def bind_paths() -> list[str]:
    """
    Where to look for the cached terminal bind, canonical first.

    `.bind` is named after the session it belongs to, and the standalone
    script writes `<its own token file>.bind` -- so a machine where somebody
    copied both files in beside the launcher has the pair sitting together
    there, not beside the database. Looking only beside the canonical path
    would make the app re-fetch a bind the script had already proven, and
    pick a different terminal while doing it (see `_fetch_bind_code`).

    Read-only but the first, exactly like `token_paths()`: a bind fetched
    here is written to `_bind_file()`, so the two converge.
    """
    return [p + ".bind" for p in token_paths()]


def _save(path: str, text: str) -> None:
    """0600, because both of these files grant door access."""
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    try:
        os.chmod(path, stat.S_IRUSR | stat.S_IWUSR)
    except OSError:
        # Windows and some network drives do not carry POSIX modes. The file
        # is still beside academy.db on a machine behind the counter, which
        # is the same protection the database itself has.
        pass


def token_paths() -> list[str]:
    """
    Where to look for the cached session: the real name, then the one
    Windows leaves you with.

    `config.ezviz_token_file()` is the canonical path and the only one
    anything here *writes* -- but the file arrives on the reception machine
    by hand, and on Windows a name beginning with a dot is genuinely hard to
    produce: Explorer refuses a rename to ".ezviz_token.json" outright, and
    with known extensions hidden a copied file can end up as
    ".ezviz_token.json.txt" with nothing on screen to show it. Either way
    the app reports "no session is saved on this computer" while somebody is
    looking straight at the file they just copied in.

    So a dot-less `ezviz_token.json` beside it is read as a fallback. It is
    deliberately read-only: the first unlock writes the canonical name in
    the `finally` below, which from then on wins here, so the two converge
    rather than drifting. The canonical path is always first, and the same
    fallback applies to a path named in `EZVIZ_TOKEN_FILE` -- Windows
    mangles that name exactly as readily, and one rule is better than two.

    **And the folder the app was started from**, for the same practical
    reason one step along: `unlock_dl05_fast.py` defaults its session to
    `./.ezviz_token.json`, so on a machine where somebody has run that
    script -- which is how the first session gets minted at all -- the file
    is sitting wherever they ran it. In a source checkout that is this same
    folder and the extra entry costs nothing; for a packaged build it is
    the difference between "the script opens the door and the app does not"
    and the app finding the session the script just saved.

    Every entry is read-only but the first. `open_door()`'s `finally`
    always writes `config.ezviz_token_file()`, so a session found anywhere
    else is copied to the canonical place on the first unlock that uses it,
    and the list stops mattering from then on.
    """
    out = []
    for folder, base in _candidates():
        for name in (base, base.lstrip(".")):
            path = os.path.join(folder, name)
            if path not in out:
                out.append(path)
    return out


def _candidates():
    """(folder, filename) pairs, canonical first. See token_paths()."""
    named = config.ezviz_token_file()
    folder, base = os.path.split(named)
    pairs = [(folder, base)]
    launched = config.launch_dir()
    if launched != folder:
        pairs.append((launched, base))
    return pairs


def _load_token() -> dict | None:
    return (_read_token() or (None, None))[0]


def _read_token():
    """The cached session and the path it came from, or None."""
    for path in token_paths():
        try:
            with open(path, encoding="utf-8") as fh:
                return json.load(fh), path
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            continue
    return None


def session_expiry(token: dict = None):
    """
    When the cached session stops being accepted, as an epoch, or None when
    that cannot be read.

    **The session is a JWT and its expiry is in the clear**, so this is a
    base64 decode of the middle segment and no verification of anything --
    EZVIZ signs it and only EZVIZ checks it. Nothing here treats the answer
    as authority; it exists so that a session which died months ago can be
    *said* rather than discovered as "Could not reach EZVIZ" with a client
    at the counter.

    Fails soft, every step of the way: a token shape this does not
    recognise returns None and the caller says nothing, which is exactly
    what happened before this existed. The alternative -- guessing -- would
    put "your session expired" on a screen for a session that is fine.
    """
    token = token if token is not None else _load_token()
    if not token:
        return None
    raw = token.get("session_id")
    if not isinstance(raw, str):
        return None
    parts = raw.split(".")
    if len(parts) != 3:
        return None
    try:
        body = parts[1]
        body += "=" * (-len(body) % 4)          # JWT base64 drops the padding
        exp = json.loads(base64.urlsafe_b64decode(body)).get("exp")
    except Exception:                                     # noqa: BLE001
        return None
    return exp if isinstance(exp, (int, float)) else None


def session_file() -> str:
    """
    Which of `token_paths()` the session is actually being read from, or "".

    The one question the kiosk's "no session is saved on this computer"
    cannot answer and that settles every report of "the standalone script
    opens the door and the app does not": they are either reading the same
    file or they are not. `GET /api/access/door` returns it.
    """
    found = _read_token()
    return found[1] if found else ""


def bind_file_in_use() -> str:
    """Which of `bind_paths()` holds a bind, "env" for EZVIZ_BIND_CODE, or
    "". The path, never the code -- a bind grants door access."""
    if (os.environ.get("EZVIZ_BIND_CODE") or "").strip():
        return "env"
    for path in bind_paths():
        try:
            with open(path, encoding="utf-8") as fh:
                if fh.read().strip():
                    return path
        except (FileNotFoundError, OSError):
            continue
    return ""


def _via_file(serial: str) -> str:
    """
    Which rung last opened *this* lock, remembered beside its bind.

    The bind cache only helps a lock that a bind opens. `BK5433491` is opened
    by the library's own call instead, so without this every press of Open
    Studio 2 would pay two refusals and a terminal lookup before reaching the
    rung that works -- five round trips with somebody at the counter, where
    this whole module is built around two.

    Named under `.bind.` deliberately: `.gitignore` already covers that whole
    family, and the last thing this section needs is another file it does not
    match. This one holds a label rather than a credential, but it belongs to
    the same set.
    """
    return _bind_file(serial) + ".via"


def _load_via(serial: str) -> str:
    """The remembered rung, or "" -- a missing or unreadable file is simply
    no memory, never an error: it is a shortcut, not a requirement."""
    try:
        with open(_via_file(serial), encoding="utf-8") as fh:
            return fh.read().strip()[:40]
    except Exception:                                     # noqa: BLE001
        return ""


def _load_bind(serial: str = "") -> str | None:
    named = (os.environ.get("EZVIZ_BIND_CODE") or "").strip()
    if named:
        return named
    # This lock's own bind first, where one was proven necessary.
    paths = ([_bind_file(serial)] if serial else []) + bind_paths()
    for path in paths:
        try:
            with open(path, encoding="utf-8") as fh:
                found = fh.read().strip()
        except (FileNotFoundError, OSError):
            continue
        if found:
            return found
    return None


# ------------------------------------------------- no session to unlock with
# Two states, not one, and they need different things done about them.
#
# A packaged build is handed the serial and never the session -- the serial
# identifies a device, the session opens a door -- so the file is copied in
# beside the database by hand. Which means the commonest way to arrive here
# is a build somebody has just installed and not copied it into yet, and the
# only sentence this used to have ("run the unlock script once to sign in")
# named the wrong remedy for it: the session usually already exists, on the
# machine it was signed in on.
#
# The other state is a file that is there and cannot be read -- truncated,
# half-copied, wrong permissions. `_load_token()` answers None to both, so
# the existence check is what tells them apart.
_MISSING = (
    "No EZVIZ session is saved on this computer — copy .ezviz_token.json in "
    "beside the database or beside what you launched, or run the unlock "
    "script once to sign in. Open the door by hand for now",
    "no session file at {path}, and no EZVIZ_EMAIL/EZVIZ_PASSWORD to sign "
    "in with")
_UNREADABLE = (
    "The saved EZVIZ session could not be read — copy .ezviz_token.json in "
    "again beside the database. Open the door by hand for now",
    "{path} is there but is not readable JSON")


def _no_session() -> tuple[str, str]:
    """The sentence for the screen and the one for the log, as a pair."""
    there = [p for p in token_paths() if os.path.exists(p)]
    pair = _MISSING if not there else _UNREADABLE
    # Name what was actually found when something was: "unreadable" about a
    # file at a path that holds nothing is the sentence that wastes an hour.
    # And name *every* place that was looked in when nothing was, because the
    # file is usually sitting in one of the others -- which is the hour this
    # already cost once.
    where = there[0] if there else " or ".join(token_paths())
    return pair[0], pair[1].format(path=where)


def session_problem() -> str:
    """
    Why this machine could not unlock anything yet, or "" when it can.

    The startup banner's half of the question above, so the two cannot
    drift. It exists because the launchers cannot answer it for the machine
    that matters: the reception laptop double-clicks a binary, so a check
    living in `start.sh` or `START.bat` is a check that never runs there,
    and the first anyone hears of a missing session is an amber line under a
    client's verdict with the client standing at the counter.

    A source checkout with EZVIZ_EMAIL/EZVIZ_PASSWORD in `.env` can sign in
    for itself, so a missing file is not a problem there and this says
    nothing -- the same condition `_client()` falls through on.
    """
    token = _load_token()
    if token:
        # **A session that is present and dead is not the same as one that
        # is present and good**, and this used to answer "" for both. The
        # academy's own laptop ran for nearly three months on a session that
        # had expired in October: the banner said "using the EZVIZ session
        # in ..." every morning, the kiosk said "Could not reach EZVIZ", and
        # nothing anywhere named the one fact that explains both.
        #
        # It is a warning rather than a refusal: the library renews from the
        # refresh token on a real 401, so an expired session is often still
        # workable -- and when it is not, this is the sentence that says why.
        exp = session_expiry(token)
        if exp and exp < time.time():
            when = time.strftime("%d %b %Y", time.localtime(exp))
            return (f"the saved EZVIZ session expired on {when} -- if the "
                    f"door stops opening, sign in again with the unlock "
                    f"script and copy {config.ezviz_token_file()} back in")
        return ""
    if os.environ.get("EZVIZ_EMAIL") and os.environ.get("EZVIZ_PASSWORD"):
        return ""
    return _no_session()[1]


# ---------------------------------------------------------------- the calls
def _client():
    """
    A client from the cached session, without a network refresh.

    A missing token falls back to a password login, which is the only path
    that can prompt for an SMS code -- and cannot, here, because nothing is
    attached to a console. So it is attempted without one and fails with a
    sentence saying to run the standalone script once, which is where an
    interactive first login belongs.
    """
    from pyezvizapi import EzvizClient

    token = _load_token()
    if token:
        # **The account is handed over beside the token, and that one
        # argument is what lets a dead session recover.** The library
        # refreshes from the refresh token on a real 401 -- but when the
        # refresh token is *itself* rejected it re-raises unless the client
        # was given an account to fall back to, which is exactly
        #
        #     Token expired, Login with username and password required:
        #     {"meta":{"code":403, ...}}
        #
        # the sentence the academy's laptop hit after its session had been
        # dead for three months. Nothing here makes a network call, so the
        # warm path is still the two round trips it is supposed to be.
        #
        # A packaged build has no password baked (deliberately -- see the CI
        # note in Files), so there it passes None and behaves exactly as
        # before. A fallback login can still want an SMS code and there is no
        # console to type one into; that raises, is reported as a sentence,
        # and the remedy is scripts/ezviz_signin.py.
        return EzvizClient(os.environ.get("EZVIZ_EMAIL") or None,
                           os.environ.get("EZVIZ_PASSWORD") or None,
                           config.ezviz_region(),
                           token=token, timeout=TIMEOUT_S)

    email = os.environ.get("EZVIZ_EMAIL")
    password = os.environ.get("EZVIZ_PASSWORD")
    if not (email and password):
        plain, technical = _no_session()
        raise DoorTrouble(plain, technical)
    client = EzvizClient(email, password, config.ezviz_region(),
                         timeout=TIMEOUT_S)
    client.login()
    _save(config.ezviz_token_file(), json.dumps(client._token))
    return client


def terminals(client) -> list[dict]:
    """
    Every usable bound terminal on the account, normalised.

    `{"sign", "user_id", "name", "last", "is_me"}` per terminal; the bind a
    lock is told the unlock came from is `sign + user_id`.

    **One list, because two readers would eventually disagree about what a
    terminal is.** `_fetch_bind_code()` below picks one of these by rule and
    `scripts/ezviz_unlock_probe.py` walks all of them against a lock that
    refuses the rule's answer -- and a probe that normalised the list its own
    way could prove a bind the app would then never choose, which is the
    script-opens-it-and-the-app-does-not shape this module keeps meeting.

    Read-only, one round trip, and it never returns a bind: the caller
    assembles that from the two halves.
    """
    mine = (client._token or {}).get("feature_code")
    out = []
    for t in client.get_terminals().get("terminals", []):
        sign = str(t.get("sign") or "").strip()
        user_id = str(t.get("userId") or "").strip()
        if not sign or not user_id:
            continue
        out.append({
            "sign": sign, "user_id": user_id,
            "name": str(t.get("name") or t.get("terminalName") or user_id),
            "last": str(t.get("lastModifytime") or t.get("lastModifyTime") or ""),
            "is_me": sign == mine,
        })
    return out


def ranked(valid: list[dict]) -> list[dict]:
    """
    Every usable terminal, likeliest to open a lock first.

    Real phones newest-first, then the rest -- this integration's own
    terminal and any named `hassio`, which is a Home Assistant integration
    rather than a phone. A lock refuses a bind naming either exactly as it
    refuses one naming us, which is why they sort last; they are **kept**
    rather than dropped, because a door that might open beats one that
    cannot.

    **One list, so the pick and the fallback cannot disagree about what a
    phone is** -- and that disagreement was the whole of why the academy's
    second lock stayed shut. The pick took the newest real phone and the
    fallback took "the newest terminal of all", so the only way the two
    could ever differ was the fallback choosing one of the terminals the
    pick had deliberately excluded as unusable. On an account whose newest
    terminal is a Home Assistant one, that is exactly what happened: the
    fallback asked the lock to accept `Hassio`, was refused with the same
    `0x00018014` as before, and the phone that *does* open it was never
    reachable at all -- there was no rung left that could name a second
    real phone. Ordering the whole list once is what gives the fallback
    somewhere useful to go.
    """
    phone = [t for t in valid
             if not t["is_me"] and t["name"].casefold() != "hassio"]
    rest = [t for t in valid
            if t["is_me"] or t["name"].casefold() == "hassio"]
    return (sorted(phone, key=lambda t: t["last"], reverse=True)
            + sorted(rest, key=lambda t: t["last"], reverse=True))


def _fetch_bind_code(client, strategy: str = "phone", skip: str = "") -> str:
    """
    The terminal bind (a phone's `sign` + `userId`), looked up and cached.

    The lock treats a remote unlock as coming from a bound phone, so one has
    to be named. `EZVIZ_TERMINAL` picks it by name; otherwise `ranked()`
    decides, and `strategy="newest"` asks for the next one down that list
    rather than for a different rule -- `skip` is the bind already refused.
    """
    valid = terminals(client)
    if not valid:
        raise DoorTrouble(
            "No phone is linked to the EZVIZ account — open the EZVIZ app on "
            "the academy's phone once; open the door by hand for now",
            "get_terminals returned no usable terminal")

    # **The name filter applies to the ordinary pick, never to the fallback.**
    # `EZVIZ_TERMINAL` names one terminal, so honouring it on a retry whose
    # entire purpose is to name a *different* one returns the same bind --
    # which is the no-op this retry was changed to stop being. A lock that
    # refuses the named terminal is exactly the case the fallback exists for.
    wanted = ((os.environ.get("EZVIZ_TERMINAL") or "").strip()
              if strategy != "newest" else "")
    if wanted:
        hits = [t for t in valid if wanted.casefold() in t["name"].casefold()]
        if not hits:
            raise DoorTrouble(
                "The door is set up for a phone that is not linked any more "
                "— open the door by hand",
                f"EZVIZ_TERMINAL={wanted!r} matched no bound terminal")
        chosen = max(hits, key=lambda t: t["last"])
    else:
        order = ranked(valid)
        if strategy == "newest":
            # **The next terminal down, not a second rule.** `BK5433491`
            # refuses the newest real phone's bind and opens on the one
            # after it -- watched at the lock, twice, through
            # `scripts/ezviz_unlock_probe.py`, which is the only authority
            # there is for whether a bolt moved. So the useful second guess
            # is "another phone", and what it must not be is a terminal
            # `ranked()` has already sorted to the bottom as unusable.
            #
            # Returning the bind it was given when nothing is left is
            # deliberate: `_ladder()` reads that as "same bind" and reports
            # the rung as skipped rather than spending a round trip on a
            # refusal already had.
            rest = [t for t in order if t["sign"] + t["user_id"] != skip]
            chosen = (rest or order)[0]
        else:
            chosen = order[0]
    return chosen["sign"] + chosen["user_id"]


class DoorTrouble(Exception):
    """
    A failure with two faces: one for the receptionist, one for the log.

    This project's rule is that a refusal is a sentence somebody can read
    aloud and act on, and that technical detail goes somewhere the screen
    does not show. The door needs both -- "the lock did not open" is what
    reception acts on, and "code 10002 device offline" is what tells the
    next person why, weeks later.
    """

    def __init__(self, plain: str, technical: str = ""):
        super().__init__(plain)
        self.plain = plain
        self.technical = technical


def _checked(resp: dict, what: str) -> dict:
    """
    EZVIZ answers a rejection with HTTP 200 and a code in the body, so the
    library does not raise and a failed unlock would otherwise read as a
    success. Every response goes through here.
    """
    meta = resp.get("meta") or {}
    if meta.get("code") != 200:
        more = (meta.get("moreInfo") or {}).get("msgDetail", "")
        raise DoorTrouble(
            "The lock did not open — open the door by hand",
            f"{what} refused: code {meta.get('code')} "
            f"{meta.get('message', '')} {more}".strip())
    return resp


def _response_of(exc: BaseException):
    """
    The HTTP response behind an exception, wherever the library put it.

    **`pyezvizapi` raises `raise HTTPError from err` — its own exception
    class, with no arguments and no `response` attribute.** The response is
    on `err`, reachable only as `__cause__`; the library's own
    `_http_error_status()` reads it exactly that way. An earlier version of
    `_sent()` below looked at `exc.response` alone, found nothing and
    re-raised, so a lock's refusal still reached `open_door()`'s catch-all:
    the kiosk went on blaming the internet, the bind fallback went on never
    running, and the console line came out as a bare

        Door: Studio 2 did not open -- HTTPError:

    with nothing after the colon, because that exception carries no message
    either. The chain is walked rather than stepped once (a `from` can
    nest) and bounded (a cycle in `__cause__` would hang the one path that
    must never do anything but answer). A genuine network failure has a
    `response` of None the whole way down, so it still falls through to the
    catch-all and still reads as the internet — because then it is.
    """
    seen = 0
    while exc is not None and seen < 5:
        resp = getattr(exc, "response", None)
        if resp is not None:
            return resp
        exc = exc.__cause__ or exc.__context__
        seen += 1
    return None


def _sent(client, path: str, body: dict, what: str) -> dict:
    """
    One request, with a refusal that arrives as an HTTP error turned into a
    DoorTrouble rather than left to the catch-all.

    `_checked()` above covers a rejection sent as HTTP 200 with a code in
    the body. **A lock can also refuse with 400**, the reason in the body
    just the same —

        {"meta":{"code":98324,"message":"manage failed!",
         "moreInfo":{"deviceMeta":{"code":"0x00018014"}}}}

    — and the library raises before `_checked()` can read any of it. That
    landed in `open_door()`'s `except Exception`, so the kiosk said "could
    not reach EZVIZ, check the internet" about a lock that had answered in
    30ms, and the bind fallback — which catches DoorTrouble — never ran. A
    genuine network failure has no response at all and is re-raised, so it
    still reads as the internet, because then it is.
    """
    try:
        return _checked(client._request_json("PUT", path, json_body=body), what)
    except DoorTrouble:
        raise
    except Exception as exc:                              # noqa: BLE001
        resp = _response_of(exc)
        if resp is None:
            raise
        try:
            detail = (resp.text or "")[:500]
        except Exception:                                 # noqa: BLE001
            detail = ""
        raise DoorTrouble(
            "The lock did not open — open the door by hand",
            f"{what} refused: HTTP {getattr(resp, 'status_code', '?')} "
            f"{detail}".strip()) from exc


def _unlock(client, serial: str, bind_code: str,
            lock_type: str = REMOTE_UNLOCK_TYPE) -> None:
    """
    The two-call fast path, on the route the device declares.

    `lock_type` is an argument only so `scripts/ezviz_unlock_probe.py` can
    send this exact payload *without* `type` against a lock that refuses it
    with one -- a combination nothing has tried, since the shapes that omit
    `type` are the library's and those send no one-time code either. The
    app's own callers never pass it; the default is what opens Studio 2.
    """
    base = f"/v3/iot-feature/action/{serial}/DoorLock/0/DoorLockMgr"
    got = _sent(client, f"{base}/QueryRemoteUnlockRandomCode", {"value": {}},
                "The one-time code request")
    random_code = (got.get("data") or {}).get("randomCode")
    if not random_code:
        raise DoorTrouble("The lock did not open — open the door by hand",
                          f"no randomCode in {got}")
    _sent(client, f"{base}/RemoteUnlockReq", {
        "value": {"unLockInfo": {
            "bindCode": bind_code, "randomCode": random_code,
            **({"type": lock_type} if lock_type else {}),
            "userName": os.environ.get("EZVIZ_EMAIL") or "",
        }}}, "The unlock")


class _Skip(Exception):
    """A rung with nothing left to vary. Not a refusal, so it is not reported
    as one -- it is named in the attempt list and the ladder moves on."""


def _library_unlock(client, serial: str, **shape) -> None:
    """
    The library's own `remote_unlock()`, which is what opened the second lock.

    **The URL is identical to `_unlock()`'s** -- `API_ENDPOINT_IOT_ACTION` +
    serial + `/DoorLock/0` + `API_ENDPOINT_REMOTE_UNLOCK` is exactly the path
    above -- so everything that differs is in the body, and five things do:

    | field | here | `_unlock()` |
    |---|---|---|
    | wrapper | `{"unLockInfo": ...}` | `{"value": {"unLockInfo": ...}}` |
    | `userName` | the bind's **own terminal name** | `EZVIZ_EMAIL` |
    | `randomCode` | absent | the one-time code |
    | `lockNo` | explicit | absent (the schema defaults it to 1) |
    | `streamToken` | `""` | absent |

    Which of those the lock cares about is not known from here, and guessing
    one at a time is what the last two rounds were.

    **It has never been shown to open anything**, and that sentence replaces
    one claiming the opposite. What was accepted against the real lock was
    this call on the library's *own* default route (`Video`/`1`) -- see the
    note on `_LIBRARY_SHAPES` below -- and that acceptance was the cloud
    taking a request for a resource the lock does not use as its door, with
    the bolt never moving. On the route the device declares it is refused
    like everything else so far, so it stays as a rung of last resort
    because it is cheap to try, not because it is known to work.

    `userName` is the interesting one. `get_latest_terminal_bind()` returns
    the bind **and** that terminal's name together, so here the two always
    describe the same terminal; `_unlock()` pairs whichever bind it has with
    the account's email address, which is not a terminal at all.

    `terminal_filter_name=None` asks for the newest terminal whatever it is
    called, rather than the library's default of `Hassio`: on this account
    they are the same terminal, and a name works only until somebody renames
    it.
    """
    try:
        client.remote_unlock(
            serial,
            os.environ.get("EZVIZ_EMAIL") or "mb-ballet",   # only a fallback
            LOCK_NO,
            terminal_filter_name=None,
            **shape)
    except DoorTrouble:
        raise
    except Exception as exc:                              # noqa: BLE001
        resp = _response_of(exc)
        if resp is None:
            raise
        try:
            detail = (resp.text or "")[:500]
        except Exception:                                 # noqa: BLE001
            detail = ""
        raise DoorTrouble(
            "The lock did not open \u2014 open the door by hand",
            f"the library's unlock refused: HTTP "
            f"{getattr(resp, 'status_code', '?')} {detail}".strip()) from exc


# The library's call in the shapes worth trying, warmest first, keyed because
# which one opened a lock is remembered per lock.
#
# **Both address the route the device itself declares**, `DoorLock`/`0` from
# the lock's own `resourceInfos`, and differ only in whether `type` is sent.
#
# **A third shape used to sit here and it was a lie.** `library-plain` passed
# `resource_id=None`, which lets the library fall back to its own default
# route of `Video`/`1` -- a resource `BK5433491` does not use as its door. The
# cloud answered `meta.code 200`, `_ensure_ok()` was satisfied, `open_door()`
# reported success and **the bolt never moved**: the kiosk said STUDIO 2
# OPENED for weeks over a lock that had never once opened. It was worse than
# useless, because succeeding made it the rung `_via_file()` remembered, so
# every later press went straight back to it and the two shapes above were
# never reached again.
#
# The lesson is the one this module is built on and it had to be learnt
# twice: **a 200 is the cloud accepting a request, not a door opening.**
# There is no feedback from the lock, so the only defence is to address the
# route the device declares and nothing else. Do not add a rung on a route
# the lock's own `resourceInfos` does not name, however well it answers.
_LIBRARY_SHAPES = (
    ("library", "the library's own unlock",
     {"resource_id": "DoorLock", "local_index": "0",
      "lock_type": REMOTE_UNLOCK_TYPE}),
    ("library-notype", "the library's own unlock with no type",
     {"resource_id": "DoorLock", "local_index": "0", "lock_type": None}),
)


def _ladder(client, serial: str, bind_code: str):
    """
    How to try to open this lock, in order, warmest first.

    Each rung raises `DoorTrouble` when the lock refuses it and `_Skip` when
    there is nothing for it to do. The ladder exists because the academy's
    two locks do not accept the same thing (see the table in CLAUDE.md) and
    no single rule covers both -- so the answer is to try, remember, and
    **say what was tried**, which is the half that was missing: a refusal
    naming no attempt is why "it still does not open" could not be taken
    further than the sentence it came with.
    """
    def library(key, shape):
        def run():
            # **Asked for rather than assumed.** A library that renamed or
            # dropped this would otherwise raise AttributeError straight
            # past every DoorTrouble handler into the catch-all, and every
            # lock in the academy would start reporting "check the
            # internet" -- the failure this whole section exists to stop
            # naming for things that are not it.
            if not callable(getattr(client, "remote_unlock", None)):
                raise _Skip("pyezvizapi has no remote_unlock")
            _library_unlock(client, serial, **shape)
            _save(_via_file(serial), key)
        return run

    # What opened this lock last time goes first, so a lock the library's
    # call opens is still two round trips rather than five.
    remembered = "" if os.environ.get("EZVIZ_BIND_CODE") else _load_via(serial)
    for key, label, shape in _LIBRARY_SHAPES:
        if key == remembered:
            yield f"{label} (remembered)", library(key, shape)
            break

    yield "the bind we hold", lambda: _unlock(client, serial, bind_code)

    # Pinned by hand in .env: that is a statement, so nothing varies it.
    if os.environ.get("EZVIZ_BIND_CODE"):
        return

    def newest():
        # **A different terminal, not the same one again.** This used to
        # re-run the same rule over the same list and re-pick the identical
        # bind, so it could not succeed and only spent a round trip.
        fallback = _fetch_bind_code(client, "newest", skip=bind_code)
        if fallback == bind_code:
            raise _Skip("same bind")
        _unlock(client, serial, fallback)
        # Against *this* lock, so the other goes on using what works for it.
        _save(_bind_file(serial), fallback)

    yield "another phone's bind", newest
    for key, label, shape in _LIBRARY_SHAPES:
        if key != remembered:                 # already tried, first, above
            yield label, library(key, shape)


# ---------------------------------------------------------------- the door
def open_door(serial: str = None, where: str = None) -> dict:
    """
    Unlock a door. Returns {"ok", "detail", "ms"} and never raises.

    `detail` is the whole sentence a receptionist reads, and it ends in what
    to do — the same rule the deny messages follow. `technical` is the code
    or exception behind it and is deliberately a separate field: the kiosk
    never shows it, the route logs it, and weeks later it is the only thing
    that explains why.

    **Which lock is an argument now that the academy has two rooms.** The
    caller resolves it — `access.door_target()` turns a session or a studio
    into a serial — because that is a question about the timetable and this
    module knows nothing but EZVIZ. `serial` left out falls back to the one
    in `.env`, which is the whole configuration of a one-room install and
    what every existing one still has.

    `where` is the room's name, used only to say which door opened. With
    two of them "Door opened" is no longer the whole answer: reception is
    being told to stop watching one of two corridors.

    Everything below the serial is unchanged and shared: one EZVIZ account,
    one cached session, one bind. Two locks on one account is the ordinary
    arrangement and the only thing that differs between them is the serial
    in the unlock payload.
    """
    t0 = time.perf_counter()

    def done(ok, detail, technical="", via=""):
        # **`via` names the rung that opened it**, and a success carrying
        # nothing is how a door that never opened went on reporting that it
        # had. The kiosk shows `detail` and nothing else, as before; this is
        # for the console, which until now printed on failure only -- so
        # success, the one outcome that can be wrong without saying so, was
        # also the one outcome that recorded nothing.
        return {"ok": ok, "detail": detail, "technical": technical,
                "via": via,
                "ms": int((time.perf_counter() - t0) * 1000)}

    # **The `.env` fallback applies only when no room was named.** `where`
    # being set means the caller resolved a room, and access.door_target()
    # has already applied whatever fallback that room is entitled to -- so
    # a serial of None there means "no lock on this door", and falling back
    # here would open a *different* room's. Without a room this is the
    # argument-free call a one-room install makes, and `.env` is the answer.
    serial = serial or (None if where else config.ezviz_serial())
    if not serial:
        return done(False,
                    f"No lock is set up for {where} — open the door by hand"
                    if where else "No door is set up")

    try:
        client = _client()
    except ImportError as exc:
        return done(False,
                    "The door software is not installed on this laptop — "
                    "open the door by hand", str(exc))
    except DoorTrouble as exc:
        return done(False, exc.plain, exc.technical)
    except Exception as exc:                              # noqa: BLE001
        return done(False,
                    "Could not reach EZVIZ — check the internet, and open "
                    "the door by hand",
                    f"{exc.__class__.__name__}: {exc}")

    try:
        bind_code = _load_bind(serial)
        if not bind_code:
            bind_code = _fetch_bind_code(client)
            _save(_bind_file(), bind_code)

        tried, refusal, won = [], None, ""
        for label, rung in _ladder(client, serial, bind_code):
            try:
                rung()
                won = label
                break
            except _Skip as why:
                tried.append(f"{label} (skipped: {why})")
            except DoorTrouble as exc:
                tried.append(label)
                refusal = exc
        else:
            # Every rung refused. **The report names each one**, because a
            # failure that does not say what it tried cannot be taken any
            # further than the sentence it arrives with -- which is exactly
            # where the second lock sat for two rounds.
            raise DoorTrouble(
                refusal.plain if refusal else
                "The lock did not open \u2014 open the door by hand",
                f"tried {', '.join(tried) or 'nothing'}"
                + (f" -- last refusal: {refusal.technical}" if refusal else ""))

        return done(True, f"{where} opened" if where else "Door opened",
                    via=won)
    except DoorTrouble as exc:
        return done(False, exc.plain, exc.technical)
    except Exception as exc:                              # noqa: BLE001
        return done(False,
                    "Could not reach EZVIZ — check the internet, and open "
                    "the door by hand",
                    f"{exc.__class__.__name__}: {exc}")
    finally:
        # The library may have refreshed the session mid-request; keeping it
        # is what makes the next unlock two round trips instead of three.
        try:
            _save(config.ezviz_token_file(), json.dumps(client._token))
        except Exception:                                 # noqa: BLE001
            pass
        try:
            client.close_session()
        except Exception:                                 # noqa: BLE001
            pass
