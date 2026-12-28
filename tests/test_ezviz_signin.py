"""
The sign-in script shares the app's files and rules rather than copying them.

`unlock_dl05_fast.py` was a second implementation of all three and the two
drifted every way they could: python-dotenv against config.load_env(), a
token file resolved against the current directory against one beside
academy.db, and its own copy of the terminal rule. Each is a way for the
script to open the door and the app not to, on the same account and the
same laptop. What is asserted here is that this one owns none of it.
"""

import importlib.util
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import access                                                   # noqa: E402
import config                                                   # noqa: E402
import door                                                     # noqa: E402


def _script():
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(here, "scripts", "ezviz_signin.py")
    spec = importlib.util.spec_from_file_location("ezviz_signin", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_it_writes_where_the_app_reads(monkeypatch, tmp_path):
    """
    The one thing that makes a session the script leaves behind usable:
    both halves name the same file, because both ask config and door.
    """
    mod = _script()
    assert config.ezviz_token_file() == door.token_paths()[0]
    assert door.bind_paths()[0] == door.token_paths()[0] + ".bind"
    # And the script reaches for exactly those, not a path of its own.
    body = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "scripts", "ezviz_signin.py")).read()
    assert "config.ezviz_token_file()" in body
    assert "door.bind_paths()[0]" in body
    # Named in the docstring as the thing it replaced; never imported.
    assert "load_dotenv" not in body and "import dotenv" not in body
    assert mod.sign_in is not None


def test_it_uses_the_app_s_own_terminal_rule():
    """
    One copy of "skip our own terminal and skip hassio". The account that
    broke this carried a Home Assistant terminal, so the script picked the
    phone and the app picked the integration -- on one account, with only a
    code-10002 rejection to go on.
    """
    body = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "scripts", "ezviz_signin.py")).read()
    assert "door._fetch_bind_code(" in body
    assert "get_terminals" not in body


def test_open_resolves_a_room_the_way_the_kiosk_does(repo, monkeypatch):
    """
    --open 1, --open "Studio 2" and --open <serial> all end at the serial
    access.door_target() would pick, so proving the lock here proves the
    button there.
    """
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL", "BK5433560")
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL_2", "BK5433491")
    repo.delete_where("studios", {})
    access.ensure_studios(repo)
    mod = _script()

    sent = []
    monkeypatch.setattr(door, "_client", lambda: "client")
    monkeypatch.setattr(door, "_load_bind", lambda *a: "bind")
    monkeypatch.setattr(door, "_unlock", lambda c, s, b: sent.append(s))
    monkeypatch.setattr(mod.data, "connect", lambda: repo)
    monkeypatch.setattr(repo, "close", lambda: None)

    # Studio 1 is the room with the newer lock since the relabelling, and
    # Studio 2 the one with the original -- see access.DEFAULT_STUDIOS.
    for asked, serial in (("1", "BK5433491"), ("Studio 2", "BK5433560"),
                          ("studio 1", "BK5433491"), ("BK5433560", "BK5433560")):
        assert "Opened" in mod._unlock(asked), asked
        assert sent[-1] == serial, asked


def test_an_unknown_room_names_the_ones_that_exist(repo, monkeypatch):
    repo.delete_where("studios", {})
    access.ensure_studios(repo)
    mod = _script()
    monkeypatch.setattr(mod.data, "connect", lambda: repo)
    monkeypatch.setattr(repo, "close", lambda: None)

    out = mod._unlock("Studio 9")

    assert "No studio called 'Studio 9'" in out
    assert "Studio 1, Studio 2" in out


def test_a_failed_unlock_shows_the_technical_half(repo, monkeypatch):
    """
    The reason to run this by hand at all: the kiosk never shows
    `technical`, and it is the only thing that tells an expired session
    from a refused bind from a serial the cloud has never heard of.
    """
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL", "BK5433560")
    repo.delete_where("studios", {})
    access.ensure_studios(repo)
    mod = _script()
    monkeypatch.setattr(mod.data, "connect", lambda: repo)
    monkeypatch.setattr(repo, "close", lambda: None)
    monkeypatch.setattr(door, "_client",
                        lambda: (_ for _ in ()).throw(RuntimeError("Token expired")))

    # Studio 2, because only EZVIZ_LOCK_SERIAL is set here and that is the
    # room it seeds -- asking for the room with no lock would be refused by
    # name before anything reached the cloud, which is a different failure.
    out = mod._unlock("2")

    assert "Did not open" in out
    assert "Token expired" in out


def test_signing_in_needs_both_halves_of_the_account(monkeypatch):
    mod = _script()
    monkeypatch.delenv("EZVIZ_PASSWORD", raising=False)
    monkeypatch.setenv("EZVIZ_EMAIL", "someone@example.com")

    with pytest.raises(SystemExit) as exc:
        mod.sign_in()

    assert "EZVIZ_EMAIL and EZVIZ_PASSWORD" in str(exc.value)
