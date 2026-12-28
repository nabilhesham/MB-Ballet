"""
scripts/rename_studios.py -- the academy relabelled its rooms.

The script exists because the swap has to reach a database created before
the relabelling, and its one real hazard is that the obvious implementation
(swap the two names) undoes itself on a second run. Keyed on the lock, it
has one right answer however many times it is asked.
"""
import importlib.util
import os

import pytest

import access
import config


def _script():
    path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "scripts", "rename_studios.py")
    spec = importlib.util.spec_from_file_location("rename_studios", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def before(repo, monkeypatch):
    """Two rooms named the way they were before the relabelling."""
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL", "BK5433560")
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL_2", "BK5433491")
    repo.delete_where("studios", {})
    with repo.begin():
        repo.insert("studios", {"name": "Studio 1", "lock_serial": "BK5433560"})
        repo.insert("studios", {"name": "Studio 2", "lock_serial": "BK5433491"})
    return repo


def _names(repo):
    return {r["lock_serial"]: r["name"] for r in repo.find("studios")}


def test_the_room_keeps_its_lock_and_changes_its_name(before):
    """
    Nothing physical moved -- not the rooms, not the locks, not which room
    a class is taught in. Only the names did, so this is two renames and no
    other write at all.
    """
    mod = _script()
    renames, already, unmatched = mod.plan(before)
    assert [(r["name"], to) for r, to in renames] == [("Studio 1", "Studio 2"),
                                                      ("Studio 2", "Studio 1")]
    assert not already and not unmatched

    with before.begin():
        for r, name in renames:
            before.update("studios", r["id"], {"name": name})

    assert _names(before) == {"BK5433560": "Studio 2", "BK5433491": "Studio 1"}


def test_running_it_twice_is_harmless(before):
    """
    **The whole reason it is keyed on the lock.** Swapping two names is the
    obvious way to write this and it undoes itself on a second run, with
    nothing on screen saying which way round the last one left things.
    """
    mod = _script()
    for _ in range(2):
        renames, _already, _un = mod.plan(before)
        with before.begin():
            for r, name in renames:
                before.update("studios", r["id"], {"name": name})

    assert _names(before) == {"BK5433560": "Studio 2", "BK5433491": "Studio 1"}
    renames, already, _un = mod.plan(before)
    assert not renames and len(already) == 2


def test_a_room_it_cannot_key_on_is_left_alone_and_reported(before):
    """
    A third room typed in on the screen, or one with no lock: there is
    nothing to decide a name from, so it keeps the one it has. Renaming it
    on a guess would be worse than leaving it.
    """
    with before.begin():
        before.insert("studios", {"name": "Main Hall", "lock_serial": None})
        before.insert("studios", {"name": "Annexe", "lock_serial": "BK9999999"})

    mod = _script()
    renames, _already, unmatched = mod.plan(before)
    assert {r["name"] for r in unmatched} == {"Main Hall", "Annexe"}
    assert len(renames) == 2            # still only the two it can key on


def test_it_reads_the_pairing_from_the_same_place_the_app_does(before, monkeypatch):
    """
    Not a second copy of which serial means which room. Point `.env` the
    other way and the script follows, exactly as _wire_locks() would on a
    fresh install.
    """
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL", "BK5433491")
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL_2", "BK5433560")
    mod = _script()
    renames, already, _un = mod.plan(before)
    # The rooms are already named the way this (reversed) .env implies.
    assert not renames and len(already) == 2
    assert access.DEFAULT_STUDIOS == ("Studio 2", "Studio 1")
