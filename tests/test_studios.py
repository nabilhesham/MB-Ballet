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


def test_the_kiosk_is_told_which_lock_each_room_uses(client, monkeypatch):
    """
    `source` is what stops the .env fallback being invisible: the Studios
    screen prints it per row, so a room quietly opening another room's door
    is a fact on screen rather than a discovery at a door.
    """
    a = client.academy
    monkeypatch.setenv("EZVIZ_LOCK_SERIAL", "BK-FROM-ENV")
    a.repo.update("studios", a.studio1, {"lock_serial": None})
    a.repo.update("studios", a.studio2, {"lock_serial": "BK-TWO"})

    rooms = {r["name"]: r for r in client.get("/api/access/door").json()["studios"]}

    assert rooms["Studio 1"]["source"] == "env"
    assert rooms["Studio 2"]["source"] == "studio"
    assert all(r["door"] for r in rooms.values())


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
