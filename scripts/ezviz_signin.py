#!/usr/bin/env python3
"""
Sign in to EZVIZ once, and leave the session where the app reads it.

**The first sign-in is not the app's job and never will be.** It can want
an SMS code, and nothing inside a server is attached to a console to type
one into -- so `door._client()` uses the session it finds and says so when
there is none. This is the other half of that split: the one place a person
and a terminal are both present.

**It exists because the script it replaces was a second implementation of
the same thing, and the two drifted exactly as predicted.**
`unlock_dl05_fast.py` reads `.env` through python-dotenv while the app
reads it through `config.load_env()`; it resolves its token file against
the current directory while the app looks beside `academy.db`; and it had
its own copy of the terminal rule. Every one of those is a way for the
script to open the door and the app not to, on the same account, on the
same laptop -- which is a report this project has already had more than
once. So this one imports `config`, `door` and `access` and owns none of
it:

    the settings     config.load_env(), so one `.env` means one thing
    the files        config.ezviz_token_file() and door.bind_paths()[0],
                     which is where the app looks first
    the terminal     door._fetch_bind_code(), one copy of the rule
    the unlock       door.open_door() via access.door_target(), so --open
                     opens exactly what the kiosk's button would

Run it when the kiosk says there is no session, or when the banner says the
saved one has expired:

    python scripts/ezviz_signin.py              # sign in, save the session
    python scripts/ezviz_signin.py --open 1     # ... and prove Studio 1 opens
    python scripts/ezviz_signin.py --open BK5433560

**A packaged build does not read the file this writes.** It reads one
beside the executable, so the last line says which file to copy where --
the step whose absence is the commonest way to arrive at "no session is
saved on this computer" with the file in plain sight.
"""

from __future__ import annotations

import argparse
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config                                                   # noqa: E402

config.load_env()

import access                                                   # noqa: E402
import door                                                     # noqa: E402
import repo as data                                             # noqa: E402


def sign_in():
    """
    A client from a real username-and-password login, SMS code and all.

    `door._client()` deliberately cannot do this. The library raises a
    distinct exception when EZVIZ wants the code, which is the only thing
    that tells "wrong password" apart from "second factor, as designed".
    """
    from pyezvizapi import EzvizAuthVerificationCode, EzvizClient

    email = os.environ.get("EZVIZ_EMAIL")
    password = os.environ.get("EZVIZ_PASSWORD")
    if not (email and password):
        sys.exit("Set EZVIZ_EMAIL and EZVIZ_PASSWORD in .env, then run this "
                 "again. They are needed for this one sign-in and nothing "
                 "else -- the app runs on the session it leaves behind.")

    client = EzvizClient(email, password,
                         os.environ.get("EZVIZ_REGION") or "apiieu.ezvizlife.com")
    print(f"Signing in as {email} ...")
    try:
        client.login()
    except EzvizAuthVerificationCode:
        print(f"EZVIZ has sent a verification code to {email}.")
        while True:
            code = input("Type the code from that message (digits only): ").strip()
            if code.isdigit():
                break
            print("Digits only -- the code from the message, not the address.")
        client.login(sms_code=int(code))
    return client


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.strip().splitlines()[0])
    ap.add_argument("--open", metavar="ROOM", default=None,
                    help="prove it works: a studio number (1), a studio name "
                         "(\"Studio 2\") or a serial (BK5433560)")
    args = ap.parse_args()

    # **Say what is there before replacing it.** A session that merely
    # expired still carries a refresh token, and the library renews from
    # one on a real 401 -- so somebody running this may not have needed to,
    # and should be able to see that afterwards.
    was = door.session_file()
    if was:
        print(f"Replacing the session in {was}")
    print()

    client = sign_in()
    token_file = config.ezviz_token_file()
    door._save(token_file, json.dumps(client._token))
    print(f"Signed in. Session saved to {token_file}")

    # The bind too, in the same run. It is stable, so the app re-fetches it
    # only when missing -- but fetching it here means the next unlock is the
    # two round trips it is supposed to be rather than three, and it proves
    # a phone is linked while somebody is still watching.
    try:
        bind = door._fetch_bind_code(client)
        door._save(door.bind_paths()[0], bind)
        print(f"Phone bind saved to {door.bind_paths()[0]}")
    except Exception as exc:                                  # noqa: BLE001
        print(f"Could not look the phone bind up ({exc}).")
        print("The app will try again by itself on the first unlock.")
    finally:
        try:
            client.close_session()
        except Exception:                                     # noqa: BLE001
            pass

    if args.open:
        print()
        print(_unlock(args.open))

    print()
    print("If reception runs the packaged build, copy this file in beside "
          "the executable -- next to academy.db, where the app looks:")
    print(f"    {os.path.basename(token_file)}")
    print(f"    {os.path.basename(door.bind_paths()[0])}")
    return 0


def _unlock(room: str) -> str:
    """
    Open what the kiosk's own button would, named the same way.

    A serial goes straight through, so a lock that is not on any room yet
    can still be tested; anything else is resolved through
    access.door_target(), which is the single rule deciding which lock a
    room means -- including the `.env` fallback and its scope.
    """
    if config.looks_like_a_serial(room) and not room.isdigit():
        r = door.open_door(room)
        return f"{'Opened' if r['ok'] else 'Did not open'}: "\
               f"{r['detail']}{_why(r)}"

    repo = data.connect()
    try:
        rooms = repo.find("studios", {})
        by_name = {s["name"].casefold(): s for s in rooms}
        # **Name first, id only as a fallback, and a bare number is a
        # name.** It used to be the other way round, which was the same
        # answer right up until the academy relabelled its rooms: the room
        # with id 1 is called Studio 2 now, so `--open 1` opened Studio 2
        # while plainly meaning Studio 1. This is the script somebody runs
        # when a door is already not working, so handing them the wrong
        # room costs a whole round of diagnosis -- which this door has
        # spent several of already.
        found = (by_name.get(room.casefold())
                 or by_name.get(f"studio {room}".casefold())
                 or {str(s["id"]): s for s in rooms}.get(room))
        if not found:
            names = ", ".join(sorted({s["name"] for s in rooms}))
            return f"No studio called {room!r}. There is: {names}"
        target = access.door_target(repo, studio_id=found["id"])
    finally:
        repo.close()

    r = door.open_door(target["serial"], target["name"])
    return f"{'Opened' if r['ok'] else 'Did not open'}: {r['detail']}{_why(r)}"


def _why(r: dict) -> str:
    """The technical half, which is the whole point of running this by hand."""
    return f"\n    {r['technical']}" if r.get("technical") else ""


if __name__ == "__main__":
    raise SystemExit(main())
