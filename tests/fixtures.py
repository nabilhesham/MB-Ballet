"""
A deterministic academy, built from nothing.

The three scripts this replaces looked their subjects up in the live
`academy.db` — "a client holding two cards", "a plan of 12+ sessions not
already frozen". That made them unrunnable without the academy's own
workbooks, and it meant a test could pass or fail depending on which term had
last been seeded.

`build_academy()` constructs the same shapes on purpose instead: someone
holding one card per class, a freezable plan and an unfreezable one, sessions
on both sides of now, an instructor with completed sessions and a rate.

It writes with plain SQL rather than through `access.py`. The fixture must
hold still while the code under test moves — a fixture built out of the
functions being tested cannot fail independently of them.
"""

from datetime import date, datetime, time, timedelta
from types import SimpleNamespace

import access
import db
import tokens

# Enough room that a plan can be filled from the past and still have future
# dates left over, which is what the three-weeks-back rule needs to be
# testable at all.
#
# The offsets are chosen so neither series ever lands on today: 22 is not a
# multiple of 3 and 15 is not a multiple of 7. An earlier version started the
# ballet series 21 days back, which put a session on today at 18:00 — so a
# scan matched whichever of the two was nearer to the clock, and the test
# passed or failed depending on the time of day it ran. Today's session is
# created once, deliberately, below.
BALLET_START_DAYS_AGO = 22   # every 3 days, 18:00
BALLET_SESSIONS = 20
FLEX_START_DAYS_AGO = 15     # weekly, 17:00
FLEX_SESSIONS = 12


def _ts(d: date, hour: int, minute: int = 0) -> int:
    """Local epoch seconds. Local, not UTC — the app has no timezone concept."""
    return int(datetime.combine(d, time(hour, minute)).timestamp())


def _ins(repo, table: str, **cols) -> int:
    """
    Insert through the repository, not through SQL.

    The fixture has to build the same academy on whichever backend is under
    test, so it may not know what SQL is. Keyword arguments only for
    readability at the call sites.
    """
    return repo.insert(table, cols)


def later_today(hours: float = 2) -> int:
    """
    A moment `hours` from now, but never past the end of today.

    Every test that needs "a session running later today" must go through
    this. `db.now() + 2*3600` looks equivalent and is not: run the suite at
    22:05 and it lands tomorrow, the session falls outside day_bounds(), and
    a scan that should match finds nothing. That is a test failing by the
    hour of day, which is the worst kind to debug.
    """
    end_of_day = _ts(date.today(), 23, 50)
    return min(db.now() + int(hours * 3600), end_of_day)


def session_doc(class_id, instructor_id, starts_at, hours=1.5, status=None,
                studio_id=None):
    """The document for one session, with its `ends_at` set."""
    ends = access.ends_at_of(starts_at, hours)
    return {"class_id": class_id, "instructor_id": instructor_id,
            "starts_at": starts_at, "duration_hours": hours, "ends_at": ends,
            "studio_id": studio_id,
            "status": status or ("completed" if ends < db.now() else "scheduled")}


def add_sessions(repo, specs) -> list:
    """
    Create many sessions in one write.

    One insert per session is ~100ms against a networked backend, and this
    fixture makes thirty-odd of them — which is most of a minute per test
    before a single assertion runs. The production code batches for the same
    reason (see Repo.insert_many); the fixture had no business not doing so.
    """
    return repo.insert_many("sessions", [session_doc(*spec) for spec in specs])


def add_session(repo, class_id, instructor_id, starts_at, hours=1.5, status=None,
                studio_id=None):
    """
    Create a session with its `ends_at` set.

    The one way tests make a session. `ends_at` is stored rather than derived
    (see db.py), and a row missing it is invisible to slot_conflict() and to
    the absent sweep — a silent wrong answer. Going through here means a test
    cannot create one by hand and get that wrong.
    """
    return repo.insert("sessions",
                       session_doc(class_id, instructor_id, starts_at, hours,
                                   status, studio_id))


def _card(repo, client_id: int, class_id: int) -> str:
    token = tokens.issue(client_id)
    _ins(repo, "credentials", client_id=client_id, class_id=class_id,
         token=token, kind="card", issued_at=db.now())
    return token


def _plan(repo, client_id, class_id, name, total, *, price=None,
          starts_on=None, paid_on=None) -> int:
    today = date.today()
    return _ins(repo, "subscriptions",
                client_id=client_id, class_id=class_id, plan=name,
                sessions_total=total, price=price,
                paid_on=paid_on,
                starts_on=(starts_on or today).isoformat(),
                # Rewritten to the real last session by _fill() below; a
                # placeholder here only so the NOT NULL column is satisfied.
                expires_on=(today + timedelta(days=90)).isoformat(),
                active=1, created_at=db.now())


def _fill(repo, client_id, sub_id, session_ids):
    """
    Book a plan's slots and set its end date to the last one, the way
    access.refresh_expiry() would.

    Past sessions are booked straight to a settled status so the fixture does
    not leave stray 'booked' rows behind now — anything that calls
    the end-of-session event would settle them, and a test watching it
    needs to own the only row it can touch.
    """
    now = db.now()
    ids = list(session_ids)
    if not ids:
        return
    # One read and one write for the whole plan, not two per slot.
    sessions = {x["id"]: x for x in repo.find("sessions", {"id": {"in": ids}})}
    docs, last = [], None
    for i, sid in enumerate(ids):
        s = sessions[sid]
        ended = s["ends_at"] < now
        # Alternate present/absent so counts of each are non-trivial.
        status = ("present" if i % 3 else "absent") if ended else "booked"
        docs.append({"client_id": client_id, "session_id": sid,
                     "subscription_id": sub_id, "status": status,
                     "checked_in_at": (s["starts_at"] if status == "present"
                                       else None),
                     "created_at": now})
        last = max(last or s["starts_at"], s["starts_at"])
    repo.insert_many("bookings", docs)
    if last is not None:
        repo.update("subscriptions", sub_id,
                    {"expires_on": date.fromtimestamp(last).isoformat()})


def build_academy(repo) -> SimpleNamespace:
    """
    Populate an initialised, empty database. Returns the ids by name so a
    test can say `a.dual` rather than re-querying for the subject it wants.
    """
    with repo.begin():
        today = date.today()
        # `conn` is the raw sqlite3 connection, and only the SQLite backend
        # has one. Present for the tests that are explicitly about SQLite;
        # None everywhere else.
        a = SimpleNamespace(repo=repo, conn=getattr(repo, "conn", None))

        # -------------------------------------------------- instructors
        # Both carry a rate: pay is hours x rate at read time, so a zero rate
        # makes the payroll assertions vacuous.
        a.ana, a.bea = repo.insert_many("instructors", [
            {"name": "Ana Ferrer", "phone": "01000000001",
             "specialty": "Ballet", "hourly_rate": 120.0, "active": 1},
            {"name": "Bea Nasr", "phone": "01000000002",
             "specialty": "Flexibility", "hourly_rate": 100.0, "active": 1}])

        # -------------------------------------------------- studios
        # Two rooms, because one is the case that hides every per-room bug:
        # with a single studio, a conflict check that forgot the room would
        # pass every test in the suite.
        #
        # Created in the order access.DEFAULT_STUDIOS uses, which is Studio
        # 2 first -- the academy relabelled its rooms without moving either
        # lock, so the lower id carries the higher number. The fixture
        # mirrors that rather than reading the tuple, keeping it buildable
        # with plain SQL; a room is still reached here by what it is called.
        two, one = repo.insert_many("studios", [
            {"name": "Studio 2", "active": 1},
            {"name": "Studio 1", "active": 1}])
        a.studio1, a.studio2 = one, two

        # -------------------------------------------------- classes
        # The two classes live in different rooms, which is what lets the
        # fixture's two session series overlap in time without clashing.
        a.ballet, a.flex = repo.insert_many("classes", [
            {"name": "Ballet Level 8", "description": "Graded ballet",
             "colour": "#87438E", "duration_hours": 1.5, "level": "level 8",
             "instructor_id": a.ana, "studio_id": a.studio1, "active": 1},
            {"name": "Evening Flexibility", "description": "Conditioning",
             "colour": "#EAAECA", "duration_hours": 1.0, "level": "primary",
             "instructor_id": a.bea, "studio_id": a.studio2, "active": 1}])

        # -------------------------------------------------- sessions
        a.ballet_sessions = add_sessions(repo, [
            (a.ballet, a.ana,
             _ts(today - timedelta(days=BALLET_START_DAYS_AGO)
                 + timedelta(days=3 * i), 18), 1.5, None, a.studio1)
            for i in range(BALLET_SESSIONS)])

        a.flex_sessions = add_sessions(repo, [
            (a.flex, a.bea,
             _ts(today - timedelta(days=FLEX_START_DAYS_AGO)
                 + timedelta(days=7 * i), 17), 1.0, None, a.studio2)
            for i in range(FLEX_SESSIONS)])

        # Neither recurring series may land on today, or a scan matches whichever
        # of two sessions is nearer the clock and the suite passes or fails by
        # the hour it runs at. Checked rather than trusted: the offsets above are
        # only correct as long as nobody edits the intervals.
        day = access.day_bounds()
        for label, series in (("ballet", a.ballet_sessions), ("flex", a.flex_sessions)):
            starts = {x["id"]: x["starts_at"] for x in
                      repo.find("sessions", {"id": {"in": series}})}
            clash = [s for s in series if day[0] <= starts[s] < day[1]]
            assert not clash, (
                f"the {label} series put {len(clash)} session(s) on today; adjust "
                f"{label.upper()}_START_DAYS_AGO so the interval never divides it")

        # One ballet session later today, for the arriving-early path. Placed a
        # few hours out but kept inside today, since "one check-in per day" is
        # scoped to the session's own calendar day.
        a.today_ballet = add_session(repo, a.ballet, a.ana, later_today(3), 1.5,
                                     status="scheduled", studio_id=a.studio1)

        # -------------------------------------------------- clients
        def client_doc(name, phone, **extra):
            return {"name_en": name, "phone": phone,
                    "joined_on": extra.pop("joined_on", today.isoformat()),
                    "created_at": db.now(), "active": 1, **extra}

        # Dana takes both classes — the subject the one-card-per-class rule
        # is for. Karim is archived.
        (a.dual, a.solo_ballet, a.solo_flex, a.lapsed, a.planless,
         a.archived) = repo.insert_many("clients", [
            client_doc("Dana Halim", "01111111111", age=12.5,
                       school="Manor House"),
            client_doc("Farah Adel", "01111111112", age=9.0),
            client_doc("Hana Sabry", "01111111113", age=4.8),
            client_doc("Injy Tarek", "01111111114", age=15.0,
                       joined_on=(today - timedelta(days=120)).isoformat()),
            client_doc("Jana Wael", "01111111115", age=7.0),
            client_doc("Karim Nour", "01111111116", age=11.0)])
        repo.update("clients", a.archived, {"active": 0})

        # -------------------------------------------------- plans
        def split(session_ids):
            now = db.now()
            starts = {x["id"]: x["starts_at"] for x in
                      repo.find("sessions", {"id": {"in": list(session_ids)}})}
            past = [s for s in session_ids if starts[s] < now]
            future = [s for s in session_ids if starts[s] >= now]
            return past, future

        past_b, future_b = split(a.ballet_sessions)
        past_f, future_f = split(a.flex_sessions)

        # 12 sessions: at or above access.FREEZE_MIN_SESSIONS, so freezable.
        # Deliberately one slot short of fully assigned, so `unassigned` is
        # non-zero and the attention list has something to find.
        a.dual_ballet_plan = _plan(repo, a.dual, a.ballet, "12 sessions", 12,
                                   price=4100.0, paid_on=today.isoformat())
        _fill(repo, a.dual, a.dual_ballet_plan,
              past_b[-7:] + [a.today_ballet] + future_b[:3])

        # 8 sessions: below the freeze minimum, so can_freeze() must refuse it.
        # No flex session runs today, which is what makes the flex card's refusal
        # in test_the_card_decides_which_class a real assertion rather than an
        # accident of the hour the suite happens to run at.
        a.dual_flex_plan = _plan(repo, a.dual, a.flex, "8 sessions", 8, price=2000.0)
        _fill(repo, a.dual, a.dual_flex_plan, (past_f + future_f)[:8])

        a.solo_ballet_plan = _plan(repo, a.solo_ballet, a.ballet, "12 sessions", 12,
                                   price=4100.0)
        _fill(repo, a.solo_ballet, a.solo_ballet_plan, (past_b + future_b)[:12])

        # Unpriced on purpose: the ballet roster writes "yes", not an amount, and
        # a plan nobody wrote a price for must not report as zero revenue.
        a.solo_flex_plan = _plan(repo, a.solo_flex, a.flex, "4 sessions", 4,
                                 price=None)
        _fill(repo, a.solo_flex, a.solo_flex_plan, future_f[:4])

        a.lapsed_plan = _plan(repo, a.lapsed, a.ballet, "4 sessions", 4, price=900.0,
                              starts_on=today - timedelta(days=120))
        _fill(repo, a.lapsed, a.lapsed_plan, past_b[:4])

        # -------------------------------------------------- cards
        # One per class, which is what makes "the card decides the class" mean
        # anything for the dual client.
        a.dual_ballet_card = _card(repo, a.dual, a.ballet)
        a.dual_flex_card = _card(repo, a.dual, a.flex)
        a.solo_ballet_card = _card(repo, a.solo_ballet, a.ballet)

        # -------------------------------------------------- payroll
        # The salary sheet's half of the picture: one row per instructor per day.
        repo.insert_many("instructor_hours", [
            {"instructor_id": who,
             "work_date": (today - timedelta(days=i + 1)).isoformat(),
             "hours": hours, "source": "salary sheet", "created_at": db.now()}
            for i in range(10) for who, hours in ((a.ana, 4.0), (a.bea, 3.0))])

        return a
