"""
One session at a time per room — and the event that settles the past.

These pin `slot_conflict()` and the end-of-session event before their
`starts_at + duration_hours*3600` predicate is replaced by a stored
`ends_at` column. Both are boundary logic, so the cases that matter are the
exact ones: back-to-back, one second of overlap, a cancelled session, and a
session whose end has just passed.
"""

from datetime import date, datetime, time, timedelta

import pytest

import access
import db
from fixtures import _ins, add_session


@pytest.fixture
def empty(repo):
    """Two classes, an instructor, two rooms, and no sessions at all."""
    ins = _ins(repo, "instructors", name="Ana", hourly_rate=100.0, active=1)
    s1 = _ins(repo, "studios", name="Studio 1", active=1)
    s2 = _ins(repo, "studios", name="Studio 2", active=1)
    a = _ins(repo, "classes", name="Ballet", colour="#87438E",
             duration_hours=1.5, instructor_id=ins, studio_id=s1, active=1)
    b = _ins(repo, "classes", name="Flex", colour="#EAAECA",
             duration_hours=1.0, instructor_id=ins, studio_id=s2, active=1)
    return type("E", (), {"repo": repo, "ins": ins, "ballet": a, "flex": b,
                          "s1": s1, "s2": s2})


def at(day_offset: int, hour: int, minute: int = 0) -> int:
    d = date.today() + timedelta(days=day_offset)
    return int(datetime.combine(d, time(hour, minute)).timestamp())


# "not given", so a test can still say `studio=None` and mean the unplaced
# room -- which is a case worth being able to write.
_DEFAULT = object()


def add(e, class_id, starts_at, hours=1.0, status="scheduled", studio=_DEFAULT):
    """A session, in Studio 1 unless the test says otherwise."""
    return add_session(e.repo, class_id, e.ins, starts_at, hours, status=status,
                       studio_id=e.s1 if studio is _DEFAULT else studio)


def clash_in(e, starts_at, hours, studio=_DEFAULT, exclude_id=None):
    """slot_conflict() against Studio 1 unless the test says otherwise."""
    return access.slot_conflict(e.repo, starts_at, hours,
                                e.s1 if studio is _DEFAULT else studio,
                                exclude_id=exclude_id)


# ---------------------------------------------------------------- slot_conflict

def test_an_empty_timetable_has_no_conflict(empty):
    assert clash_in(empty, at(1, 18), 1.5) is None


def test_an_exact_overlap_is_refused(empty):
    add(empty, empty.ballet, at(1, 18), 1.5)
    clash = clash_in(empty, at(1, 18), 1.5)
    assert clash is not None
    assert clash["class_name"] == "Ballet"
    assert clash["studio_name"] == "Studio 1", "the refusal names the room"


def test_back_to_back_is_allowed(empty):
    """A session ending at 19:30 and one starting at 19:30 do not clash."""
    add(empty, empty.ballet, at(1, 18), 1.5)          # 18:00-19:30
    assert clash_in(empty, at(1, 19, 30), 1.0) is None


def test_the_slot_immediately_before_is_allowed(empty):
    add(empty, empty.ballet, at(1, 18), 1.5)          # 18:00-19:30
    assert clash_in(empty, at(1, 17), 1.0) is None    # 17:00-18:00


def test_one_minute_of_overlap_is_refused(empty):
    add(empty, empty.ballet, at(1, 18), 1.5)          # 18:00-19:30
    assert clash_in(empty, at(1, 19, 29), 1.0) is not None


def test_a_new_session_wholly_inside_an_existing_one_is_refused(empty):
    add(empty, empty.ballet, at(1, 18), 3.0)          # 18:00-21:00
    assert clash_in(empty, at(1, 19), 0.5) is not None


def test_a_new_session_wholly_containing_an_existing_one_is_refused(empty):
    add(empty, empty.ballet, at(1, 19), 0.5)          # 19:00-19:30
    assert clash_in(empty, at(1, 18), 3.0) is not None


def test_the_rule_is_per_room_not_per_class(empty):
    """Within one room, whatever is running, nothing else runs beside it."""
    add(empty, empty.ballet, at(1, 18), 1.5)
    assert clash_in(empty, at(1, 18), 1.0) is not None, \
        "a different class in the same room must still clash"


def test_the_other_room_is_free_at_the_same_hour(empty):
    """
    The whole reason the second room exists, and the one thing the old
    academy-wide rule got wrong the moment it was bought: two classes at
    once is not a double booking when they are in different rooms.
    """
    add(empty, empty.ballet, at(1, 18), 1.5, studio=empty.s1)
    assert clash_in(empty, at(1, 18), 1.5, studio=empty.s2) is None
    # And the room it *is* in is still taken.
    assert clash_in(empty, at(1, 18), 1.5, studio=empty.s1) is not None


def test_the_same_room_is_taken_whichever_class_wants_it(empty):
    """Flex asking for Studio 1 while Ballet has it is still refused."""
    add(empty, empty.ballet, at(1, 18), 1.5, studio=empty.s1)
    clash = clash_in(empty, at(1, 18), 1.0, studio=empty.s1)
    assert clash is not None and clash["class_name"] == "Ballet"


def test_an_unplaced_session_is_its_own_room(empty):
    """
    A session with no studio clashes with other unplaced sessions and with
    neither real room. The state should not arise -- ensure_studios() places
    everything at startup -- but what it does when it does is worth pinning,
    because the alternative reading (null means every room) would refuse
    every slot in the academy off one stray row.
    """
    add(empty, empty.ballet, at(1, 18), 1.5, studio=None)
    assert clash_in(empty, at(1, 18), 1.5, studio=empty.s1) is None
    assert clash_in(empty, at(1, 18), 1.5, studio=empty.s2) is None
    assert clash_in(empty, at(1, 18), 1.5, studio=None) is not None


def test_a_cancelled_session_occupies_nothing(empty):
    """Cancelling is how reception frees a slot up."""
    add(empty, empty.ballet, at(1, 18), 1.5, status="cancelled")
    assert clash_in(empty, at(1, 18), 1.5) is None


def test_a_session_does_not_clash_with_itself_when_excluded(empty):
    sid = add(empty, empty.ballet, at(1, 18), 1.5)
    assert clash_in(empty, at(1, 18), 1.5) is not None
    assert clash_in(empty, at(1, 18), 1.5, exclude_id=sid) is None


def test_the_rule_applies_to_the_past_too(empty):
    """A slot that has been and gone is still a slot."""
    add(empty, empty.ballet, at(-7, 18), 1.5, status="completed")
    assert clash_in(empty, at(-7, 18), 1.5) is not None


def test_the_earliest_clashing_session_is_the_one_reported(empty):
    add(empty, empty.flex, at(1, 19), 1.0)
    add(empty, empty.ballet, at(1, 18), 3.0)
    clash = clash_in(empty, at(1, 18), 3.0)
    assert clash["class_name"] == "Ballet", "ORDER BY starts_at picks the earlier"


def test_a_fractional_duration_is_respected(empty):
    """1.5 hours is 90 minutes, not 1 or 2."""
    add(empty, empty.ballet, at(1, 18), 1.5)          # 18:00-19:30
    assert clash_in(empty, at(1, 19, 0), 0.5) is not None
    assert clash_in(empty, at(1, 19, 30), 0.5) is None


# ------------------------------------------- the end-of-session event
#
# `settle_due_sessions()` fires the event for every end that has already
# arrived, which is what startup and each wake of the watcher run. A session
# length of 1.5 with a start four hours ago is an end that has passed by any
# reading of the clock, at any hour of the day.

def test_a_session_that_has_ended_becomes_completed(empty):
    sid = add(empty, empty.ballet, db.now() - 4 * 3600, 1.5)
    access.settle_due_sessions(empty.repo)
    assert empty.repo.get("sessions", sid)["status"] == "completed"


def test_a_session_still_running_is_left_alone(empty):
    """
    Its start has passed and its own end has not -- which is the whole of the
    test, and the reason a length is never read off the class: a 1.5-hour
    session is not over at one hour, whatever anything else says it usually
    runs for.
    """
    sid = add(empty, empty.ballet, db.now() - 600, 1.5)
    access.settle_due_sessions(empty.repo)
    assert empty.repo.get("sessions", sid)["status"] == "scheduled"


def test_a_long_session_is_not_over_after_an_hour(empty):
    """
    An hour and ten minutes into a two-hour class, with somebody booked in
    who has not arrived yet. Both the status and the slot have to survive it;
    this is the report that was made three times.
    """
    repo = empty.repo
    sid = add(empty, empty.ballet, db.now() - 70 * 60, 2.0)
    cid = _ins(repo, "clients", name_en="Late", created_at=db.now(), active=1)
    _ins(repo, "bookings", client_id=cid, session_id=sid,
         status="booked", created_at=db.now())

    assert access.settle_due_sessions(repo) == 0

    assert repo.get("sessions", sid)["status"] == "scheduled"
    b = repo.find_one("bookings", {"session_id": sid})
    assert b["status"] == "booked"
    assert b["settled_at"] is None


def test_a_future_session_is_left_alone(empty):
    sid = add(empty, empty.ballet, at(2, 18), 1.5)
    access.settle_due_sessions(empty.repo)
    assert empty.repo.get("sessions", sid)["status"] == "scheduled"


def test_a_cancelled_session_never_ends(empty):
    """It occupies nothing and finishes nothing -- there is no event for it."""
    sid = add(empty, empty.ballet, db.now() - 4 * 3600, 1.5, status="cancelled")
    access.settle_due_sessions(empty.repo)
    assert empty.repo.get("sessions", sid)["status"] == "cancelled"


def test_a_booking_on_a_cancelled_session_is_not_settled(empty):
    repo = empty.repo
    sid = add(empty, empty.ballet, db.now() - 4 * 3600, 1.5, status="cancelled")
    cid = _ins(repo, "clients", name_en="X", created_at=db.now(), active=1)
    _ins(repo, "bookings", client_id=cid, session_id=sid,
         status="booked", created_at=db.now())
    access.settle_due_sessions(repo)
    assert repo.find_one("bookings", {"session_id": sid})["status"] == "booked"


def test_the_backlog_returns_how_many_bookings_it_settled(empty):
    repo = empty.repo
    cid = _ins(repo, "clients", name_en="X", created_at=db.now(), active=1)
    for offset in (4, 8):
        sid = add(empty, empty.ballet, db.now() - offset * 3600, 1.0)
        _ins(repo, "bookings", client_id=cid, session_id=sid,
             status="booked", created_at=db.now())
    assert access.settle_due_sessions(repo) == 2


def test_the_backlog_is_idempotent(empty):
    """
    The second pass finds no session still `scheduled` with its end behind
    it, so there is nothing to fire for. Running it twice is what startup
    plus the watcher's first wake actually does.
    """
    repo = empty.repo
    cid = _ins(repo, "clients", name_en="X", created_at=db.now(), active=1)
    sid = add(empty, empty.ballet, db.now() - 4 * 3600, 1.0)
    _ins(repo, "bookings", client_id=cid, session_id=sid,
         status="booked", created_at=db.now())
    assert access.settle_due_sessions(repo) == 1
    assert access.settle_due_sessions(repo) == 0


def test_the_event_names_the_session_rather_than_working_it_out(empty):
    """
    `session_ended()` settles the session it is given and no other. That is
    the shape of the whole mechanism: being called is the statement that the
    class has finished, so a session still running is not protected by a
    comparison here -- it is simply not the one the event fired for.
    """
    repo = empty.repo
    cid = _ins(repo, "clients", name_en="X", created_at=db.now(), active=1)
    ended = add(empty, empty.ballet, db.now() - 4 * 3600, 1.0)
    other = add(empty, empty.ballet, db.now() - 2 * 3600, 1.0)
    for sid in (ended, other):
        _ins(repo, "bookings", client_id=cid, session_id=sid,
             status="booked", created_at=db.now())

    assert access.session_ended(repo, ended) == 1

    assert repo.find_one("bookings", {"session_id": ended})["status"] == "absent"
    assert repo.find_one("bookings", {"session_id": other})["status"] == "booked"
    assert repo.get("sessions", other)["status"] == "scheduled"


# ------------------------------------------------------------------- ends_at

def test_no_session_ever_disagrees_with_its_stored_end(academy):
    """
    ends_at is stored, not derived, so it can fall out of step with the two
    columns it comes from. A row that does is invisible to slot_conflict()
    and to the absent sweep — a wrong answer with nothing on screen to
    suggest it. Every path that writes starts_at or duration_hours must
    write this too.
    """
    wrong = [s for s in academy.repo.find("sessions")
             if s["ends_at"] != access.ends_at_of(s["starts_at"], s["duration_hours"])]
    assert wrong == []


@pytest.mark.sqlite_only
def test_migrate_repairs_a_session_whose_end_is_missing(empty):
    """
    The backfill is targeted at NULL rows rather than run once behind a
    marker, so it also repairs anything a future write path forgets.

    SQLite-only: db.migrate() is the ALTER TABLE path. MongoDB's equivalent
    is the read-time normalisation in repo/mongo/schema.py, which cannot
    leave a field missing in the first place.
    """
    repo = empty.repo
    sid = add(empty, empty.ballet, at(1, 18), 1.5)
    repo.update("sessions", sid, {"ends_at": None})
    assert clash_in(empty, at(1, 18), 1.5) is None, "precondition: invisible"

    db.migrate(repo.conn)

    assert clash_in(empty, at(1, 18), 1.5) is not None
    assert repo.get("sessions", sid)["ends_at"] == at(1, 19, 30)


# ------------------------------------------------------ the range boundary

def test_a_session_at_the_exact_end_of_a_range_is_not_in_it(empty):
    """
    sessions_in_range is half-open: [start, end).

    The queries it replaced used `starts_at BETWEEN ? AND ?`, which is
    inclusive at both ends. day_bounds() returns (midnight, midnight+86400),
    so a session at exactly midnight tomorrow counted as one of *today's* —
    it appeared on the dashboard under today and again tomorrow. Half-open
    is both the fix and the convention day_bounds() already assumed.
    """
    repo = empty.repo
    start = at(1, 0)
    end = start + 86400
    add(empty, empty.ballet, start, 1.0)          # first instant of the range
    add(empty, empty.flex, end, 1.0)              # first instant of the next

    got = repo.sessions_in_range(start, end)

    assert [s["starts_at"] for s in got] == [start]


def test_a_session_at_the_start_of_a_range_is_in_it(empty):
    start = at(2, 0)
    add(empty, empty.ballet, start, 1.0)
    assert len(empty.repo.sessions_in_range(start, start + 86400)) == 1


def test_sessions_in_range_can_be_filtered_to_one_class(empty):
    start = at(3, 9)
    add(empty, empty.ballet, start, 1.0)
    add(empty, empty.flex, start + 7200, 1.0)
    got = empty.repo.sessions_in_range(start, start + 86400, class_id=empty.ballet)
    assert [s["class_name"] for s in got] == ["Ballet"]


def test_sessions_in_range_carries_the_booked_and_attended_counts(empty):
    """The pair that used to be copied into five separate queries."""
    repo = empty.repo
    start = at(4, 9)
    sid = add(empty, empty.ballet, start, 1.0)
    cid = _ins(repo, "clients", name_en="X", created_at=db.now(), active=1)
    other = _ins(repo, "clients", name_en="Y", created_at=db.now(), active=1)
    _ins(repo, "bookings", client_id=cid, session_id=sid,
         status="present", created_at=db.now())
    _ins(repo, "bookings", client_id=other, session_id=sid,
         status="booked", created_at=db.now())

    got = repo.sessions_in_range(start, start + 86400)[0]

    assert got["booked"] == 2, "every slot, whatever its status"
    assert got["attended"] == 1


def test_sessions_in_range_can_exclude_what_a_client_already_holds(empty):
    """The "somewhere to go" half of a kiosk swap."""
    repo = empty.repo
    start = at(5, 9)
    mine = add(empty, empty.ballet, start, 1.0)
    free = add(empty, empty.flex, start + 7200, 1.0)
    cid = _ins(repo, "clients", name_en="X", created_at=db.now(), active=1)
    _ins(repo, "bookings", client_id=cid, session_id=mine,
         status="booked", created_at=db.now())

    got = repo.sessions_in_range(start, start + 86400, not_booked_by=cid)

    assert [s["id"] for s in got] == [free]


# -------------------------------------------------- repeat_sessions (batched)
#
# access.repeat_sessions() checks a whole term in three round trips instead of
# three per date. These pin the three things the per-date loop used to get for
# free -- see that function's docstring.

def test_a_repeat_creates_every_free_date(empty):
    cands = [at(d, 18) for d in (1, 8, 15, 22)]
    r = access.repeat_sessions(empty.repo, empty.ballet, empty.ins, cands, 1.5, empty.s1)
    assert r["created"] == 4
    assert r["skipped"] == []
    assert empty.repo.count("sessions") == 4


def test_a_repeat_sets_ends_at_on_every_session(empty):
    cands = [at(d, 18) for d in (1, 8)]
    access.repeat_sessions(empty.repo, empty.ballet, empty.ins, cands, 1.5, empty.s1)
    for s in empty.repo.find("sessions"):
        assert s["ends_at"] == access.ends_at_of(s["starts_at"], 1.5)


def test_one_taken_evening_does_not_cost_the_rest_of_the_term(empty):
    """A clash skips its own date and names it, never the batch."""
    add(empty, empty.flex, at(8, 18), 1.0)
    cands = [at(d, 18) for d in (1, 8, 15, 22)]
    r = access.repeat_sessions(empty.repo, empty.ballet, empty.ins, cands, 1.5, empty.s1)
    assert r["created"] == 3
    assert len(r["skipped"]) == 1
    assert "Flex" in r["skipped"][0], r["skipped"]


def test_a_date_already_holding_this_class_is_skipped_without_a_message(empty):
    """A duplicate is not a clash: it is silently already there."""
    add(empty, empty.ballet, at(8, 18), 1.5)
    cands = [at(d, 18) for d in (1, 8)]
    r = access.repeat_sessions(empty.repo, empty.ballet, empty.ins, cands, 1.5, empty.s1)
    assert r["created"] == 1
    assert r["skipped"] == []


def test_a_cancelled_session_of_this_class_still_counts_as_already_entered(empty):
    """
    The duplicate check carries no status filter, unlike the overlap check.
    A cancelled session frees the *slot* but the date is still entered.
    """
    add(empty, empty.ballet, at(8, 18), 1.5, status="cancelled")
    r = access.repeat_sessions(empty.repo, empty.ballet, empty.ins,
                               [at(8, 18)], 1.5, empty.s1)
    assert r["created"] == 0
    assert r["skipped"] == []


def test_a_cancelled_session_of_another_class_does_not_block(empty):
    add(empty, empty.flex, at(8, 18), 1.0, status="cancelled")
    r = access.repeat_sessions(empty.repo, empty.ballet, empty.ins,
                               [at(8, 18)], 1.5, empty.s1)
    assert r["created"] == 1


def test_back_to_back_dates_in_one_batch_are_both_created(empty):
    """Half-open intervals: 18:00-19:30 and 19:30-20:30 do not overlap."""
    r = access.repeat_sessions(empty.repo, empty.ballet, empty.ins,
                               [at(1, 18), at(1, 19, 30)], 1.5, empty.s1)
    assert r["created"] == 2, r["skipped"]


def test_sessions_created_in_one_batch_conflict_with_each_other(empty):
    """
    The one the loop got for free. Each insert used to be visible to the next
    slot_conflict(); batched, nothing is written until the end, so an
    overlapping pair inside a single term would both be accepted unless the
    accepted slots are accumulated as it goes.
    """
    r = access.repeat_sessions(empty.repo, empty.ballet, empty.ins,
                               [at(1, 18), at(1, 19)], 1.5, empty.s1)  # 18:00-19:30 vs 19:00
    assert r["created"] == 1, "the second overlaps the first by 30 minutes"
    assert len(r["skipped"]) == 1
    assert "Ballet" in r["skipped"][0], r["skipped"]
    assert empty.repo.count("sessions") == 1


def test_a_term_in_the_other_room_is_not_blocked(empty):
    """
    Repeating a term is scoped to the room it is written into, the same way
    slot_conflict() is -- otherwise the second studio could never be given
    a timetable of its own alongside the first.
    """
    add(empty, empty.ballet, at(1, 18), 1.5, studio=empty.s1)
    r = access.repeat_sessions(empty.repo, empty.flex, empty.ins,
                               [at(1, 18)], 1.5, empty.s2)
    assert r["created"] == 1, r["skipped"]
    assert empty.repo.find_one("sessions", {"class_id": empty.flex})["studio_id"] \
        == empty.s2, "and it lands in the room it was asked for"


def test_a_term_is_still_blocked_inside_its_own_room(empty):
    add(empty, empty.ballet, at(1, 18), 1.5, studio=empty.s2)
    r = access.repeat_sessions(empty.repo, empty.flex, empty.ins,
                               [at(1, 18)], 1.5, empty.s2)
    assert r["created"] == 0
    assert "Studio 2" in r["skipped"][0], r["skipped"]


def test_an_empty_candidate_list_is_not_an_error(empty):
    assert access.repeat_sessions(empty.repo, empty.ballet, empty.ins, [], 1.5,
                                  empty.s1) \
        == {"created": 0, "skipped": []}
