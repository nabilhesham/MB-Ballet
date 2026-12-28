#!/usr/bin/env python3
"""
Make each room's name agree with the lock it holds.

The academy relabelled its rooms: the room with the original lock is now
Studio 2 and the room with the lock bought beside it is Studio 1. Nothing
physical moved -- not the rooms, not the locks, not which room a class is
taught in. Only the names on the doors changed, so this renames two rows
and touches nothing else. Every class, session, booking and plan keeps
pointing at the room it already pointed at, which is the whole point:
a class in the room now called Studio 2 is the same class in the same
room it was yesterday.

A fresh install already lands this way (access.DEFAULT_STUDIOS), so this is
only for a database that was created before the relabelling -- which is the
academy's own.

**Keyed on the lock, never on the name, so running it twice is harmless.**
Swapping two names is the obvious way to write this and it is the wrong
one: it undoes itself on a second run, and nothing on screen would say
which way round the last run left things. Asking instead "does the room
holding EZVIZ_LOCK_SERIAL carry the first name in DEFAULT_STUDIOS?" has one
right answer however many times it is asked, and it reads the pairing from
the same place `_wire_locks()` does rather than keeping a second copy of it.

Counting is the default; --write applies.

    python scripts/rename_studios.py
    python scripts/rename_studios.py --write
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import config                                    # noqa: E402

config.load_env()

import access                                    # noqa: E402
import repo as data                              # noqa: E402


def plan(repo):
    """What each room should be called, from the lock it holds."""
    serials = config.ezviz_serials()
    want = {s: n for n, s in zip(access.DEFAULT_STUDIOS, serials) if s}
    rooms = repo.find("studios", sort=[("id", 1)])

    renames, already, unmatched = [], [], []
    for r in rooms:
        serial = (r.get("lock_serial") or "").strip()
        name = want.get(serial)
        if not name:
            # A room with no lock, or one whose lock .env does not name --
            # a third room typed in on the screen, say. There is nothing to
            # key on, so it is left exactly as it is and reported.
            unmatched.append(r)
        elif r["name"] == name:
            already.append(r)
        else:
            renames.append((r, name))
    return renames, already, unmatched


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true",
                    help="apply the renames (otherwise only report them)")
    args = ap.parse_args()

    repo = data.connect()
    try:
        renames, already, unmatched = plan(repo)

        print(f"\n  {config.describe()}\n")
        for r, name in renames:
            print(f"  rename   #{r['id']}  {r['name']!r} -> {name!r}"
                  f"   (lock {r['lock_serial']})")
        for r in already:
            print(f"  correct  #{r['id']}  {r['name']!r}   (lock {r['lock_serial']})")
        for r in unmatched:
            why = ("no lock on this room" if not (r.get("lock_serial") or "").strip()
                   else "its lock is not one of the two in .env")
            print(f"  left     #{r['id']}  {r['name']!r}   ({why})")

        if not renames:
            print("\n  Nothing to rename.\n")
            return
        if not args.write:
            print(f"\n  {len(renames)} room(s) would be renamed. "
                  f"Run again with --write to apply.\n")
            return

        with repo.begin():
            for r, name in renames:
                repo.update("studios", r["id"], {"name": name})
        print(f"\n  Renamed {len(renames)} room(s).\n")
    finally:
        repo.close()


if __name__ == "__main__":
    main()
