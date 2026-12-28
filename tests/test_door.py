"""
The door: unlocking the academy's EZVIZ DL05 after a check-in.

`pyezvizapi` is stubbed throughout. It needs Python 3.12 and is installed
under a marker, so a suite that imported it for real would be a suite that
cannot run on a 3.11 machine -- and the point being protected here is not
EZVIZ's wire format anyway. It is the shape around it:

  * a failure is an answer, never an exception, because by the time the
    door is touched the check-in is already recorded;
  * that answer has two halves -- a sentence reception acts on, and the
    code behind it, which the kiosk never shows;
  * a rejection arrives as HTTP 200 with a code in the body, so it must not
    read as a success;
  * the cached bind is retried once when the lock stops accepting it;
  * the token and bind files are written 0600 beside academy.db, and the
    token is re-saved even when the unlock failed.
"""

import time
import pathlib
import json
import os
import stat
import sys
import types

import pytest

import config
import door


# --------------------------------------------------------------- the stub
class FakeClient:
    """Records what door.py asks for, and answers what it is told to."""

    def __init__(self, *a, **kw):
        self.init_args, self.init_kw = a, kw
        self.calls = []
        self.closed = False
        self._token = {"session_id": "s", "feature_code": "me"}
        # Set by each test before use.
        self.random_code = "4242"
        self.unlock_code = 200
        self.terminals = [{"sign": "SIGN", "userId": "UID", "name": "iphone",
                           "lastModifytime": "2"}]
        self.unlock_attempts = 0

    def _request_json(self, method, path, json_body=None, **kw):
        self.calls.append((method, path, json_body))
        if path.endswith("QueryRemoteUnlockRandomCode"):
            return {"meta": {"code": 200}, "data": {"randomCode": self.random_code}}
        if path.endswith("RemoteUnlockReq"):
            self.unlock_attempts += 1
            code = (self.unlock_code(self.unlock_attempts)
                    if callable(self.unlock_code) else self.unlock_code)
            return {"meta": {"code": code, "message": "no",
                             "moreInfo": {"msgDetail": "bad bind"}}}
        raise AssertionError(f"unexpected call {path}")

    def get_terminals(self, **kw):
        self.calls.append(("get_terminals", None, None))
        return {"terminals": self.terminals}

    def login(self, sms_code=None):
        self.calls.append(("login", None, None))
        return {}

    def close_session(self):
        self.closed = True


@pytest.fixture
def ez(tmp_path, monkeypatch):
    """A stubbed pyezvizapi, and a token file in a throwaway folder."""
    made = []

    class Auth(Exception):
        pass

    mod = types.ModuleType("pyezvizapi")

    def factory(*a, **kw):
        c = FakeClient(*a, **kw)
        made.append(c)
        return c

    mod.EzvizClient = factory
    mod.EzvizAuthVerificationCode = Auth
    monkeypatch.setitem(sys.modules, "pyezvizapi", mod)

    monkeypatch.setenv("EZVIZ_LOCK_SERIAL", "bk5433560")
    monkeypatch.setenv("EZVIZ_TOKEN_FILE", str(tmp_path / ".ezviz_token.json"))
    monkeypatch.delenv("EZVIZ_BIND_CODE", raising=False)
    monkeypatch.delenv("EZVIZ_TERMINAL", raising=False)
    monkeypatch.delenv("EZVIZ_EMAIL", raising=False)
    monkeypatch.delenv("EZVIZ_PASSWORD", raising=False)
    # A cached session, which is the warm path every unlock but the first
    # takes.
    (tmp_path / ".ezviz_token.json").write_text(
        json.dumps({"session_id": "s", "feature_code": "me"}))
    return types.SimpleNamespace(made=made, dir=tmp_path,
                                 token=tmp_path / ".ezviz_token.json",
                                 bind=tmp_path / ".ezviz_token.json.bind")


# --------------------------------------------------------------- is there one
def test_no_serial_means_no_door(monkeypatch):
    """The state a laptop with no lock settings is in, and the one that has
    to behave exactly as the app did before any of this existed."""
    monkeypatch.delenv("EZVIZ_LOCK_SERIAL", raising=False)
    assert door.configured() is False
    r = door.open_door()
    assert r["ok"] is False and "No door" in r["detail"]


def test_a_serial_is_the_whole_question(monkeypatch):
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL", "BK5433560")
    assert door.configured() is True


def test_the_token_lives_beside_the_database(monkeypatch):
    """Not in the working directory: a packaged build reads its assets from a
    temporary folder that is wiped on exit, so a session cached there is
    gone every time the app closes."""
    monkeypatch.delenv("EZVIZ_TOKEN_FILE", raising=False)
    assert os.path.dirname(config.ezviz_token_file()) == config.app_dir()


# --------------------------------------------------------------- the unlock
def test_the_warm_path_is_two_calls(ez):
    ez.bind.write_text("SIGNUID")
    r = door.open_door()
    assert r["ok"] is True, r
    assert r["detail"] == "Door opened"
    paths = [c[1] for c in ez.made[0].calls]
    assert len(paths) == 2, paths
    assert paths[0].endswith("QueryRemoteUnlockRandomCode")
    assert paths[1].endswith("RemoteUnlockReq")


def test_the_serial_is_upper_cased_into_the_path(ez):
    """`.env` may hold it in either case; the cloud path is the serial."""
    ez.bind.write_text("SIGNUID")
    door.open_door()
    assert "/BK5433560/DoorLock/" in ez.made[0].calls[0][1]


def test_the_one_time_code_is_carried_into_the_unlock(ez):
    ez.bind.write_text("SIGNUID")
    door.open_door()
    sent = ez.made[0].calls[1][2]["value"]["unLockInfo"]
    assert sent["randomCode"] == "4242"
    assert sent["bindCode"] == "SIGNUID"
    assert sent["type"] == door.REMOTE_UNLOCK_TYPE


def test_a_rejection_is_not_a_success(ez):
    """EZVIZ answers a refusal with HTTP 200 and a code in the body, so the
    library does not raise. Without the check this read as an open door."""
    ez.bind.write_text("SIGNUID")
    client = None

    def one_client(*a, **kw):
        nonlocal client
        client = FakeClient(*a, **kw)
        client.unlock_code = 10002
        return client

    sys.modules["pyezvizapi"].EzvizClient = one_client
    r = door.open_door()
    assert r["ok"] is False
    # The receptionist's half says what to do and carries no code...
    assert r["detail"] == "The lock did not open — open the door by hand"
    # ...and the code is kept, in the half the kiosk never shows.
    assert "10002" in r["technical"]


def test_nothing_raises_out_of_it(ez):
    """The property the whole design rests on. A check-in is already
    recorded by the time this runs; an exception here would turn a spent
    slot into a 500 on the kiosk."""
    def explode(*a, **kw):
        raise ValueError("the network fell over")

    sys.modules["pyezvizapi"].EzvizClient = explode
    r = door.open_door()
    assert r["ok"] is False
    assert "open the door by hand" in r["detail"]
    assert "fell over" in r["technical"]
    assert isinstance(r["ms"], int)


def test_a_missing_library_says_so(ez, monkeypatch):
    """A 3.11 laptop installs everything but pyezvizapi -- see the marker in
    requirements.txt -- and must still run, with no door."""
    monkeypatch.delitem(sys.modules, "pyezvizapi")
    monkeypatch.setattr(door, "_load_token", lambda: {"session_id": "s"})

    import builtins
    real = builtins.__import__

    def no_ezviz(name, *a, **kw):
        if name == "pyezvizapi":
            raise ImportError("No module named 'pyezvizapi'")
        return real(name, *a, **kw)

    monkeypatch.setattr(builtins, "__import__", no_ezviz)
    r = door.open_door()
    assert r["ok"] is False
    assert "not installed" in r["detail"]
    assert "open the door by hand" in r["detail"]


# --------------------------------------------------------------- the bind
def test_the_bind_is_looked_up_once_and_cached(ez):
    assert not ez.bind.exists()
    assert door.open_door()["ok"] is True
    assert ez.bind.read_text() == "SIGNUID"
    assert any(c[0] == "get_terminals" for c in ez.made[0].calls)

    # Second unlock: no lookup at all, which is the round trip this saves.
    door.open_door()
    assert not any(c[0] == "get_terminals" for c in ez.made[1].calls)


def test_a_stale_bind_is_refetched_once(ez):
    """The phone was re-registered or the app reinstalled. The first unlock
    is refused, the bind is looked up again, and the second succeeds --
    without the receptionist knowing anything happened."""
    ez.bind.write_text("OLDBIND")
    client = None

    def one(*a, **kw):
        nonlocal client
        client = FakeClient(*a, **kw)
        client.unlock_code = lambda n: 10002 if n == 1 else 200
        return client

    sys.modules["pyezvizapi"].EzvizClient = one
    assert door.open_door()["ok"] is True
    assert client.unlock_attempts == 2
    # **Cached against this lock, not over the shared file.** Two locks can
    # want different terminals, so the shared bind is left alone and the
    # other lock goes on using it -- the whole point of the per-lock file.
    assert ez.bind.read_text() == "OLDBIND"
    per_lock = pathlib.Path(str(ez.bind) + ".BK5433560")
    assert per_lock.read_text() == "SIGNUID"


def test_a_freshly_fetched_bind_is_not_retried(ez):
    """A genuine refusal must not be asked twice for nothing."""
    client = None

    def one(*a, **kw):
        nonlocal client
        client = FakeClient(*a, **kw)
        client.unlock_code = 10002
        return client

    sys.modules["pyezvizapi"].EzvizClient = one
    assert door.open_door()["ok"] is False
    assert client.unlock_attempts == 1


def test_a_bind_named_in_the_env_is_never_looked_up(ez, monkeypatch):
    monkeypatch.setenv("EZVIZ_BIND_CODE", "FROMENV")
    door.open_door()
    assert not any(c[0] == "get_terminals" for c in ez.made[0].calls)
    assert ez.made[0].calls[1][2]["value"]["unLockInfo"]["bindCode"] == "FROMENV"


def test_this_integrations_own_terminal_is_not_chosen(ez):
    """A bind pointing at the thing doing the asking is not a phone the lock
    accepts. `feature_code` on the cached token is how it is recognised."""
    def one(*a, **kw):
        c = FakeClient(*a, **kw)
        c.terminals = [
            {"sign": "me", "userId": "U1", "name": "Hassio", "lastModifytime": "9"},
            {"sign": "SIGN", "userId": "UID", "name": "iphone", "lastModifytime": "2"},
        ]
        ez.made.append(c)
        return c

    sys.modules["pyezvizapi"].EzvizClient = one
    door.open_door()
    assert ez.bind.read_text() == "SIGNUID"


def test_a_home_assistant_terminal_is_not_chosen_either(ez):
    """
    The standalone script skips a terminal named `hassio` as well as its own,
    and the script is what has been proven to open this lock. It is an
    integration's terminal rather than a phone, and the lock refuses a bind
    naming one -- so an account carrying it is how the app came to choose a
    different terminal from the script and be rejected on the same account.
    """
    def one(*a, **kw):
        c = FakeClient(*a, **kw)
        c.terminals = [
            {"sign": "HA", "userId": "U1", "name": "hassio",
             "lastModifytime": "9"},
            {"sign": "SIGN", "userId": "UID", "name": "iphone",
             "lastModifytime": "2"},
        ]
        ez.made.append(c)
        return c

    sys.modules["pyezvizapi"].EzvizClient = one
    door.open_door()
    assert ez.bind.read_text() == "SIGNUID"


def test_hassio_is_still_used_when_it_is_all_there_is(ez):
    """Excluding every candidate would turn a door that might open into one
    that cannot. The named phone wins when there is one; this is the
    fallback, not the rule."""
    def one(*a, **kw):
        c = FakeClient(*a, **kw)
        c.terminals = [{"sign": "HA", "userId": "U1", "name": "hassio",
                        "lastModifytime": "9"}]
        ez.made.append(c)
        return c

    sys.modules["pyezvizapi"].EzvizClient = one
    assert door.open_door()["ok"] is True
    assert ez.bind.read_text() == "HAU1"


def test_a_bind_beside_the_launcher_is_read_rather_than_refetched(ez, monkeypatch,
                                                                 tmp_path):
    """
    `.bind` is named after the session it belongs to, so the pair the script
    wrote travels together -- and a machine where both were copied in beside
    the launcher has them there, not beside the database. Looking only in the
    canonical place meant re-fetching a bind the script had already proven,
    and choosing a terminal again while doing it.
    """
    launched = tmp_path / "beside-the-exe"
    launched.mkdir()
    (launched / ".ezviz_token.json.bind").write_text("FROMSCRIPT")
    monkeypatch.setattr(config, "launch_dir", lambda: str(launched))

    assert door.open_door()["ok"] is True
    assert not any(c[0] == "get_terminals" for c in ez.made[0].calls)
    sent = ez.made[0].calls[1][2]["value"]["unLockInfo"]["bindCode"]
    assert sent == "FROMSCRIPT"


def test_no_bound_phone_says_what_to_do(ez):
    def one(*a, **kw):
        c = FakeClient(*a, **kw)
        c.terminals = []
        ez.made.append(c)
        return c

    sys.modules["pyezvizapi"].EzvizClient = one
    r = door.open_door()
    assert r["ok"] is False
    assert "EZVIZ app" in r["detail"]
    assert "open the door by hand" in r["detail"]


# --------------------------------------------------------------- the files
def test_both_files_are_private(ez):
    door.open_door()
    for f in (ez.token, ez.bind):
        assert stat.S_IMODE(f.stat().st_mode) == 0o600, f


def test_the_session_is_kept_even_when_the_unlock_failed(ez):
    """The library may have refreshed it mid-request, and throwing that away
    would make the next unlock pay a login it does not need."""
    ez.bind.write_text("SIGNUID")

    def one(*a, **kw):
        c = FakeClient(*a, **kw)
        c.unlock_code = 10002
        c._token = {"session_id": "refreshed", "feature_code": "me"}
        ez.made.append(c)
        return c

    sys.modules["pyezvizapi"].EzvizClient = one
    assert door.open_door()["ok"] is False
    assert json.loads(ez.token.read_text())["session_id"] == "refreshed"


def test_the_http_session_is_always_closed(ez):
    ez.bind.write_text("SIGNUID")
    door.open_door()
    assert ez.made[0].closed is True


def test_a_session_never_copied_in_says_to_copy_it_in(ez):
    """
    The state a freshly installed build is in, and the one this actually
    reached the academy in: the binary carries the serial (baked from .env)
    and never the session, so until somebody copies `.ezviz_token.json` in
    beside the database there is nothing to unlock with.

    It used to answer "run the unlock script once to sign in", which is the
    wrong remedy for the commonest cause -- the session usually already
    exists, on whichever machine signed in. An interactive login is still
    offered, second, for when it genuinely does not.
    """
    ez.token.unlink()
    r = door.open_door()
    assert r["ok"] is False
    assert "copy .ezviz_token.json in" in r["detail"]
    assert "run the unlock script" in r["detail"]
    # Plain on screen, specific in the log -- including *where* it looked,
    # which is the one thing that settles this from a console.
    assert str(ez.token) in r["technical"]
    assert "EZVIZ_EMAIL" in r["technical"]


def test_a_session_that_cannot_be_read_is_a_different_sentence(ez):
    """
    A file that is there and unusable is a different problem with a
    different fix -- half-copied, truncated, wrong permissions -- and
    `_load_token()` answers None to that exactly as it does to a missing
    file. Collapsing the two would tell somebody to copy in a file they are
    looking straight at.
    """
    ez.token.write_text("{ not json")
    r = door.open_door()
    assert r["ok"] is False
    assert "could not be read" in r["detail"]
    assert "run the unlock script" not in r["detail"]
    assert str(ez.token) in r["technical"]


def test_the_failure_is_still_an_answer_not_an_exception(ez):
    """Whichever of the two it is, the check-in is already recorded."""
    ez.token.unlink()
    assert door.open_door()["ok"] is False
    ez.token.write_text("nonsense")
    assert door.open_door()["ok"] is False


def test_a_baked_email_alone_cannot_sign_in(ez, monkeypatch):
    """
    What makes baking the address into the binary safe.

    `academy.spec` bakes EZVIZ_EMAIL and drops EZVIZ_PASSWORD, so a packaged
    build carries exactly this pair -- and with it, door.py must still refuse
    to attempt a login and must still report the session as missing. The
    address is a login name; the password is the credential.
    """
    ez.token.unlink()
    monkeypatch.setenv("EZVIZ_EMAIL", "reception@example.com")
    monkeypatch.delenv("EZVIZ_PASSWORD", raising=False)

    assert door.session_problem()                   # not silenced by the email
    r = door.open_door()
    assert r["ok"] is False
    assert "copy .ezviz_token.json in" in r["detail"]
    assert ez.made == []                            # no client was constructed


def test_the_unlock_names_the_account_it_came_from(ez, monkeypatch):
    """
    `userName` in the unlock payload, which is the reason the email is baked
    at all.

    The standalone script this was ported from sends the account's address
    there. Left out of the bake, a packaged build sent `""` instead -- the
    one field where the binary reception runs differed from the script the
    protocol was worked out against, and nothing on this side can prove the
    lock ignores it.
    """
    monkeypatch.setenv("EZVIZ_EMAIL", "reception@example.com")
    ez.bind.write_text("SIGNUID")
    assert door.open_door()["ok"] is True

    sent = ez.made[0].calls[1][2]["value"]["unLockInfo"]
    assert sent["userName"] == "reception@example.com"


# ------------------------------------------------- what the banner reports
def test_the_banner_is_quiet_when_there_is_a_session(ez):
    assert door.session_problem() == ""


def test_the_banner_names_a_missing_session_and_where_it_looked(ez):
    """
    The launchers cannot answer this for the machine that matters: the
    reception laptop double-clicks a binary and runs neither of them. So the
    app says it itself, at startup, instead of the first news being an amber
    line under a client's verdict.
    """
    ez.token.unlink()
    problem = door.session_problem()
    assert str(ez.token) in problem


def test_the_banner_is_quiet_when_it_can_sign_in_for_itself(ez, monkeypatch):
    """
    A source checkout with the credentials in `.env` mints its own session
    on the first unlock, so a missing file is not a problem there -- the
    same condition `_client()` falls through on, which is why both ask one
    function.
    """
    ez.token.unlink()
    monkeypatch.setenv("EZVIZ_EMAIL", "reception@example.com")
    monkeypatch.setenv("EZVIZ_PASSWORD", "x")
    assert door.session_problem() == ""


# --------------------------------------------------------------- over HTTP
@pytest.fixture
def client(academy):
    from fastapi.testclient import TestClient
    import server
    with TestClient(server.app) as c:
        yield c


def test_the_kiosk_can_ask_whether_there_is_a_door(client, monkeypatch):
    monkeypatch.delenv("EZVIZ_LOCK_SERIAL", raising=False)
    assert client.get("/api/access/door").json()["configured"] is False
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL", "BK5433560")
    assert client.get("/api/access/door").json()["configured"] is True


def test_the_door_endpoint_names_the_file_it_looks_for(client, monkeypatch):
    """
    The question that costs the most time when the door will not open, and
    the one the kiosk cannot answer: *which* file is it looking for.

    "No EZVIZ session is saved on this computer" gets read standing next to
    the file somebody has just copied in. The path lived only in
    `technical`, which the kiosk never shows, and on the startup banner,
    which a double-clicked binary scrolls past. One URL in a browser settles
    it now.
    """
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL", "BK5433560")
    r = client.get("/api/access/door").json()
    assert r["token_file"].endswith(".ezviz_token.json")
    assert any(p.endswith("/ezviz_token.json") for p in r["also_accepted"])
    # The session's *contents* never leave: a path is not a credential, and
    # this one grants door access.
    assert set(r) == {"configured", "library", "token_file", "also_accepted",
                      "using", "bind_file", "session", "studios"}


def test_the_endpoint_answers_whether_the_library_is_installed(client, ez,
                                                               monkeypatch):
    """
    The second way the door can be missing, and it reads on the kiosk exactly
    like the first. It is also the one a `pip show` answers wrongly: that
    reports for whichever pip is first on PATH, and the machine this came
    from had the package in the base interpreter's site-packages where the
    venv running the app could not see it.
    """
    assert client.get("/api/access/door").json()["library"] is True
    # A real failed import rather than a patched answer: None in sys.modules
    # is what Python raises ImportError on, which is the state a 3.11 machine
    # (or a venv missing the package) is actually in.
    monkeypatch.setitem(sys.modules, "pyezvizapi", None)
    assert client.get("/api/access/door").json()["library"] is False


# ------------------------------------------- the name Windows leaves you with
def test_a_session_saved_without_the_leading_dot_is_still_found(ez):
    """
    Explorer refuses a rename to a name starting with a dot, and hides known
    extensions, so a session copied onto the reception PC by hand can easily
    end up as `ezviz_token.json`. The app said "no session is saved on this
    computer" while somebody was looking straight at the file.
    """
    saved = json.loads(ez.token.read_text())
    ez.token.unlink()
    (ez.dir / "ezviz_token.json").write_text(json.dumps(saved))

    assert door.session_problem() == ""
    ez.bind.write_text("SIGNUID")
    assert door.open_door()["ok"] is True


def test_the_real_name_wins_when_both_are_there(ez):
    """
    The fallback is read-only -- an unlock writes the canonical name, so a
    machine that started with the dot-less one ends up holding both. The
    one door.py maintains is the one it must read.
    """
    (ez.dir / "ezviz_token.json").write_text(json.dumps({"session_id": "stale"}))
    ez.token.write_text(json.dumps({"session_id": "live", "feature_code": "me"}))
    assert door._load_token()["session_id"] == "live"


# ------------------------------------------ the folder the script is run from
def test_the_folder_the_app_was_started_from_is_searched_too(ez, monkeypatch):
    """
    `unlock_dl05_fast.py` defaults to `./.ezviz_token.json`, so the session
    that proves the lock works is sitting next to whatever was run -- and
    reception copies the file beside the thing they double-click, not beside
    the database. Looking only where `config.ezviz_token_file()` points said
    "no session is saved on this computer" about a file in plain sight.
    """
    monkeypatch.setattr(config, "launch_dir", lambda: "/elsewhere")
    paths = door.token_paths()
    assert paths[0] == str(ez.token)
    assert "/elsewhere/.ezviz_token.json" in paths
    assert "/elsewhere/ezviz_token.json" in paths


def test_a_session_beside_the_launcher_opens_the_door(ez, monkeypatch, tmp_path):
    """The script's own default location, which is the one that has been
    proven to work on the academy's machine."""
    saved = json.loads(ez.token.read_text())
    ez.token.unlink()
    launched = tmp_path / "beside-the-exe"
    launched.mkdir()
    (launched / ".ezviz_token.json").write_text(json.dumps(saved))
    monkeypatch.setattr(config, "launch_dir", lambda: str(launched))

    assert door.session_problem() == ""
    assert door.session_file() == str(launched / ".ezviz_token.json")
    ez.bind.write_text("SIGNUID")
    assert door.open_door()["ok"] is True
    # The unlock writes the canonical name, so the next start finds it
    # beside the database whatever folder the launcher was run from.
    assert json.loads(ez.token.read_text())["session_id"]


def test_a_name_with_no_dot_to_strip_is_not_looked_for_twice(ez, monkeypatch):
    """The fallback is the same path when there is no leading dot."""
    monkeypatch.setenv("EZVIZ_TOKEN_FILE", str(ez.dir / "somewhere.json"))
    named = str(ez.dir / "somewhere.json")
    paths = door.token_paths()
    assert paths[0] == named
    assert paths.count(named) == 1


def test_a_failed_unlock_is_still_a_200(client, monkeypatch):
    """Not an error to raise: the check-in that led here is already
    recorded, and a 500 would make a spent slot look like a failed
    request."""
    monkeypatch.setattr(door, "open_door",
                        lambda *a: {"ok": False, "detail": "nope", "ms": 3})
    r = client.post("/api/access/door/open")
    assert r.status_code == 200
    assert r.json()["ok"] is False


def test_the_open_call_still_works_with_no_arguments(client, monkeypatch):
    """
    It used to take none at all, which is what made the manual button and
    the automatic unlock after a check-in one request rather than two that
    could drift. With a lock on each room it has to say which — but sent
    nothing it still opens the lock in `.env`, which is the one-room
    install and every existing one.
    """
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL", "BK5433560")
    seen = []
    monkeypatch.setattr(door, "open_door",
                        lambda serial=None, where=None: (
                            seen.append((serial, where)),
                            {"ok": True, "detail": "Door opened", "ms": 1})[1])
    assert client.post("/api/access/door/open").json()["ok"] is True
    # The .env serial, and no room to name.
    assert seen == [("BK5433560", None)]


# ------------------------------------------- an expired session is said,
#                                              not discovered at the counter

def _jwt(exp):
    """A session_id of the shape EZVIZ mints: three dot-separated b64 parts."""
    import base64, json as _json
    head = base64.urlsafe_b64encode(b'{"alg":"HS384"}').rstrip(b"=").decode()
    body = base64.urlsafe_b64encode(
        _json.dumps({"exp": exp, "iss": "ezviz_app"}).encode()).rstrip(b"=").decode()
    return f"{head}.{body}.signature"


def test_the_expiry_is_read_out_of_the_cached_session():
    assert door.session_expiry({"session_id": _jwt(1791228119)}) == 1791228119


def test_an_unreadable_token_shape_says_nothing_rather_than_guessing():
    """
    Fails soft at every step: putting "your session expired" on the screen
    for a session that is fine would be worse than the silence this
    replaces.
    """
    for token in ({"session_id": "not-a-jwt"}, {"session_id": 7}, {},
                  {"session_id": "a.!!!notb64!!!.c"}):
        assert door.session_expiry(token) is None


def test_startup_says_when_the_saved_session_has_expired(monkeypatch, tmp_path):
    """
    The academy ran for nearly three months on a session that expired in
    October. The banner said "using the EZVIZ session in ..." every
    morning and the kiosk said "Could not reach EZVIZ"; nothing named the
    one fact behind both.
    """
    stale = {"session_id": _jwt(int(time.time()) - 86400), "username": "x"}
    monkeypatch.setattr(door, "_load_token", lambda: stale)

    problem = door.session_problem()

    assert "expired on" in problem
    assert "sign in again" in problem


def test_a_live_session_is_still_no_problem_at_all(monkeypatch):
    fresh = {"session_id": _jwt(int(time.time()) + 86400), "username": "x"}
    monkeypatch.setattr(door, "_load_token", lambda: fresh)
    assert door.session_problem() == ""


def test_a_session_whose_expiry_cannot_be_read_is_not_called_expired(monkeypatch):
    monkeypatch.setattr(door, "_load_token", lambda: {"session_id": "opaque"})
    assert door.session_problem() == ""


# --------------------------------------- a dead session can sign in again

def test_the_cached_session_is_built_with_the_account_beside_it(monkeypatch):
    """
    pyezvizapi refreshes from the refresh token on a 401, but re-raises when
    that is refused *unless* the client holds an account to fall back to.
    Without this, a session too old to renew answered

        Token expired, Login with username and password required

    and the only way out was a script. The app had the credentials sitting
    in `.env` the whole time.
    """
    built = {}

    class Client:
        def __init__(self, account=None, password=None, url=None, **kw):
            built.update(account=account, password=password, url=url, kw=kw)

    monkeypatch.setattr(door, "_load_token", lambda: {"session_id": "old"})
    monkeypatch.setenv("EZVIZ_EMAIL", "someone@example.com")
    monkeypatch.setenv("EZVIZ_PASSWORD", "placeholder")
    monkeypatch.setitem(sys.modules, "pyezvizapi",
                        type(sys)("pyezvizapi"))
    sys.modules["pyezvizapi"].EzvizClient = Client

    door._client()

    assert built["account"] == "someone@example.com"
    assert built["password"] == "placeholder"
    assert built["kw"]["token"] == {"session_id": "old"}


def test_a_packaged_build_with_no_password_still_builds_a_client(monkeypatch):
    """
    EZVIZ_PASSWORD is deliberately never baked, so there this passes None
    and behaves exactly as it did before -- the security split is unchanged.
    """
    built = {}

    class Client:
        def __init__(self, account=None, password=None, url=None, **kw):
            built.update(account=account, password=password)

    monkeypatch.setattr(door, "_load_token", lambda: {"session_id": "old"})
    monkeypatch.delenv("EZVIZ_EMAIL", raising=False)
    monkeypatch.delenv("EZVIZ_PASSWORD", raising=False)
    monkeypatch.setitem(sys.modules, "pyezvizapi", type(sys)("pyezvizapi"))
    sys.modules["pyezvizapi"].EzvizClient = Client

    door._client()

    assert built == {"account": None, "password": None}


# --------------------------------------- the bind the lock will accept

def _terminals(*names):
    """Newest first in the list; `last` is what the rules sort on."""
    return {"terminals": [
        {"sign": f"s{i}", "userId": f"u{i}", "name": n,
         "lastModifytime": f"2026-12-{20 - i:02d}"}
        for i, n in enumerate(names)]}


class _Term:
    def __init__(self, *names):
        self._t = _terminals(*names)
        self._token = {"feature_code": "s0"}       # the first is our own
    def get_terminals(self):
        return self._t


def test_the_phone_rule_skips_our_own_terminal_and_hassio(monkeypatch):
    """The long-standing rule: a real phone, not the thing doing the asking."""
    monkeypatch.delenv("EZVIZ_TERMINAL", raising=False)
    client = _Term("Hassio", "hassio", "SM-F971B")
    assert door._fetch_bind_code(client) == "s2u2"


def test_the_fallback_takes_another_phone_not_the_unusable_newest(monkeypatch):
    """
    **The academy's shape, and the watched answer.** `BK5433491` has one
    user, refuses the newest real phone's bind, and opens on the next one
    down -- seen at the lock, twice, through the unlock probe.

    This test used to assert the opposite: that the fallback takes the
    newest terminal of all, which on that account is a Home Assistant one.
    It was written on a "success" that came from the `Video`/`1` rung and
    never moved a bolt. The rule it encoded could not have worked, because
    the ordinary pick already takes the newest real phone -- so the only
    way the fallback could differ was by naming a terminal `ranked()` sorts
    last as unusable, and the phone that opens the lock was unreachable.
    """
    monkeypatch.delenv("EZVIZ_TERMINAL", raising=False)
    client = _Term("Hassio", "SM-F971B", "Marwan's iPhone")   # s0 is ours

    first = door._fetch_bind_code(client)
    assert first == "s1u1"                                    # newest phone
    assert door._fetch_bind_code(client, "newest", skip=first) == "s2u2"


def test_our_own_terminal_is_sorted_last_and_not_dropped(monkeypatch):
    """
    A door that might open beats one that cannot, so the terminals a lock
    is *likely* to refuse stay on the list -- they just go to the bottom.
    With no real phone at all they are all there is.
    """
    monkeypatch.delenv("EZVIZ_TERMINAL", raising=False)
    client = _Term("Hassio", "hassio")                 # ours, and a hassio
    assert door._fetch_bind_code(client) == "s0u0"
    assert door._fetch_bind_code(client, "newest", skip="s0u0") == "s1u1"


def test_a_refused_unlock_retries_with_a_different_terminal(monkeypatch):
    """
    The retry used to re-run the same rule over the same list, so it re-picked
    the identical bind and could never succeed. It must vary the terminal.
    """
    tried = []

    def _unlock(client, serial, bind_code):
        tried.append(bind_code)
        if len(tried) == 1:
            raise door.DoorTrouble("refused", "deviceMeta 0x00018014")

    monkeypatch.setattr(door, "_client", lambda: _Term("Hassio", "SM-F971B"))
    monkeypatch.setattr(door, "_load_bind", lambda *a: "s1u1")   # the phone
    monkeypatch.setattr(door, "_unlock", _unlock)
    monkeypatch.setattr(door, "_save", lambda *a: None)
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL", "BK5433560")
    monkeypatch.delenv("EZVIZ_BIND_CODE", raising=False)
    monkeypatch.delenv("EZVIZ_TERMINAL", raising=False)

    r = door.open_door("BK5433491", "Studio 2")

    assert r["ok"] is True
    assert tried == ["s1u1", "s0u0"], "the retry must name a different terminal"


def test_a_refusal_is_not_asked_twice_when_nothing_can_vary(monkeypatch):
    """One terminal on the account: the fallback equals the bind, so stop."""
    calls = []

    def _unlock(client, serial, bind_code):
        calls.append(bind_code)
        raise door.DoorTrouble("refused", "deviceMeta 0x00018014")

    monkeypatch.setattr(door, "_client", lambda: _Term("SM-F971B"))
    monkeypatch.setattr(door, "_load_bind", lambda *a: "s0u0")
    monkeypatch.setattr(door, "_unlock", _unlock)
    monkeypatch.setattr(door, "_save", lambda *a: None)
    monkeypatch.delenv("EZVIZ_BIND_CODE", raising=False)
    monkeypatch.delenv("EZVIZ_TERMINAL", raising=False)

    r = door.open_door("BK5433491", "Studio 2")

    assert r["ok"] is False
    assert len(calls) == 1


def test_the_two_locks_want_opposite_binds_and_both_open(monkeypatch, tmp_path):
    """
    The academy's own finding, and the reason there is no single bind rule.

        BK5433560 (16 users): opens on the phone bind, REFUSES the newest
        BK5433491 (1 user)  : REFUSES the phone bind, opens on the newest

    Both were verified against the real locks. A shared bind cannot serve
    them, so each remembers its own after the first unlock that needed it.
    """
    monkeypatch.setenv("EZVIZ_TOKEN_FILE", str(tmp_path / ".ezviz_token.json"))
    monkeypatch.delenv("EZVIZ_BIND_CODE", raising=False)
    monkeypatch.delenv("EZVIZ_TERMINAL", raising=False)
    # Newest first: ours, then the phone -- exactly the academy's ordering.
    monkeypatch.setattr(door, "_client", lambda: _Term("Hassio", "SM-F971B"))
    ours, phone = "s0u0", "s1u1"
    accepts = {"BK5433560": phone, "BK5433491": ours}
    tried = {}

    def _unlock(client, serial, bind_code):
        tried.setdefault(serial, []).append(bind_code)
        if bind_code != accepts[serial]:
            raise door.DoorTrouble("refused", "deviceMeta 0x00018014")

    monkeypatch.setattr(door, "_unlock", _unlock)
    # The shared bind is the phone, as _fetch_bind_code's default picks it.
    pathlib.Path(door._bind_file()).write_text(phone)

    assert door.open_door("BK5433560", "Studio 1")["ok"] is True
    assert door.open_door("BK5433491", "Studio 2")["ok"] is True

    assert tried["BK5433560"] == [phone], "the phone bind must work first time"
    assert tried["BK5433491"] == [phone, ours], "refused, then the newest"
    # Studio 2 remembers; Studio 1's shared bind is left exactly as it was.
    assert pathlib.Path(door._bind_file("BK5433491")).read_text() == ours
    assert pathlib.Path(door._bind_file()).read_text() == phone

    # And the second unlock of each is warm: one attempt, the right bind.
    tried.clear()
    assert door.open_door("BK5433491", "Studio 2")["ok"] is True
    assert tried["BK5433491"] == [ours], "the per-lock bind must be reused"


def test_the_fallback_ignores_a_named_terminal(monkeypatch):
    """
    EZVIZ_TERMINAL names one terminal. Honouring it on a retry that exists to
    name a different one hands back the same bind, and the retry is a no-op
    again -- which is the whole bug this fallback replaced. The academy's own
    `.env` sets it, so the kiosk would still have failed on Studio 2.
    """
    monkeypatch.setenv("EZVIZ_TERMINAL", "iphone")
    client = _Term("Hassio", "Marwan's iPhone", "SM-F971B")

    # The ordinary pick still obeys it.
    assert door._fetch_bind_code(client) == "s1u1"
    # The fallback does not, or it could never vary anything -- and what it
    # varies to is another *phone*, which is what opens the academy's lock.
    assert door._fetch_bind_code(client, "newest", skip="s1u1") == "s2u2"


def test_a_named_terminal_still_opens_the_lock_that_wants_it(monkeypatch, tmp_path):
    """With EZVIZ_TERMINAL set, the refused lock must still reach the newest."""
    monkeypatch.setenv("EZVIZ_TOKEN_FILE", str(tmp_path / ".ezviz_token.json"))
    monkeypatch.setenv("EZVIZ_TERMINAL", "iphone")
    monkeypatch.delenv("EZVIZ_BIND_CODE", raising=False)
    monkeypatch.setattr(door, "_client",
                        lambda: _Term("Hassio", "Marwan's iPhone", "SM-F971B"))
    tried = []

    def _unlock(client, serial, bind_code):
        tried.append(bind_code)
        if bind_code != "s2u2":        # only another phone opens this one
            raise door.DoorTrouble("refused", "deviceMeta 0x00018014")

    monkeypatch.setattr(door, "_unlock", _unlock)

    assert door.open_door("BK5433491", "Studio 2")["ok"] is True
    assert tried == ["s1u1", "s2u2"], "named terminal, then another phone"


def _bare_http_error(body='{"meta":{"code":98324}}', status=400):
    """
    The shape `pyezvizapi` really raises: `raise HTTPError from err`.

    No arguments, no message, **no `response` attribute** -- the response
    hangs off `__cause__`. Reading `exc.response` alone finds nothing, which
    is how a lock's refusal reached `open_door()`'s catch-all and the kiosk
    reported the internet for a lock that had answered in 30ms.
    """
    class HTTPError(Exception):
        """Bare, exactly as the library raises its own."""

    inner = Exception()                       # stands in for requests.HTTPError
    inner.response = type("R", (), {"status_code": status, "text": body})()
    exc = HTTPError()
    exc.__cause__ = inner
    return exc


def test_the_response_is_found_through_the_cause_chain():
    """Where the library puts it, not where a tidier library would."""
    exc = _bare_http_error()
    assert getattr(exc, "response", None) is None, "the premise of the bug"
    assert door._response_of(exc).status_code == 400

    # A `from` can nest, so the chain is walked rather than stepped once.
    outer = Exception()
    outer.__cause__ = exc
    assert door._response_of(outer).status_code == 400

    # A genuine network failure carries none the whole way down, so it falls
    # through to the catch-all and still reads as the internet.
    assert door._response_of(OSError("connection reset")) is None


def test_a_cycle_in_the_cause_chain_does_not_hang():
    """The one path that must never do anything but answer."""
    a, b = Exception(), Exception()
    a.__cause__, b.__cause__ = b, a
    assert door._response_of(a) is None


def test_a_bare_http_error_becomes_a_refusal_the_fallback_can_catch(monkeypatch):
    """
    `_sent()` must turn it into a DoorTrouble carrying the body. That is
    what makes the bind fallback run at all -- it catches DoorTrouble, so
    for as long as this re-raised, the second lock could not recover.
    """
    monkeypatch.setenv("EZVIZ_EMAIL", "desk@example.com")

    class Fake:
        def _request_json(self, method, path, json_body=None):
            raise _bare_http_error()

    with pytest.raises(door.DoorTrouble) as caught:
        door._unlock(Fake(), "BK5433491", "s1u1")

    assert "internet" not in caught.value.plain, caught.value.plain
    assert "400" in caught.value.technical
    assert "98324" in caught.value.technical


def test_a_network_failure_is_still_the_internet(monkeypatch):
    """No response anywhere: re-raised, so open_door() names the internet."""
    class Fake:
        def _request_json(self, method, path, json_body=None):
            raise OSError("getaddrinfo failed")

    with pytest.raises(OSError):
        door._unlock(Fake(), "BK5433491", "s1u1")


class _Refuses:
    """
    A lock that refuses `_unlock()` whatever bind it is given -- the academy's
    second one, as of the console line that prompted this.
    """
    def __init__(self, opens_for_library=True):
        self._t = _terminals("Hassio", "SM-F971B")
        self._token = {"feature_code": "s0"}
        self.opens_for_library = opens_for_library
        self.binds, self.library_calls = [], []

    def get_terminals(self):
        return self._t

    def _request_json(self, method, path, json_body=None):
        if "QueryRemoteUnlockRandomCode" in path:
            return {"meta": {"code": 200}, "data": {"randomCode": "R1"}}
        self.binds.append(json_body["value"]["unLockInfo"]["bindCode"])
        raise _bare_http_error()

    def remote_unlock(self, serial, user_id, lock_no, **kw):
        self.library_calls.append((serial, user_id, lock_no, kw))
        if not self.opens_for_library:
            raise _bare_http_error()
        return True


def test_the_library_unlock_is_the_last_rung(monkeypatch, tmp_path):
    """
    The one call that was run against `BK5433491` and accepted. It comes last
    so the two-call fast path still opens Studio 1 in two round trips.
    """
    monkeypatch.setenv("EZVIZ_TOKEN_FILE", str(tmp_path / ".ezviz_token.json"))
    monkeypatch.setenv("EZVIZ_EMAIL", "desk@example.com")
    monkeypatch.delenv("EZVIZ_BIND_CODE", raising=False)
    monkeypatch.delenv("EZVIZ_TERMINAL", raising=False)
    client = _Refuses()
    monkeypatch.setattr(door, "_client", lambda: client)

    got = door.open_door("BK5433491", "Studio 2")
    assert got["ok"] is True, got
    assert got["detail"] == "Studio 2 opened"

    # Both of our own binds were tried first, and both were refused.
    assert client.binds == ["s1u1", "s0u0"], client.binds

    (serial, _user, lock_no, kw), = client.library_calls
    assert serial == "BK5433491"
    assert lock_no == door.LOCK_NO == 1
    assert kw["resource_id"] == "DoorLock" and kw["local_index"] == "0"
    assert kw["lock_type"] == door.REMOTE_UNLOCK_TYPE
    # The newest terminal whatever it is called, not the library's "Hassio"
    # default -- a name works only until somebody renames it.
    assert kw["terminal_filter_name"] is None


def test_a_failure_names_every_attempt(monkeypatch, tmp_path):
    """
    A refusal that does not say what it tried cannot be taken further than the
    sentence it arrives with, which is where the second lock sat for two
    rounds. Every rung is in `technical`, and so is the last refusal.
    """
    monkeypatch.setenv("EZVIZ_TOKEN_FILE", str(tmp_path / ".ezviz_token.json"))
    monkeypatch.delenv("EZVIZ_BIND_CODE", raising=False)
    monkeypatch.delenv("EZVIZ_TERMINAL", raising=False)
    client = _Refuses(opens_for_library=False)
    monkeypatch.setattr(door, "_client", lambda: client)

    got = door.open_door("BK5433491", "Studio 2")
    assert got["ok"] is False
    assert "internet" not in got["detail"], got["detail"]
    for rung in ("the bind we hold", "another phone's bind",
                 "the library's own unlock"):
        assert rung in got["technical"], got["technical"]
    assert "98324" in got["technical"]


def test_a_skipped_rung_says_so_rather_than_looking_tried(monkeypatch, tmp_path):
    """
    Two rungs can have nothing to do -- one bind when only one terminal
    exists, and a library that cannot unlock -- and a report that listed
    them as attempts would be a worse lie than one that listed none.
    """
    monkeypatch.setenv("EZVIZ_TOKEN_FILE", str(tmp_path / ".ezviz_token.json"))
    monkeypatch.delenv("EZVIZ_BIND_CODE", raising=False)
    monkeypatch.delenv("EZVIZ_TERMINAL", raising=False)

    class OneTerminal(_Refuses):
        remote_unlock = None                      # and no library unlock

        def __init__(self):
            super().__init__()
            self._t = _terminals("SM-F971B")      # nothing newer to vary to
            self._token = {"feature_code": "nope"}

    client = OneTerminal()
    monkeypatch.setattr(door, "_client", lambda: client)

    got = door.open_door("BK5433491", "Studio 2")
    assert got["ok"] is False
    assert "internet" not in got["detail"], got["detail"]
    assert "skipped: same bind" in got["technical"], got["technical"]
    assert "no remote_unlock" in got["technical"], got["technical"]
    assert client.binds == ["s0u0"], "the held bind, once, and nothing else"


def test_a_pinned_bind_is_never_varied_and_reaches_no_other_rung(
        monkeypatch, tmp_path):
    """
    EZVIZ_BIND_CODE in .env is a statement about which terminal to name, so
    neither the fallback nor the library's own resolution may overrule it.
    """
    monkeypatch.setenv("EZVIZ_TOKEN_FILE", str(tmp_path / ".ezviz_token.json"))
    monkeypatch.setenv("EZVIZ_BIND_CODE", "PINNED")
    client = _Refuses()
    monkeypatch.setattr(door, "_client", lambda: client)

    got = door.open_door("BK5433491", "Studio 2")
    assert got["ok"] is False
    assert client.binds == ["PINNED"]
    assert client.library_calls == []


def test_the_lock_the_library_opens_is_warm_on_the_next_press(monkeypatch, tmp_path):
    """
    Two round trips, not five. Without this, every press of Open Studio 2
    would re-walk both refusals and a terminal lookup before reaching the
    rung that works -- with a client standing at the counter.
    """
    monkeypatch.setenv("EZVIZ_TOKEN_FILE", str(tmp_path / ".ezviz_token.json"))
    monkeypatch.delenv("EZVIZ_BIND_CODE", raising=False)
    monkeypatch.delenv("EZVIZ_TERMINAL", raising=False)
    client = _Refuses()
    monkeypatch.setattr(door, "_client", lambda: client)

    assert door.open_door("BK5433491", "Studio 2")["ok"] is True
    assert len(client.binds) == 2, "both of ours refused on the way there"

    client.binds.clear()
    assert door.open_door("BK5433491", "Studio 2")["ok"] is True
    assert client.binds == [], "the remembered rung went first"
    assert len(client.library_calls) == 2


def test_the_shape_that_opened_a_lock_is_tried_first_next_time(
        monkeypatch, tmp_path):
    """
    The two shapes differ only in whether `type` is sent, the lock answers
    each differently, and the ladder tries both in one press rather than one
    round trip with the academy each -- then warms to whichever opened it.
    """
    monkeypatch.setenv("EZVIZ_TOKEN_FILE", str(tmp_path / ".ezviz_token.json"))
    monkeypatch.delenv("EZVIZ_BIND_CODE", raising=False)
    monkeypatch.delenv("EZVIZ_TERMINAL", raising=False)

    class OnlyWithoutType(_Refuses):
        """Opens when `type` is left out, refuses it when sent."""
        def remote_unlock(self, serial, user_id, lock_no, **kw):
            self.library_calls.append(kw)
            if kw["lock_type"] is None:
                return True
            raise _bare_http_error('{"meta":{"code":3}}')

    client = OnlyWithoutType()
    monkeypatch.setattr(door, "_client", lambda: client)

    assert door.open_door("BK5433491", "Studio 2")["ok"] is True
    assert [kw["lock_type"] for kw in client.library_calls] == [
        door.REMOTE_UNLOCK_TYPE, None], client.library_calls

    client.library_calls.clear()
    client.binds.clear()
    assert door.open_door("BK5433491", "Studio 2")["ok"] is True
    assert client.binds == [], "no bind rung on a warm lock"
    assert len(client.library_calls) == 1, "straight to the shape that worked"
    assert client.library_calls[0]["lock_type"] is None


def test_a_success_names_the_rung_that_opened_it(monkeypatch, tmp_path):
    """
    **The one outcome that can be wrong without saying so used to record
    nothing.** A lock reported OPENED on every press for weeks while the
    bolt never moved, and the console printed only failures, so the single
    fact that would have settled it -- which rung answered -- lived in a
    cache file beside the database and nowhere else.
    """
    monkeypatch.setenv("EZVIZ_TOKEN_FILE", str(tmp_path / ".ezviz_token.json"))
    monkeypatch.delenv("EZVIZ_BIND_CODE", raising=False)
    monkeypatch.delenv("EZVIZ_TERMINAL", raising=False)
    client = _Refuses(opens_for_library=True)
    monkeypatch.setattr(door, "_client", lambda: client)

    r = door.open_door("BK5433491", "Studio 2")
    assert r["ok"] is True
    assert r["via"] == "the library's own unlock", r


def test_the_library_s_own_default_route_is_never_addressed(
        monkeypatch, tmp_path):
    """
    **The regression that cost two rounds, asserted.** A rung used to pass
    `resource_id=None`, which lets the library fall back to `Video`/`1` --
    a resource the academy's second lock does not use as its door. EZVIZ
    answered `meta.code 200`, `open_door()` reported success, the bolt never
    moved, and succeeding made it the rung remembered for that lock, so
    every later press went back to it.

    A 200 from a route the device does not declare proves nothing, and there
    is no feedback from the lock to catch it with. So the only defence is
    never to send there: every call names the route the probe read off the
    device, `DoorLock`/`0`.
    """
    monkeypatch.setenv("EZVIZ_TOKEN_FILE", str(tmp_path / ".ezviz_token.json"))
    monkeypatch.delenv("EZVIZ_BIND_CODE", raising=False)
    monkeypatch.delenv("EZVIZ_TERMINAL", raising=False)
    client = _Refuses(opens_for_library=False)
    monkeypatch.setattr(door, "_client", lambda: client)

    door.open_door("BK5433491", "Studio 2")
    assert client.library_calls, "the library rungs were not reached at all"
    for _serial, _user, _lock_no, kw in client.library_calls:
        assert kw["resource_id"] == "DoorLock", kw
        assert str(kw["local_index"]) == "0", kw
    assert all(shape["resource_id"] == "DoorLock"
               for _k, _l, shape in door._LIBRARY_SHAPES)


def test_a_total_failure_names_each_shape_apart(monkeypatch, tmp_path):
    """Refusals that read the same would be no better than one."""
    monkeypatch.setenv("EZVIZ_TOKEN_FILE", str(tmp_path / ".ezviz_token.json"))
    monkeypatch.delenv("EZVIZ_BIND_CODE", raising=False)
    monkeypatch.delenv("EZVIZ_TERMINAL", raising=False)
    client = _Refuses(opens_for_library=False)
    monkeypatch.setattr(door, "_client", lambda: client)

    tech = door.open_door("BK5433491", "Studio 2")["technical"]
    for label in ("the library's own unlock,",
                  "the library's own unlock with no type"):
        assert label in tech, tech
