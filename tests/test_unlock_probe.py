"""
The probe asks the lock, and asks the person -- it never decides by itself.

Its whole reason to exist is that EZVIZ answering 200 is not a door opening:
the academy's second lock reported OPENED for weeks on a request the cloud
took and the bolt never heard. So what is asserted here is that an
acceptance alone remembers nothing, that a human "yes" is what writes the
bind, and that every attempt names the route the device declares.
"""

import importlib.util
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import access                                                   # noqa: E402
import config                                                   # noqa: E402
import door                                                     # noqa: E402

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PATH = os.path.join(HERE, "scripts", "ezviz_unlock_probe.py")


def _script():
    spec = importlib.util.spec_from_file_location("ezviz_unlock_probe", PATH)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _Lock:
    """A lock that accepts exactly one (bind, type) pair at the cloud."""

    def __init__(self, opens_for=None, cloud_takes_everything=False):
        self.opens_for = opens_for          # (bind, lock_type) or None
        self.takes_all = cloud_takes_everything
        self._token = {"feature_code": "mine"}
        self.sent = []

    def get_terminals(self):
        return {"terminals": [
            {"sign": "s1", "userId": "u1", "name": "SM-F971B",
             "lastModifytime": "2026-01-01"},
            {"sign": "s2", "userId": "u2", "name": "iPhone",
             "lastModifytime": "2026-06-01"},
            {"sign": "mine", "userId": "u3", "name": "mb-ballet",
             "lastModifytime": "2026-07-01"},
        ]}

    def get_door_lock_users(self, serial):
        return {"userList": [{"userName": "marwan"}]}

    def _request_json(self, method, path, json_body=None):
        if "QueryRemoteUnlockRandomCode" in path:
            return {"meta": {"code": 200}, "data": {"randomCode": "R1"}}
        info = json_body["value"]["unLockInfo"]
        self.sent.append((path, info.get("bindCode"), info.get("type")))
        if self.takes_all or (info.get("bindCode"),
                              info.get("type")) == self.opens_for:
            return {"meta": {"code": 200}}
        return {"meta": {"code": 98324, "message": "manage failed!"}}

    def close_session(self):
        pass


def _run(monkeypatch, tmp_path, client, answers):
    """Drive main() against one lock, with canned answers from the person."""
    mod = _script()
    monkeypatch.setenv("EZVIZ_TOKEN_FILE", str(tmp_path / ".ezviz_token.json"))
    monkeypatch.setattr(door, "_client", lambda: client)
    monkeypatch.setattr(sys, "argv", ["probe", "--lock", "BK5433491"])
    said = list(answers)
    monkeypatch.setattr("builtins.input", lambda *_a: said.pop(0))
    try:
        code = mod.main()
    except SystemExit as exc:
        code = exc.code
    return mod, code


def test_an_acceptance_alone_remembers_nothing(monkeypatch, tmp_path):
    """
    **The bug this script exists for.** The cloud takes every request, so
    every attempt is "ACCEPTED" -- and the person says the lock did not
    move, every time. Nothing may be written, and the run must not claim
    success: that is precisely the state the app was in for weeks.
    """
    client = _Lock(cloud_takes_everything=True)
    mod, code = _run(monkeypatch, tmp_path, client, ["n"] * 12)
    assert code == 1, "a door nobody saw open is not a success"
    assert not os.path.exists(door._bind_file("BK5433491"))


def test_a_yes_from_the_person_is_what_writes_the_bind(monkeypatch, tmp_path):
    """The one authority there is, and the only thing that is remembered."""
    client = _Lock(opens_for=("s2u2", door.REMOTE_UNLOCK_TYPE))
    mod, code = _run(monkeypatch, tmp_path, client, ["y"])
    assert code == 0
    with open(door._bind_file("BK5433491"), encoding="utf-8") as fh:
        assert fh.read().strip() == "s2u2"
    # ...and that is the file the app reads first, so the kiosk is warm.
    assert door._load_bind("BK5433491") == "s2u2"


def test_the_bind_it_proves_is_one_the_app_would_also_build(
        monkeypatch, tmp_path):
    """
    A probe normalising the terminal list its own way could prove a bind
    `door.open_door()` can never assemble -- the script-opens-it-and-the-
    app-does-not shape this module keeps meeting. One list, asked twice.
    """
    client = _Lock(opens_for=("s2u2", door.REMOTE_UNLOCK_TYPE))
    mod, _ = _run(monkeypatch, tmp_path, client, ["y"])
    from_app = {t["sign"] + t["user_id"] for t in door.terminals(client)}
    from_probe = {bind for _l, bind, _k in
                  mod.candidates(door.terminals(client))}
    assert from_probe == from_app


def test_every_attempt_names_the_route_the_device_declares(
        monkeypatch, tmp_path):
    """
    The regression that caused all of this, from the script's side: a 200
    from `Video`/`1` proves nothing, so nothing here may ask there.
    """
    client = _Lock(cloud_takes_everything=False)
    _run(monkeypatch, tmp_path, client, [])
    assert client.sent, "no unlock was attempted at all"
    for path, _bind, _kind in client.sent:
        assert "/DoorLock/0/DoorLockMgr/" in path, path
        assert "/Video/" not in path, path


def test_both_halves_of_type_are_tried_for_each_terminal(monkeypatch, tmp_path):
    """
    "The one-time code *and* no type" is the combination nothing had sent:
    `_unlock()` always sends `type`, the library's shapes never send a code.
    """
    client = _Lock()
    _run(monkeypatch, tmp_path, client, [])
    kinds = {(bind, kind) for _p, bind, kind in client.sent}
    for bind in ("s1u1", "s2u2", "mineu3"):
        assert (bind, door.REMOTE_UNLOCK_TYPE) in kinds
        assert (bind, None) in kinds, "no-type was never sent"


def test_it_masks_the_bind_it_prints():
    """A bind grants door access, and this output gets pasted into chats."""
    mod = _script()
    assert mod.fingerprint("s2u2abcdefgh") == "...efgh"
    assert "s2u2abcd" not in mod.fingerprint("s2u2abcdefgh")


def test_it_resolves_a_room_the_way_the_app_does():
    """No second copy of "which room does `1` mean" -- see the relabelling."""
    body = open(PATH, encoding="utf-8").read()
    assert "access.studio_by_label" in body
    assert "access.door_target" in body
    # and it reuses the app's own unlock rather than rebuilding the payload
    assert "door._unlock(" in body
    assert "unLockInfo" not in body


@pytest.mark.parametrize("label,wanted", [("1", "Studio 1"),
                                          ("2", "Studio 2"),
                                          ("Studio 1", "Studio 1")])
def test_a_bare_number_is_a_name_not_an_id(conn, label, wanted):
    """
    The room with id 1 is called Studio 2 since the relabelling, so `--lock 1`
    must mean the room *called* Studio 1. Asserted on the shared resolver,
    which is why there is only one.
    """
    import repo as data
    repo = data.connect()
    try:
        repo.insert("studios", {"name": "Studio 2", "active": 1,
                                "lock_serial": "BK5433560"})
        repo.insert("studios", {"name": "Studio 1", "active": 1,
                                "lock_serial": "BK5433491"})
        assert access.studio_by_label(repo, label)["name"] == wanted
    finally:
        repo.close()
