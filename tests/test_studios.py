"""
Rooms: the studio a class is taught in, and the cascade onto its sessions.

The academy has two. A class names the room it is normally in, a session
inherits it and can be moved on its own, and `slot_conflict()` is scoped to
one room — which is the whole reason a second room is worth having, and what
tests/test_scheduling.py pins. This file is about the rest of it: the
cascade, the fallback, the startup repair, and the Studios screen's routes.
"""

import pytest
from fastapi.testclient import TestClient

import access
import config
import door
import db
from fixtures import add_session


@pytest.fixture
def client(academy):
    import server
    with TestClient(server.app) as c:
        c.academy = academy
        yield c


def _class_body(repo, clid, **over):
    c = repo.get("classes", clid)
    body = {"name": c["name"], "description": c["description"],
            "colour": c["colour"], "duration_hours": c["duration_hours"],
            "level": c["level"], "instructor_id": c["instructor_id"],
            "studio_id": c["studio_id"]}
    body.update(over)
    return body


# --------------------------------------------------------- the cascade

def test_moving_a_class_moves_its_upcoming_sessions(client):
    """
    What somebody means by changing a class's room: the timetable follows.
    The same cascade the instructor has, and deliberately not the one the
    length has — see api/classes.py.
    """
    a = client.academy
    soon = add_session(a.repo, a.ballet, a.ana, db.now() + 5 * 86400, 1.5,
                       studio_id=a.studio1)

    r = client.put(f"/api/classes/{a.ballet}",
                   json=_class_body(a.repo, a.ballet, studio_id=a.studio2))

    assert r.status_code == 200, r.text
    assert r.json()["moved_sessions"] >= 1
    assert r.json()["studio_clashes"] == []
    assert a.repo.get("sessions", soon)["studio_id"] == a.studio2
    assert a.repo.get("classes", a.ballet)["studio_id"] == a.studio2


def test_a_past_session_keeps_the_room_it_was_taught_in(client):
    """
    History is not rewritten. The cascade's window is the same one the
    instructor's uses: upcoming and still scheduled.
    """
    a = client.academy
    past = add_session(a.repo, a.ballet, a.ana, db.now() - 5 * 86400, 1.5,
                       status="completed", studio_id=a.studio1)

    client.put(f"/api/classes/{a.ballet}",
               json=_class_body(a.repo, a.ballet, studio_id=a.studio2))

    assert a.repo.get("sessions", past)["studio_id"] == a.studio1


def test_a_cancelled_session_is_not_moved(client):
    a = client.academy
    off = add_session(a.repo, a.ballet, a.ana, db.now() + 5 * 86400, 1.5,
                      status="cancelled", studio_id=a.studio1)

    client.put(f"/api/classes/{a.ballet}",
               json=_class_body(a.repo, a.ballet, studio_id=a.studio2))

    assert a.repo.get("sessions", off)["studio_id"] == a.studio1


def test_a_session_that_cannot_move_stays_and_is_named(client):
    """
    The one thing a room cascade can hit: the other room is already busy at
    that hour. Two classes running at once in two rooms is legal — moving
    one of them into the other's room is exactly how that becomes a clash,
    and laying them over each other would give back the double booking
    slot_conflict() exists to prevent.
    """
    a = client.academy
    when = db.now() + 6 * 86400
    blocked = add_session(a.repo, a.ballet, a.ana, when, 1.5, studio_id=a.studio1)
    add_session(a.repo, a.flex, a.bea, when, 1.0, studio_id=a.studio2)

    r = client.put(f"/api/classes/{a.ballet}",
                   json=_class_body(a.repo, a.ballet, studio_id=a.studio2))

    assert r.status_code == 200, r.text
    said = r.json()["studio_clashes"]
    assert len(said) == 1, said
    assert "Evening Flexibility" in said[0], said
    assert a.repo.get("sessions", blocked)["studio_id"] == a.studio1, \
        "it stays where it is rather than being laid over the other class"


def test_the_rest_of_the_class_still_moves(client):
    """One blocked date must not cost the others, the same way one taken
    evening does not cost a term."""
    a = client.academy
    when = db.now() + 6 * 86400
    add_session(a.repo, a.ballet, a.ana, when, 1.5, studio_id=a.studio1)
    add_session(a.repo, a.flex, a.bea, when, 1.0, studio_id=a.studio2)
    free = add_session(a.repo, a.ballet, a.ana, db.now() + 9 * 86400, 1.5,
                       studio_id=a.studio1)

    r = client.put(f"/api/classes/{a.ballet}",
                   json=_class_body(a.repo, a.ballet, studio_id=a.studio2))

    assert len(r.json()["studio_clashes"]) == 1
    assert a.repo.get("sessions", free)["studio_id"] == a.studio2


def test_two_of_its_own_sessions_cannot_both_move_into_one_room(academy):
    """
    The case the batch has to catch itself. Two sessions of one class that
    overlap are legal while they are in different rooms; moving both into a
    third room would lay them over each other, so the second is refused
    against the first — which is only possible because accepted moves are
    accumulated as it goes.
    """
    a = academy
    when = db.now() + 7 * 86400
    first = add_session(a.repo, a.ballet, a.ana, when, 1.5, studio_id=a.studio1)
    second = add_session(a.repo, a.ballet, a.ana, when, 1.5, studio_id=a.studio2)

    out = access.restudio_sessions(a.repo, a.ballet, a.studio2)

    placed = {a.repo.get("sessions", s)["studio_id"] for s in (first, second)}
    assert placed == {a.studio1, a.studio2}, "they did not both end up in one room"
    assert len(out["skipped"]) == 1, out


def test_an_omitted_room_keeps_the_class_where_it_is_not_the_default(client):
    """
    **The bug the relabelling exposed, guarded so it cannot come back.**
    A PUT that omits `studio_id` used to resolve to the academy's default
    room rather than the class's own -- and since the room cascades, every
    upcoming session followed it there. That was invisible while the
    default happened to be the room the class was already in, which it was
    for every class until the rooms were relabelled and the default moved.

    This puts the class in the room that is *not* the default, so the two
    can never coincide and hide it again.
    """
    a = client.academy
    home = access.default_studio(a.repo)
    other = next(r["id"] for r in a.repo.find("studios") if r["id"] != home)
    a.repo.update("classes", a.ballet, {"studio_id": other})
    a.repo.update_where("sessions", {"class_id": a.ballet}, {"studio_id": other})

    body = _class_body(a.repo, a.ballet)
    body.pop("studio_id", None)
    r = client.put(f"/api/classes/{a.ballet}", json=body)

    assert r.status_code == 200, r.text
    assert a.repo.get("classes", a.ballet)["studio_id"] == other, \
        "an omitted room moved the class to the default"
    assert r.json()["moved_sessions"] == 0
    assert all(sn["studio_id"] == other
               for sn in a.repo.find("sessions", {"class_id": a.ballet}))


def test_leaving_the_room_unset_moves_nothing(client):
    """A class with no room does not drag its sessions out of theirs."""
    a = client.academy
    soon = add_session(a.repo, a.ballet, a.ana, db.now() + 5 * 86400, 1.5,
                       studio_id=a.studio1)

    r = client.put(f"/api/classes/{a.ballet}",
                   json=_class_body(a.repo, a.ballet, studio_id=None))

    assert r.json()["moved_sessions"] == 0
    assert a.repo.get("sessions", soon)["studio_id"] == a.studio1


# --------------------------------------------------------- the session's own

def test_a_session_can_be_moved_to_the_other_room_on_its_own(client):
    """A makeup class in the spare room is one row, not a class change."""
    a = client.academy
    sid = add_session(a.repo, a.ballet, a.ana, db.now() + 8 * 86400, 1.5,
                      studio_id=a.studio1)

    r = client.put(f"/api/sessions/{sid}", json={"studio_id": a.studio2})

    assert r.status_code == 200, r.text
    assert a.repo.get("sessions", sid)["studio_id"] == a.studio2
    assert a.repo.get("classes", a.ballet)["studio_id"] == a.studio1, \
        "the class is unchanged"


def test_moving_a_session_into_a_busy_room_is_refused(client):
    """
    The edit re-checks the slot, the same way a move or a stretch does —
    a room change is a change of which slot the session wants.
    """
    a = client.academy
    when = db.now() + 8 * 86400
    sid = add_session(a.repo, a.ballet, a.ana, when, 1.5, studio_id=a.studio1)
    add_session(a.repo, a.flex, a.bea, when, 1.0, studio_id=a.studio2)

    r = client.put(f"/api/sessions/{sid}", json={"studio_id": a.studio2})

    assert r.status_code == 400
    assert "Studio 2" in r.json()["detail"], r.json()
    assert a.repo.get("sessions", sid)["studio_id"] == a.studio1


def test_the_room_is_on_the_session_page(client):
    a = client.academy
    sid = add_session(a.repo, a.ballet, a.ana, db.now() + 8 * 86400, 1.5,
                      studio_id=a.studio2)
    row = client.get(f"/api/sessions/{sid}").json()
    assert row["studio_id"] == a.studio2
    assert row["studio_name"] == "Studio 2"


def test_the_room_is_on_the_timetable(client):
    """The Sessions list and the calendar read the same payload."""
    a = client.academy
    rows = client.get("/api/sessions").json()
    assert rows, "precondition: the fixture has a timetable"
    assert {r["studio_name"] for r in rows} == {"Studio 1", "Studio 2"}


# --------------------------------------------------------- the startup repair

def test_startup_gives_a_bare_database_its_rooms(repo):
    out = access.ensure_studios(repo)
    assert out["created"] == len(access.DEFAULT_STUDIOS)
    assert [s["name"] for s in repo.find("studios", sort=[("id", 1)])] \
        == list(access.DEFAULT_STUDIOS)


def test_it_does_not_make_a_second_set_on_the_next_start(repo):
    access.ensure_studios(repo)
    again = access.ensure_studios(repo)
    assert again["created"] == 0
    assert repo.count("studios") == len(access.DEFAULT_STUDIOS)


def test_everything_unplaced_is_given_a_room(academy):
    """
    A database written before studios existed has a NULL studio on every
    class and session. That is not a legitimate state — slot_conflict()
    compares rooms, so a session in no room clashes with nothing — which is
    why this is a repair run on every start rather than a one-shot
    migration.
    """
    a = academy
    a.repo.update_where("classes", {}, {"studio_id": None})
    a.repo.update_where("sessions", {}, {"studio_id": None})

    out = access.ensure_studios(a.repo)

    assert out["created"] == 0, "the fixture already has its rooms"
    assert out["placed"] == a.repo.count("classes") + a.repo.count("sessions")
    home = a.repo.find("studios", sort=[("id", 1)])[0]["id"]
    assert a.repo.find_one("sessions", {"studio_id": None}) is None
    assert a.repo.get("classes", a.ballet)["studio_id"] == home


def test_an_archived_room_is_not_where_things_are_put(repo):
    """
    Placing a class into an archived room would hide it from the forms the
    moment it was placed.
    """
    gone = repo.insert("studios", {"name": "Old room", "active": 0})
    live = repo.insert("studios", {"name": "Main room", "active": 1})
    assert gone < live, "precondition: the archived one is first by id"
    cl = repo.insert("classes", {"name": "Ballet", "active": 1})

    access.ensure_studios(repo)

    assert repo.get("classes", cl)["studio_id"] == live


# --------------------------------------------------------- the Studios screen

def test_the_list_says_what_is_riding_on_each_room(client):
    a = client.academy
    rows = {s["name"]: s for s in client.get("/api/studios").json()}
    assert set(rows) == {"Studio 1", "Studio 2"}
    assert rows["Studio 1"]["classes"] == 1
    assert rows["Studio 2"]["classes"] == 1
    assert rows["Studio 1"]["upcoming"] >= 1, a.today_ballet


def test_a_room_is_created_edited_and_archived(client):
    made = client.post("/api/studios", json={"name": "Studio 3",
                                             "lock_serial": "BK0000001"})
    assert made.status_code == 200, made.text
    sid = made.json()["id"]

    client.put(f"/api/studios/{sid}", json={"name": "The annexe",
                                            "notes": "Upstairs",
                                            "lock_serial": "BK0000002"})
    row = next(s for s in client.get("/api/studios").json() if s["id"] == sid)
    assert row["name"] == "The annexe"
    assert row["lock_serial"] == "BK0000002"
    assert row["notes"] == "Upstairs"

    assert client.delete(f"/api/studios/{sid}").status_code == 200
    assert sid not in [s["id"] for s in client.get("/api/studios").json()]
    assert sid in [s["id"] for s in
                   client.get("/api/studios?status=archived").json()]

    assert client.post(f"/api/studios/{sid}/unarchive").status_code == 200
    assert sid in [s["id"] for s in client.get("/api/studios").json()]


def test_a_room_needs_a_name(client):
    r = client.post("/api/studios", json={"name": "   "})
    assert r.status_code == 400
    assert "name" in r.json()["detail"].lower()


def test_the_last_room_cannot_be_archived(client):
    """
    An academy with no active room cannot schedule anything, and no screen
    could get itself out of that.
    """
    a = client.academy
    assert client.delete(f"/api/studios/{a.studio2}").status_code == 200
    last = client.delete(f"/api/studios/{a.studio1}")
    assert last.status_code == 400
    assert "only room" in last.json()["detail"]
    assert client.get("/api/studios").json(), "one is still active"


def test_archiving_a_room_in_use_says_what_still_names_it(client):
    """
    Allowed, not refused: the rows keep pointing at it, so the timetable is
    unchanged and the room's slots are still held. It just stops being
    offered when scheduling.
    """
    a = client.academy
    r = client.delete(f"/api/studios/{a.studio2}")
    assert r.status_code == 200
    assert r.json()["still_named_by"] >= 1
    assert a.repo.get("classes", a.flex)["studio_id"] == a.studio2


def test_a_hard_delete_is_refused_while_anything_names_it(client):
    a = client.academy
    r = client.delete(f"/api/studios/{a.studio2}?hard=true")
    assert r.status_code == 400
    assert "archive it instead" in r.json()["detail"]
    assert client.get("/api/studios").json()


def test_a_room_nothing_names_can_be_deleted_outright(client):
    sid = client.post("/api/studios", json={"name": "Spare"}).json()["id"]
    assert client.delete(f"/api/studios/{sid}?hard=true").status_code == 200
    assert sid not in [s["id"] for s in client.get("/api/studios").json()]
    assert sid not in [s["id"] for s in
                       client.get("/api/studios?status=archived").json()]


# ------------------------------------------------------------- the doors
#
# One lock per room, which is the whole reason the second lock was bought.
# door.py knows EZVIZ and nothing else, so resolving a session or a studio
# into a serial is access.door_target()'s job -- these hold that rule.

def test_the_room_a_session_is_in_decides_which_lock_opens(client, monkeypatch):
    """
    The kiosk has just checked somebody into a session and wants *that*
    room's door. Naming the session is how it asks.
    """
    a = client.academy
    a.repo.update("studios", a.studio1, {"lock_serial": "BK-ONE"})
    a.repo.update("studios", a.studio2, {"lock_serial": "BK-TWO"})
    seen = []
    monkeypatch.setattr(door, "open_door",
                        lambda serial=None, where=None: (
                            seen.append((serial, where)),
                            {"ok": True, "detail": f"{where} opened", "ms": 1})[1])

    sid = a.repo.find_one("sessions", {"studio_id": a.studio2})["id"]
    r = client.post("/api/access/door/open", json={"session_id": sid}).json()

    assert seen == [("BK-TWO", "Studio 2")]
    assert r["studio"] == "Studio 2"
    assert r["detail"] == "Studio 2 opened"


def test_the_sidebar_buttons_name_a_studio_instead(client, monkeypatch):
    """The other half of the same question: no session, just a room."""
    a = client.academy
    a.repo.update("studios", a.studio1, {"lock_serial": "BK-ONE"})
    seen = []
    monkeypatch.setattr(door, "open_door",
                        lambda serial=None, where=None: (
                            seen.append((serial, where)),
                            {"ok": True, "detail": "ok", "ms": 1})[1])

    client.post("/api/access/door/open", json={"studio_id": a.studio1})

    assert seen == [("BK-ONE", "Studio 1")]


def test_a_room_with_no_serial_falls_back_to_the_env_lock(client, monkeypatch):
    """
    The upgrade path, and the reason the fallback exists at all. An academy
    that has been running one lock has its serial in `.env` and nowhere
    else; ensure_studios() then gives it two rooms with no serials, and
    without this the door would stop working on the next start.
    """
    a = client.academy
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL", "BK-FROM-ENV")
    a.repo.update("studios", a.studio1, {"lock_serial": None})
    seen = []
    monkeypatch.setattr(door, "open_door",
                        lambda serial=None, where=None: (
                            seen.append((serial, where)),
                            {"ok": True, "detail": "ok", "ms": 1})[1])

    client.post("/api/access/door/open", json={"studio_id": a.studio1})

    assert seen == [("BK-FROM-ENV", "Studio 1")]


def test_a_rooms_own_serial_beats_the_env_one(client, monkeypatch):
    a = client.academy
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL", "BK-FROM-ENV")
    a.repo.update("studios", a.studio2, {"lock_serial": "BK-TWO"})
    seen = []
    monkeypatch.setattr(door, "open_door",
                        lambda serial=None, where=None: (
                            seen.append((serial, where)),
                            {"ok": True, "detail": "ok", "ms": 1})[1])

    client.post("/api/access/door/open", json={"studio_id": a.studio2})

    assert seen == [("BK-TWO", "Studio 2")]


def test_once_one_room_is_named_a_blank_room_has_no_lock(client, monkeypatch):
    """
    **The .env fallback stops the moment locks are named per room.** With
    Studio 2 on its own serial, a blank Studio 1 means there is no lock on
    that door -- not that it opens whichever lock .env names, which by then
    is Studio 2's neighbour's. The difference is "Open Studio 1" doing
    nothing versus opening the wrong door, and only one of those is a
    failure anybody can see.
    """
    a = client.academy
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL", "BK-FROM-ENV")
    a.repo.update("studios", a.studio1, {"lock_serial": None})
    a.repo.update("studios", a.studio2, {"lock_serial": "BK-TWO"})

    rooms = {r["name"]: r for r in client.get("/api/access/door").json()["studios"]}

    assert rooms["Studio 1"]["source"] == "none"
    assert rooms["Studio 1"]["door"] is False
    assert rooms["Studio 2"]["source"] == "studio"

    # And nothing opens for the blank room, rather than the other's lock.
    # Asked for real, down to door.py: no serial, and a sentence saying so.
    r = client.post("/api/access/door/open",
                    json={"studio_id": a.studio1}).json()
    assert r["ok"] is False
    assert r["detail"] == "No lock is set up for Studio 1 — open the door by hand"


def test_the_fallback_still_covers_a_room_nobody_has_named(client, monkeypatch):
    """
    The other side of the same rule, and the reason it exists: while no
    room has a lock of its own, every room goes on opening the one .env
    names. That is the academy that has been running a single lock.
    """
    a = client.academy
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL", "BK-FROM-ENV")
    for sid in (a.studio1, a.studio2):
        a.repo.update("studios", sid, {"lock_serial": None})

    rooms = {r["name"]: r for r in client.get("/api/access/door").json()["studios"]}

    assert all(r["source"] == "env" and r["door"] for r in rooms.values())


def test_a_room_with_no_lock_anywhere_offers_no_door(client, monkeypatch):
    """Which is how the kiosk knows not to draw a button for it."""
    a = client.academy
    monkeypatch.delenv("EZVIZ_LOCK_SERIAL", raising=False)
    a.repo.update("studios", a.studio1, {"lock_serial": None})
    a.repo.update("studios", a.studio2, {"lock_serial": "BK-TWO"})

    r = client.get("/api/access/door").json()
    rooms = {x["name"]: x for x in r["studios"]}

    assert rooms["Studio 1"]["door"] is False
    assert rooms["Studio 1"]["source"] == "none"
    assert rooms["Studio 2"]["door"] is True
    # Something can be opened, so the kiosk still shows its door line.
    assert r["configured"] is True


def test_the_already_checked_in_refusal_names_its_session(academy):
    """
    It is the one refusal that opens a door, and with a lock on each room
    "open the door" is not a complete instruction any more -- the kiosk
    needs to know which session they are already in to know which room.
    """
    repo = academy.repo
    first = access.verify(repo, academy.dual_ballet_card)
    assert first["granted"] is True
    access.check_in(repo, first["event_id"])

    again = access.verify(repo, academy.dual_ballet_card)

    assert again["code"] == "already_checked_in"
    assert again["session_id"] == first["session"]["id"]


# ----------------------------------------------- the default is Studio 1
#
# A row in no room is the one state slot_conflict() cannot reason about: it
# clashes with other roomless rows and nothing else, which is the double
# booking the rule exists to prevent. So nothing that can carry a room is
# written without one -- see access.default_studio().

def test_a_class_created_with_no_room_lands_in_the_first_one(client):
    a = client.academy
    cid = client.post("/api/classes", json={"name": "Jazz"}).json()["id"]
    # The default room, whichever it is -- see access.DEFAULT_STUDIOS for
    # why the first room created is the one called Studio 2.
    assert a.repo.get("classes", cid)["studio_id"] == access.default_studio(a.repo)


def test_a_class_edit_that_omits_the_room_does_not_clear_it(client):
    """
    It used to write NULL straight through, so a save from any caller that
    left the field out quietly un-placed the class -- and its next session
    with it.
    """
    a = client.academy
    cl = a.repo.get("classes", a.flex)
    assert cl["studio_id"] == a.studio2

    r = client.put(f"/api/classes/{a.flex}", json={"name": cl["name"]})

    assert r.status_code == 200
    assert a.repo.get("classes", a.flex)["studio_id"] is not None


def test_a_session_of_a_roomless_class_still_gets_a_room(client):
    """
    The ladder's last rung. A class with no room cannot hand one down, and
    the session must not be written without one anyway.
    """
    a = client.academy
    a.repo.update("classes", a.ballet, {"studio_id": None})

    sid = client.post("/api/sessions", json={
        "class_id": a.ballet, "starts_at": db.now() + 40 * 86400,
        "duration_hours": 1.0}).json()["id"]

    # The default room, whichever it is -- not Studio 1 by name. The academy
    # relabelled its rooms and the default went with the room, so a test
    # naming one asserts the label instead of the rule.
    assert a.repo.get("sessions", sid)["studio_id"] == access.default_studio(a.repo)


def test_a_term_of_a_roomless_class_still_gets_a_room(client):
    a = client.academy
    a.repo.update("classes", a.ballet, {"studio_id": None})

    r = client.post("/api/sessions/repeat", json={
        "class_id": a.ballet, "starts_at": db.now() + 60 * 86400,
        "weeks": 2, "duration_hours": 1.0})

    assert r.status_code == 200 and r.json()["created"] >= 1
    made = a.repo.find("sessions", {"class_id": a.ballet,
                                    "starts_at": {"gt": db.now() + 59 * 86400}})
    # The default room, whichever it is -- not Studio 1 by name. The academy
    # relabelled its rooms and the default went with the room, so a test
    # naming one asserts the label instead of the rule.
    home = access.default_studio(a.repo)
    assert made and all(s["studio_id"] == home for s in made)


def test_the_default_skips_an_archived_room(academy):
    """
    Active, not merely first. Placing a class into an archived room would
    hide it from the forms the moment it was placed.
    """
    repo = academy.repo
    repo.update("studios", academy.studio1, {"active": 0})
    assert access.default_studio(repo) == academy.studio2


def test_every_class_and_session_already_in_the_database_gets_a_room(academy):
    """
    The upgrade: the academy's own database predates studios, so every row
    in it arrives with NULL. ensure_studios() places them in Studio 1, and
    it is the same room every later write falls back to.
    """
    repo = academy.repo
    repo.update_where("classes", {}, {"studio_id": None})
    repo.update_where("sessions", {}, {"studio_id": None})

    out = access.ensure_studios(repo)

    assert out["placed"] > 0
    home = access.default_studio(repo)
    # Studio 2 since the relabelling: the default is the first *active*
    # room, and the room created first is the one with the original lock,
    # which the academy now calls Studio 2. See access.DEFAULT_STUDIOS.
    assert home == academy.studio2
    assert not repo.find("classes", {"studio_id": None})
    assert not repo.find("sessions", {"studio_id": None})
    assert all(c["studio_id"] == home for c in repo.find("classes"))


def test_both_locks_are_wired_from_env_by_room_name(repo, monkeypatch):
    """
    One serial per room, in room order. `.env` is where a new reception
    laptop is set up, so both locks go there and each lands on its room.

    **Paired by position in DEFAULT_STUDIOS, not by the number in the key.**
    The academy relabelled its rooms without moving either lock, so the
    first room created is Studio 2 and `EZVIZ_LOCK_SERIAL` -- the original
    lock -- is the one it gets. Reading the `_2` as "Studio 2" would wire
    each room to the other's door.
    """
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL", "BK5433560")
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL_2", "BK5433491")
    repo.delete_where("studios", {})

    out = access.ensure_studios(repo)

    assert out["wired"] == 2
    first, second = repo.find("studios", sort=[("id", 1)])
    assert (first["name"], first["lock_serial"]) == ("Studio 2", "BK5433560")
    assert (second["name"], second["lock_serial"]) == ("Studio 1", "BK5433491")
    assert access.door_target(repo, studio_id=first["id"])["serial"] == "BK5433560"
    assert access.door_target(repo, studio_id=second["id"])["serial"] == "BK5433491"
    # The room everything falls into is the one with the original lock,
    # which is the room that was called Studio 1 before the relabelling.
    assert repo.get("studios", access.default_studio(repo))["name"] == "Studio 2"


def test_a_serial_added_to_env_later_reaches_a_room_that_already_exists(repo, monkeypatch):
    """
    **The case this runs on every start for.** The academy starts the new
    version, gets two rooms with the second one blank, and only then puts
    the new lock in `.env`. Wiring at creation only would never reach it,
    and the screen would be the sole way in -- which is not what "add it to
    .env" means to anyone doing it.

    The blank one is the room named Studio 1, because `EZVIZ_LOCK_SERIAL_2`
    seeds the *second* room in DEFAULT_STUDIOS and the academy relabelled
    its rooms -- see that tuple.
    """
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL", "BK5433560")
    monkeypatch.delenv("EZVIZ_LOCK_SERIAL_2", raising=False)
    repo.delete_where("studios", {})
    access.ensure_studios(repo)
    assert repo.find_one("studios", {"name": "Studio 1"})["lock_serial"] is None

    # ... the serial is added to .env and the app restarted.
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL_2", "BK5433491")
    out = access.ensure_studios(repo)

    assert out["created"] == 0 and out["wired"] == 1
    assert repo.find_one("studios", {"name": "Studio 1"})["lock_serial"] == "BK5433491"


def test_env_never_overwrites_a_lock_set_on_the_screen(repo, monkeypatch):
    """
    The room's row is the truth. A key that kept reasserting itself would
    silently undo a correction made on the Studios screen, which is the
    two-switches-for-one-fact problem the door section warns about.
    """
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL", "BK5433560")
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL_2", "BK5433491")
    repo.delete_where("studios", {})
    access.ensure_studios(repo)

    # Reception corrects Studio 2 on the screen, .env still says otherwise.
    two = repo.find_one("studios", {"name": "Studio 2"})
    repo.update("studios", two["id"], {"lock_serial": "BK-CORRECTED"})
    out = access.ensure_studios(repo)

    assert out["wired"] == 0
    assert repo.find_one("studios", {"name": "Studio 2"})["lock_serial"] == "BK-CORRECTED"


def test_a_renamed_room_opts_out_of_the_env_seed(repo, monkeypatch):
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL_2", "BK5433491")
    monkeypatch.delenv("EZVIZ_LOCK_SERIAL", raising=False)
    repo.delete_where("studios", {})
    access.ensure_studios(repo)
    two = repo.find_one("studios", {"name": "Studio 2"})
    repo.update("studios", two["id"], {"name": "The big room", "lock_serial": None})

    assert access.ensure_studios(repo)["wired"] == 0
    assert repo.get("studios", two["id"])["lock_serial"] is None


def test_the_first_room_is_given_the_lock_env_already_names(repo, monkeypatch):
    """
    The first room created is the one the academy's existing door is on --
    named Studio 2 since the relabelling, see DEFAULT_STUDIOS -- so it gets
    that serial outright rather than reaching the same lock through the
    `.env` fallback. The other is left empty: two rooms both falling back
    would put one room's button on the other room's door.
    """
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL", "BK5433560")
    monkeypatch.delenv("EZVIZ_LOCK_SERIAL_2", raising=False)
    repo.delete_where("studios", {})

    access.ensure_studios(repo)

    first, second = repo.find("studios", sort=[("id", 1)])
    assert first["name"] == "Studio 2" and first["lock_serial"] == "BK5433560"
    assert second["name"] == "Studio 1" and second["lock_serial"] is None
    # And because the first now holds one, the other's blank is "no lock"
    # rather than the .env fallback -- it must not open the first's door.
    any_own = access.any_room_has_a_lock(repo)
    assert access.door_source(first["lock_serial"], any_own) == "studio"
    assert access.door_source(second["lock_serial"], any_own) == "none"


def test_with_no_lock_configured_at_all_neither_room_gets_one(repo, monkeypatch):
    monkeypatch.delenv("EZVIZ_LOCK_SERIAL_2", raising=False)
    monkeypatch.delenv("EZVIZ_LOCK_SERIAL", raising=False)
    repo.delete_where("studios", {})

    access.ensure_studios(repo)

    assert all(r["lock_serial"] is None for r in repo.find("studios"))
    assert access.door_rooms(repo) == [
        {"id": r["id"], "name": r["name"], "source": "none", "door": False}
        for r in repo.find("studios", sort=[("name", 1), ("id", 1)])]


# --------------------------------------------- a serial is one word, and
#                                                a comment is not part of it
#
# The academy's own `.env` was written with the serial and an explanatory
# comment on one line. config.load_env() keeps an inline `# comment` as part
# of the value deliberately (a password may contain a `#`), so the serial
# reaching the cloud was "BK5433491   # STUDIO 2 -- ..." -- in a URL, where
# `#` starts a fragment. It came back as the catch-all "Could not reach
# EZVIZ", naming the internet for a typo in a comment.

def test_a_trailing_comment_is_not_part_of_the_serial(monkeypatch):
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL", "BK5433560  # Studio 1 -- old door")
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL_2", "BK5433491\t# Studio 2 -- new lock")

    assert config.ezviz_serials() == ["BK5433560", "BK5433491"]
    assert config.ezviz_serial() == "BK5433560"


def test_an_ordinary_serial_is_untouched(monkeypatch):
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL", "  bk5433560 ")
    assert config.ezviz_serial() == "BK5433560"
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL", "")
    assert config.ezviz_serial() == ""


def test_the_screen_refuses_a_serial_that_is_not_one(client):
    """
    Refused rather than cleaned, unlike the .env seed: somebody typed into
    a field, and silently keeping the first word would store a serial they
    did not choose.
    """
    a = client.academy
    r = client.put(f"/api/studios/{a.studio2}",
                   json={"name": "Studio 2",
                         "lock_serial": "BK5433491 # the new lock"})

    assert r.status_code == 400
    assert "does not look like a lock serial" in r.json()["detail"]
    # And nothing was written.
    assert a.repo.get("studios", a.studio2)["lock_serial"] != "BK5433491 # the new lock"


def test_a_good_serial_still_saves_and_is_upper_cased(client):
    a = client.academy
    r = client.put(f"/api/studios/{a.studio2}",
                   json={"name": "Studio 2", "lock_serial": " bk5433491 "})

    assert r.status_code == 200
    assert a.repo.get("studios", a.studio2)["lock_serial"] == "BK5433491"


def test_a_room_already_holding_junk_is_repaired_on_the_next_start(repo, monkeypatch):
    """
    The academy's newer lock was in this state: the bad serial was written
    into the row before the screen refused one. _wire_locks() never
    overwrites, so without this the room would point at nothing for ever.
    """
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL", "BK5433560")
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL_2", "BK5433491")
    repo.delete_where("studios", {})
    access.ensure_studios(repo)
    # The room holding the newer lock -- named Studio 1 since the
    # relabelling, and seeded from EZVIZ_LOCK_SERIAL_2.
    room = repo.find_one("studios", {"name": "Studio 1"})
    repo.update("studios", room["id"],
                {"lock_serial": "BK5433491   # THE NEW LOCK"})

    assert access.ensure_studios(repo)["wired"] == 1
    assert repo.get("studios", room["id"])["lock_serial"] == "BK5433491"


def test_the_repair_cannot_reach_a_serial_somebody_typed(repo, monkeypatch):
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL_2", "BK5433491")
    repo.delete_where("studios", {})
    access.ensure_studios(repo)
    two = repo.find_one("studios", {"name": "Studio 1"})   # EZVIZ_LOCK_SERIAL_2's room
    repo.update("studios", two["id"], {"lock_serial": "BK-CORRECTED"})

    assert access.ensure_studios(repo)["wired"] == 0
    assert repo.get("studios", two["id"])["lock_serial"] == "BK-CORRECTED"


def _refused(body='{"meta":{"code":98324,"message":"manage failed!",'
                  '"moreInfo":{"deviceMeta":{"code":"0x00018014"}}}}'):
    """
    The exception `pyezvizapi` really raises when a lock refuses.

    It is `raise HTTPError from err` -- the library's own class, **with no
    arguments, no message and no `response` attribute**. The response is on
    the `requests.HTTPError` underneath, reachable only as `__cause__`;
    pyezvizapi's own `_http_error_status()` reads it exactly that way.

    Both tests below used to hang the response on the exception itself, a
    shape the library never produces, so they passed while the kiosk went
    on blaming the internet and the console printed

        Door: Studio 2 did not open -- HTTPError:

    with nothing after the colon. Built here once so neither can drift back.
    """
    class HTTPError(Exception):
        """Bare, exactly as pyezvizapi raises its own HTTPError."""

    inner = Exception()                       # stands in for requests.HTTPError
    inner.response = type("R", (), {"status_code": 400, "text": body})()
    exc = HTTPError()
    exc.__cause__ = inner
    return exc


def test_the_kiosk_opens_both_rooms_though_they_want_different_binds(
        client, monkeypatch, tmp_path):
    """
    End to end through the route with the real `open_door()`, `_unlock()`
    and `_sent()` -- only the HTTP call itself is stood in for.

    The academy's two locks accept opposite terminals (see the table in
    CLAUDE.md), and a refusal arrives the way the real one does: **HTTP 400
    with the reason in the body**, not a tidy exception of our own. An
    earlier version of this test raised DoorTrouble directly, which is not
    what happens -- so it passed while the kiosk went on saying "could not
    reach EZVIZ" and the fallback never ran.
    """
    a = client.academy
    a.repo.update("studios", a.studio1, {"lock_serial": "BK5433560"})
    a.repo.update("studios", a.studio2, {"lock_serial": "BK5433491"})

    monkeypatch.setenv("EZVIZ_TOKEN_FILE", str(tmp_path / ".ezviz_token.json"))
    monkeypatch.delenv("EZVIZ_BIND_CODE", raising=False)
    monkeypatch.delenv("EZVIZ_TERMINAL", raising=False)

    ours, phone = "s0u0", "s1u1"
    accepts = {"BK5433560": phone, "BK5433491": ours}
    tried = {}

    class Fake:                      # newest first: ours, then the phone
        _token = {"feature_code": "s0"}
        def get_terminals(self):
            return {"terminals": [
                {"sign": "s0", "userId": "u0", "name": "Hassio",
                 "lastModifytime": "2026-12-27"},
                {"sign": "s1", "userId": "u1", "name": "SM-F971B",
                 "lastModifytime": "2026-11-24"}]}
        def _request_json(self, method, path, json_body=None):
            serial = path.split("/action/")[1].split("/")[0]
            if "QueryRemoteUnlockRandomCode" in path:
                return {"meta": {"code": 200}, "data": {"randomCode": "R1"}}
            bind = json_body["value"]["unLockInfo"]["bindCode"]
            tried.setdefault(serial, []).append(bind)
            if bind != accepts[serial]:
                raise _refused()
            return {"meta": {"code": 200}}

    monkeypatch.setattr(door, "_client", lambda: Fake())

    one = client.post("/api/access/door/open",
                      json={"studio_id": a.studio1}).json()
    two = client.post("/api/access/door/open",
                      json={"studio_id": a.studio2}).json()

    assert one["ok"] is True and one["studio"] == "Studio 1"
    assert two["ok"] is True and two["studio"] == "Studio 2"
    assert tried["BK5433560"] == [phone], "Studio 1 opens first time"
    assert tried["BK5433491"] == [phone, ours], "Studio 2 falls back once"

    # The second press of Studio 2 is warm: it remembered its own bind.
    tried.clear()
    assert client.post("/api/access/door/open",
                       json={"studio_id": a.studio2}).json()["ok"] is True
    assert tried["BK5433491"] == [ours]


def test_a_refusal_is_not_reported_as_the_internet(client, monkeypatch, tmp_path):
    """
    "Could not reach EZVIZ -- check the internet" is the catch-all, and a
    lock that answered 400 in 30ms must never land in it: it sent the
    receptionist to the router over a lock that was talking perfectly. A
    genuine network failure carries no response and still reads that way.
    """
    a = client.academy
    a.repo.update("studios", a.studio1, {"lock_serial": "BK5433560"})
    monkeypatch.setenv("EZVIZ_TOKEN_FILE", str(tmp_path / ".ezviz_token.json"))
    monkeypatch.delenv("EZVIZ_BIND_CODE", raising=False)
    monkeypatch.delenv("EZVIZ_TERMINAL", raising=False)

    class Fake:
        _token = {"feature_code": "s0"}
        def __init__(self, boom):
            self.boom = boom
        def get_terminals(self):
            return {"terminals": [{"sign": "s1", "userId": "u1",
                                   "name": "SM-F971B",
                                   "lastModifytime": "2026-11-24"}]}
        def _request_json(self, method, path, json_body=None):
            if "QueryRemoteUnlockRandomCode" in path:
                return {"meta": {"code": 200}, "data": {"randomCode": "R1"}}
            raise self.boom

    refused = _refused('{"meta":{"code":98324}}')
    monkeypatch.setattr(door, "_client", lambda: Fake(refused))
    r = client.post("/api/access/door/open", json={"studio_id": a.studio1}).json()
    assert r["ok"] is False
    assert "internet" not in r["detail"], r["detail"]
    assert "98324" in r["technical"], r["technical"]

    monkeypatch.setattr(door, "_client",
                        lambda: Fake(OSError("connection reset")))
    r = client.post("/api/access/door/open", json={"studio_id": a.studio1}).json()
    assert r["ok"] is False
    assert "internet" in r["detail"], r["detail"]


def test_the_kiosk_opens_a_lock_only_the_library_call_opens(
        client, monkeypatch, tmp_path):
    """
    `BK5433491` through the real route: both of our own binds refused with the
    academy's own 98324 body, and the library's own `remote_unlock()` -- the
    one call that was run against that lock and accepted -- opens it.
    """
    a = client.academy
    a.repo.update("studios", a.studio2, {"lock_serial": "BK5433491"})
    monkeypatch.setenv("EZVIZ_TOKEN_FILE", str(tmp_path / ".ezviz_token.json"))
    monkeypatch.delenv("EZVIZ_BIND_CODE", raising=False)
    monkeypatch.delenv("EZVIZ_TERMINAL", raising=False)

    opened = []

    class Fake:
        _token = {"feature_code": "s0"}

        def get_terminals(self):
            return {"terminals": [
                {"sign": "s0", "userId": "u0", "name": "Hassio",
                 "lastModifytime": "2026-12-28"},
                {"sign": "s1", "userId": "u1", "name": "SM-F971B",
                 "lastModifytime": "2026-11-24"}]}

        def _request_json(self, method, path, json_body=None):
            if "QueryRemoteUnlockRandomCode" in path:
                return {"meta": {"code": 200}, "data": {"randomCode": "R1"}}
            raise _refused()

        def remote_unlock(self, serial, user_id, lock_no, **kw):
            opened.append(serial)
            return True

    monkeypatch.setattr(door, "_client", lambda: Fake())

    r = client.post("/api/access/door/open",
                    json={"studio_id": a.studio2}).json()
    assert r["ok"] is True, r
    assert r["studio"] == "Studio 2"
    assert opened == ["BK5433491"]


def test_the_console_names_the_lock_and_the_rung_on_a_success(
        client, monkeypatch, capsys):
    """
    **A success printing nothing is how a door that never opened went on
    reporting that it had.** The academy's second lock answered OPENED on
    every press for weeks while the bolt stayed shut, and the log said
    nothing at all, because only failures were printed -- and as far as
    anything here could tell, this was not a failure. The serial says which
    lock was addressed and the rung says how; between them they are the
    whole diagnosis, and we read both out of a cache file instead. Twice.
    """
    a = client.academy
    a.repo.update("studios", a.studio1, {"lock_serial": "BK-ONE"})
    monkeypatch.setattr(door, "open_door",
                        lambda serial=None, where=None: {
                            "ok": True, "detail": f"{where} opened",
                            "via": "the library's own unlock", "ms": 42})

    client.post("/api/access/door/open", json={"studio_id": a.studio1})

    out = capsys.readouterr().out
    assert "Studio 1 opened" in out
    assert "BK-ONE" in out, out
    assert "via the library's own unlock" in out, out


def test_a_success_from_an_older_unlock_still_prints(client, monkeypatch):
    """
    `via` is read with .get on purpose: this is the one line that must not
    be the thing that raises, and open_door() is also called from the kiosk
    straight after a check-in that is already recorded.
    """
    a = client.academy
    a.repo.update("studios", a.studio1, {"lock_serial": "BK-ONE"})
    monkeypatch.setattr(door, "open_door",
                        lambda serial=None, where=None: {
                            "ok": True, "detail": "ok"})
    r = client.post("/api/access/door/open", json={"studio_id": a.studio1})
    assert r.status_code == 200
