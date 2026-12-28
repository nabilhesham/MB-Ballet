#!/usr/bin/env python3
"""
Find which unlock a lock actually accepts, with somebody watching the door.

**This exists because EZVIZ answering 200 is not a door opening.** There is
no feedback from the lock -- `access_events` records the scan and the
check-in, never whether the bolt moved -- so the app cannot tell a real
unlock from a request the cloud took and dropped. The academy's second lock
reported OPENED on every press for weeks on exactly that: a rung addressing
the library's default `Video`/`1` route, which that lock does not use as its
door. See the note on `door._LIBRARY_SHAPES`.

So the missing half is a person. This sends one candidate at a time, says
what the cloud answered, and **asks whether the lock actually moved** --
which is the only authority there is. Nothing is remembered unless somebody
says yes.

What it varies, and why these:

    the terminal    the lock is told the unlock came from a bound phone, and
                    a lock enrolled on its own can have one user and refuse
                    every terminal but that one. door.open_door() tries two
                    of them; an account has more.
    `type`          `_unlock()` always sends it and the library's shapes
                    never do -- so "the one-time code *and* no type" is a
                    combination nothing has ever sent.

What it does not vary: the route. Every request names `DoorLock`/`0`, which
is what the device's own `resourceInfos` declares. A 200 from anywhere else
proves nothing, and that is the whole lesson above.

    python scripts/ezviz_unlock_probe.py --lock 1        # a studio number
    python scripts/ezviz_unlock_probe.py --lock "Studio 1"
    python scripts/ezviz_unlock_probe.py --lock BK5433491
    python scripts/ezviz_unlock_probe.py --lock 1 --list  # facts only
    python scripts/ezviz_unlock_probe.py --list           # terminals only

On a yes it writes that lock's own bind file, so the app opens it on its
first rung from then on -- two round trips, no code change. Reading it is
`door._load_bind()`; the shared bind and the other lock are untouched.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config                                                   # noqa: E402

config.load_env()

import access                                                   # noqa: E402
import door                                                     # noqa: E402
import repo as data                                             # noqa: E402


def fingerprint(bind: str) -> str:
    """
    Enough of a bind to tell two apart, never enough to use.

    A bind code grants door access exactly as the session file does, so it
    never appears here: this output is pasted into chats and issues, which
    is the whole reason the masking exists.

    **It is a hash and not the last few characters, because those are the
    same on every row.** A bind is `sign` + `userId` and the userId is the
    *account's*, so the academy's ten terminals all printed `...a612` --
    safe, and useless, which fails the first half of the promise above. A
    truncated digest tells any two apart and reveals nothing about either.
    """
    if not bind:
        return "(none)"
    return hashlib.sha256(bind.encode()).hexdigest()[:8]


def from_env(lock: str) -> tuple[str, str]:
    """
    (serial, room name) from `.env` alone, for a database that cannot be read.

    **The pairing is the app's own, never a second copy of it.** `.env`'s
    two keys map onto `access.DEFAULT_STUDIOS` **by position**, not by the
    number in the key: the academy's rooms were relabelled and their locks
    were not moved, so `EZVIZ_LOCK_SERIAL_2` is Studio 1's. Spelling that
    out again here would eventually hand this probe the other room's door,
    which on the one tool somebody reaches for when a door will not open is
    the mistake that costs an evening -- `scripts/ezviz_signin.py --open 1`
    has already made it once.
    """
    want = dict(zip(access.DEFAULT_STUDIOS, config.ezviz_serials()))
    named = {n.casefold(): n for n in want}
    room = named.get(lock.casefold()) or named.get(f"studio {lock}".casefold())
    if not room:
        raise SystemExit(f"  .env only names {', '.join(want)}, not {lock!r}. "
                         f"Pass the serial itself instead.")
    if not want[room]:
        raise SystemExit(f"  .env has no serial for {room}. Pass the serial "
                         f"itself, or fix the database and try again.")
    return want[room], room


def resolve(lock: str) -> tuple[str, str]:
    """
    (serial, room name) for what the kiosk's own button would open.

    A serial is taken as given and the database is never opened for it,
    which is the one form of this that works on a laptop with no network at
    all. A room name or number is a question about the timetable, so it
    goes through `access.door_target()` the way the kiosk's button does --
    **but an unreachable database falls back to `.env` rather than
    stopping.** A door fault and a network fault arrive together, and the
    academy's rooms live on Atlas: the first run of this script died on
    `ServerSelectionTimeoutError` with a lock sitting there unopened, which
    is a door tool refusing to work for a reason that has nothing to do
    with the door. Only an outage falls back; anything else still raises.
    """
    if config.looks_like_a_serial(lock) and not lock.isdigit():
        return lock, ""
    repo = data.connect()
    try:
        try:
            found = access.studio_by_label(repo, lock)
        except Exception as exc:                            # noqa: BLE001
            if not data.outage(exc):
                raise
            print(f"\n  The database cannot be reached "
                  f"({exc.__class__.__name__}), so the room is coming from "
                  f"\n  .env instead. That is the lock the kiosk would open "
                  f"for it either way,\n  unless somebody has changed it on "
                  f"the Studios screen since.")
            return from_env(lock)
        if not found:
            names = ", ".join(sorted({s["name"]
                                      for s in repo.find("studios", {})}))
            raise SystemExit(f"No studio called {lock!r}. There is: {names}")
        target = access.door_target(repo, studio_id=found["id"])
    finally:
        repo.close()
    if not target["serial"]:
        raise SystemExit(f"No lock is set up for {target['name']}. "
                         f"Put its serial on the Studios screen first.")
    return target["serial"], target["name"] or ""


def facts(client, serial: str) -> list[dict]:
    """
    Print what the account and the lock say, and return the terminals.

    The lock's user list is the thing that explains a refusal the cloud
    cannot: a lock with one user refusing a bind is the device declining an
    identity, not a network or a serial problem.
    """
    terms = door.terminals(client)
    print(f"\n  Terminals on the account ({len(terms)}):")
    for t in sorted(terms, key=lambda t: t["last"], reverse=True):
        mine = "  <- this integration" if t["is_me"] else ""
        print(f"    {t['name']:<24} {fingerprint(t['sign'] + t['user_id'])}"
              f"  last {t['last']}{mine}")

    if not serial:
        return terms
    try:
        users = client.get_door_lock_users(serial)
    except Exception as exc:                                # noqa: BLE001
        print(f"\n  Could not read the lock's users: "
              f"{exc.__class__.__name__}: {exc}")
        return terms
    rows = (users.get("data") or users.get("userList")
            or users.get("users") or [])
    if isinstance(rows, dict):
        rows = rows.get("userList") or rows.get("users") or []
    print(f"\n  Users enrolled on {serial} ({len(rows)}):")
    for u in rows if isinstance(rows, list) else []:
        if isinstance(u, dict):
            print(f"    {u.get('userName') or u.get('name') or u}")
    return terms


def candidates(terms: list[dict]):
    """
    (label, bind, type) per attempt, most likely first.

    **Ordered by `door.ranked()`, the app's own list**, rather than by a
    sort of this script's own: a probe that ordered terminals its way could
    prove a bind on its fourth attempt that the app reaches first, or the
    reverse, and the point of the exercise is to learn something about what
    the kiosk will do. Real phones therefore come before this integration's
    own terminal and any `hassio`, newest-first within each.

    `type` sent before omitted, because sending it is what opens the lock
    that does work.
    """
    for t in door.ranked(terms):
        bind = t["sign"] + t["user_id"]
        for label, kind in (("with type", door.REMOTE_UNLOCK_TYPE),
                            ("no type", None)):
            yield f"{t['name']} / {label}", bind, kind


def ask(question: str) -> bool:
    """A yes from the person standing at the door, or nothing."""
    try:
        return input(f"    {question} [y/N] ").strip().lower().startswith("y")
    except (EOFError, KeyboardInterrupt):
        print()
        raise SystemExit("    Stopped. Nothing was remembered.")


def main() -> int:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--lock", metavar="ROOM",
                    help='a studio number (1), a name ("Studio 1") '
                         'or a serial (BK5433491)')
    ap.add_argument("--list", action="store_true",
                    help="print the terminals and the lock's users, then stop")
    args = ap.parse_args()

    # **`--list` works without a lock**, because the account's terminals are
    # the half of the answer that needs neither a room nor a database --
    # and a `--list` that insisted on a lock sent somebody to the very
    # lookup that was failing, which is how the first run of this went.
    if not args.lock and not args.list:
        ap.error("--lock is required -- a studio number, a name or a serial. "
                 "(--list on its own prints the account's terminals.)")

    serial, where = resolve(args.lock) if args.lock else ("", "")
    if serial:
        print(f"\n  {where or 'lock'}: {serial}")

    try:
        client = door._client()
    except Exception as exc:                                # noqa: BLE001
        raise SystemExit(f"\n  Cannot talk to EZVIZ: "
                         f"{exc.__class__.__name__}: {exc}\n"
                         f"  Run scripts/ezviz_signin.py first.")

    try:
        terms = facts(client, serial)
        if args.list:
            return 0
        if not terms:
            raise SystemExit("\n  No bound terminal on the account. Open the "
                             "EZVIZ app on the academy's phone once.")

        print(f"\n  Watch the lock. Each attempt names the route "
              f"DoorLock/0 and differs only in the bind and `type`.\n")
        for label, bind, kind in candidates(terms):
            try:
                door._unlock(client, serial, bind, lock_type=kind)
            except door.DoorTrouble as exc:
                print(f"    refused   {label}\n              {exc.technical}")
                continue
            except Exception as exc:                        # noqa: BLE001
                print(f"    error     {label}\n              "
                      f"{exc.__class__.__name__}: {exc}")
                continue
            print(f"    ACCEPTED  {label}")
            if not ask("Did the lock actually open?"):
                print("              then the cloud took it and the lock did "
                      "not -- carrying on")
                continue
            door._save(door._bind_file(serial), bind)
            print(f"\n  Remembered for {serial} alone, in "
                  f"{door._bind_file(serial)}")
            if kind is None:
                print("  NOTE: this opened with no `type`, which the app's "
                      "fast path always sends.\n"
                      "        Say so -- door._unlock() needs that as a rung "
                      "before the kiosk can use it.")
            else:
                print("  The kiosk will now open this lock on its first "
                      "rung. Nothing else to change.")
            return 0

        print("\n  Nothing opened it. Every terminal on the account was "
              "refused by the\n  lock itself, both with and without `type`, "
              "on the route it declares.\n"
              "  That is the device declining the identity, not a network or "
              "a serial\n  fault -- so the next step is EZVIZ's own app: add "
              "this account's\n  terminal as a user of the lock, or enrol it "
              "the way the first one was.\n")
        return 1
    finally:
        try:
            client.close_session()
        except Exception:                                   # noqa: BLE001
            pass


if __name__ == "__main__":
    sys.exit(main())
