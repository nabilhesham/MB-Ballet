"""
Load MB Ballet Academy from the academy's own spreadsheets.

    ENTRY_SECRET=... python scripts/seed.py --force

Wipes academy.db and rebuilds it from the workbooks listed in SHEETS below.
Never run this once the database has moved ahead of the sheets.

Add a new term's workbook by adding a line to SHEETS. Nothing else needs
changing: the readers in sheets.py work from the header rows, so a block that
gains a column or drops one still imports.

    python scripts/seed.py --force --dry-run     parse and report, write nothing
    python scripts/seed.py --force --no-cards    skip the card PNGs (much faster)
"""

import os
import pathlib
import sys
from datetime import date, datetime, time, timedelta

# This script lives in scripts/ -- apart from the app itself, so nobody has to
# work out which files are the app and which are run by hand. The app's own
# modules are therefore one directory up, and the path has to say so before
# the first of them is imported.
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))

# Before `import db` and before anything reads an environment variable.
# start.sh deliberately does not export .env into the shell -- a Mongo URI's
# `&` does not survive sourcing -- and relies on each entry point reading the
# file itself. Every one of them did except this one, so `./start.sh --seed`
# arrived here with no ENTRY_SECRET and stopped with "ENTRY_SECRET is not set"
# against a .env that had one in it: the seed silently did nothing.
import config

config.load_env()

import access                                   # noqa: E402
import cards                                    # noqa: E402
import db                                       # noqa: E402
import images                                   # noqa: E402
import identity                                 # noqa: E402
import sheets                                   # noqa: E402
from repo.sqlite import SqliteRepo              # noqa: E402


def sqlite_repo() -> SqliteRepo:
    """
    The seed writes academy.db, whatever MB_DB_BACKEND says.

    repo.connect() is the wrong question for an importer. This reads the
    academy's workbooks and rebuilds the database from them, and its first act
    is drop_all() -- against a hosted Mongo that is a wipe of the live record
    with nothing to undo it from. migrate_to_mongo.py is the one thing that
    writes to Mongo, and it reads what this produced.
    """
    return SqliteRepo(db.connect(config.sqlite_path()))

# ---------------------------------------------------------------- the sheets
# Real client data. Drop the term's workbooks in sheets/ and list them here.
#   kind    "roster"  one block per class group, one row per student
#           "salary"  instructors across the top, working days down the side
#   family  the class these groups belong to; also the card colour family
SHEETS = [
    {"kind": "roster", "path": "sheets/ballet.xlsx",
     "family": "Ballet", "duration_hours": 1.5, "colour": "#87438E"},
    {"kind": "roster", "path": "sheets/flexibility.xlsx",
     "family": "Flexibility", "duration_hours": 1.0, "colour": "#C9679C"},
    {"kind": "salary", "path": "sheets/August_Salaries_2026.xlsx"},
]

# One shade per class group, so two sitting next to each other in the
# timetable are tellable apart. These were picked as shades of the old
# purple-and-pink logo and are **kept** now that the brand is black: a
# class colour is signal, not branding -- it is how a roster dot, a
# calendar block and a card accent say which class this is -- and greying
# them out would take that away to match a logo nobody is comparing them
# against. The default for a class with no colour is the brand, which is
# a different question. Cycled per group within a family.
SHADES = {
    "Ballet":      ["#87438E", "#9C5AA3", "#6E3474", "#B07AB5", "#5A2A60"],
    "Flexibility": ["#C9679C", "#EAAECA", "#A94E7F", "#D98CB4"],
}

# How far past the last sheet entry to lay down the weekly timetable. A pack of
# N once-a-week sessions needs N weeks of calendar in front of it before every
# paid slot can be pointed at a real session, and the largest pack sold is 12.
WEEKS_AHEAD = 12

# The ballet sheet sells months, not session packs: one class a week.
SESSIONS_PER_MONTH = 4


def parse_sheets(warn):
    """Read every workbook in SHEETS. Returns (rosters, payrolls)."""
    rosters, payrolls = [], []
    for spec in SHEETS:
        path = spec["path"]
        if not os.path.exists(path):
            warn(f"{path} is missing — skipped")
            continue
        if spec["kind"] == "roster":
            r = sheets.read_roster(path, spec["family"],
                                   spec.get("duration_hours", 1.5))
            r.colour = spec.get("colour")
            rosters.append(r)
            warn(*r.warnings)
        else:
            p = sheets.read_salaries(path)
            payrolls.append(p)
            warn(*p.warnings)
    return rosters, payrolls


# ---------------------------------------------------------------- instructors
def seed_instructors(repo, payrolls, rosters, warn):
    """
    Instructors come from the salary sheet, which is the only place their rate
    is written down. Anyone named on a roster block but absent from payroll is
    still created — they teach here, their rate just is not known yet.
    """
    with repo.begin():
        ids = {}
        for p in payrolls:
            for pay in p.instructors:
                key = pay.name.lower()
                if key in ids:
                    continue
                ids[key] = repo.insert("instructors", {
                    "name": pay.name, "hourly_rate": pay.hourly_rate,
                    "specialty": None})

        def match(name):
            """
            The salary sheet writes "karma dorra"; the roster block heading says
            "With Captain Karma". Reception uses first names, so a unique first
            name is enough to be the same person — an ambiguous one is not.
            """
            low = name.lower().strip()
            if low in ids:
                return ids[low]
            first = low.split()[0]
            hits = [k for k in ids if k.split()[0] == first]
            return ids[hits[0]] if len(hits) == 1 else None

        for r in rosters:
            for g in r.groups:
                if not g.instructor:
                    continue
                iid = match(g.instructor)
                if iid is None:
                    iid = ids[g.instructor.lower()] = repo.insert(
                        "instructors", {"name": g.instructor, "hourly_rate": 0})
                    warn(f"{g.instructor}: teaches {g.class_name} but is not on the "
                         f"salary sheet — created with no hourly rate")
                g.instructor_id = iid

        for p in payrolls:
            for pay in p.instructors:
                iid = ids[pay.name.lower()]
                for when, hours in sorted(pay.days.items()):
                    repo.insert_ignore("instructor_hours", {
                        "instructor_id": iid, "work_date": when.isoformat(),
                        "hours": hours, "source": os.path.basename(p.path),
                        "created_at": db.now()})
        return ids


# ---------------------------------------------------------------- the timetable
def seed_classes_and_sessions(repo, rosters, warn):
    """
    One class per block of the roster, and its weekly sessions.

    The sheet's blocks are the real classes: "grade 6" and "level 8" meet at
    different hours with different students, and a single "Ballet" class would
    make one card open both doors. The instructor goes on each session, not on
    the class, so a substitute for one Wednesday stays a fact about that
    Wednesday.
    """
    with repo.begin():
        class_of, sessions_of = {}, {}
        shade_used = {}

        for r in rosters:
            for g in r.groups:
                palette = SHADES.get(g.family, [r.colour or "#141414"])
                n = shade_used.get(g.family, 0)
                shade_used[g.family] = n + 1
                desc = g.title.strip()
                cid = class_of[id(g)] = repo.insert("classes", {
                    "name": g.class_name, "description": desc,
                    "colour": palette[n % len(palette)],
                    "duration_hours": g.duration_hours, "level": g.level})

                weekdays = g.grid_weekdays()
                dates = [s.on for st in g.students for s in st.slots]
                dates += [st.paid_date for st in g.students if st.paid_date]
                if not dates and not weekdays:
                    sessions_of[cid] = {}
                    warn(f"{g.class_name}: nothing dated in the sheet — "
                         f"no sessions generated")
                    continue

                first = min(dates) if dates else date.today()
                last = max(max(dates) if dates else date.today(),
                           date.today() + timedelta(weeks=WEEKS_AHEAD))
                if not weekdays and g.weekday is not None:
                    weekdays = [g.weekday]

                by_date = {}
                for wd in weekdays or []:
                    d = first - timedelta(days=(first.weekday() - wd) % 7)
                    while d <= last:
                        by_date.setdefault(d, None)
                        d += timedelta(weeks=1)
                # A makeup class the sheet records on a day the group does not
                # normally meet is still a session that happened. Adding it keeps
                # the attendance mark attached to a real date.
                for d in dates:
                    by_date.setdefault(d, None)

                for d in sorted(by_date):
                    starts = int(datetime.combine(d, time(g.hour, g.minute)).timestamp())
                    ends = access.ends_at_of(starts, g.duration_hours)
                    status = "completed" if ends < db.now() else "scheduled"
                    by_date[d] = (repo.insert("sessions", {
                        "class_id": cid,
                        "instructor_id": getattr(g, "instructor_id", None),
                        "starts_at": starts, "duration_hours": g.duration_hours,
                        "ends_at": ends, "status": status}), starts)
                sessions_of[cid] = by_date
        return class_of, sessions_of


# ---------------------------------------------------------------- the students
def _identity(student):
    """
    One person, however many blocks they appear in.

    The phone number is the identity: the same student is "rodaina hesham" on
    the flexibility sheet and "rodina hesham" on the ballet one, and merging
    them is what makes her two cards belong to one client rather than two.

    Note this merges on the number ALONE, where the admin now refuses a
    duplicate only on the number *and* the name together (see
    access.duplicate_client). The two differ on purpose and the difference
    has a cost worth knowing: two real siblings sharing a parent's mobile
    arrive from the sheets as one client. Matching on the name as well would
    split "rodaina"/"rodina" back into two half-profiles, which is the
    failure this key exists to prevent, so neither answer is free. If the
    sheets ever start carrying siblings on one number, that is the moment to
    fix it here -- with a reported warning rather than a silent guess.
    """
    return identity.phone_key(student.phone) or f"name:{identity.name_key(student.name)}"


def _plan(student, family):
    """Plan size, name and expiry window, as the two sheets each express them."""
    if family == "Ballet":
        months = student.months or 1
        total = months * SESSIONS_PER_MONTH
        name = f"{months} month" + ("s" if months > 1 else "")
        if student.months is None:
            total, name = max(1, len(student.slots)), "Single class"
    else:
        months = None
        total = student.sessions or max(1, len(student.slots))
        name = f"{total} session" + ("s" if total > 1 else "")
    return total, name, months


def seed_clients(repo, rosters, class_of, sessions_of, warn):
    with repo.begin():
        clients, subs = {}, []
        today = date.today()

        for r in rosters:
            for g in r.groups:
                cid_class = class_of[id(g)]
                grid = sessions_of.get(cid_class, {})

                for st in g.students:
                    key = _identity(st)
                    joined = st.paid_date or (st.slots[0].on if st.slots else today)

                    if key in clients:
                        client_id = clients[key]
                        # Later blocks fill in what the first one left blank.
                        repo.merge_client_facts(
                            client_id, age=st.age, school=st.school, dob=st.dob,
                            phone=st.phone, joined_on=joined.isoformat())
                    else:
                        client_id = clients[key] = repo.insert("clients", {
                            "name_en": st.name, "phone": st.phone, "age": st.age,
                            "dob": st.dob, "school": st.school,
                            "joined_on": joined.isoformat(), "notes": st.note,
                            "created_at": db.now()})

                    total, plan_name, months = _plan(st, g.family)
                    attended = len(st.slots)
                    if attended > total:
                        warn(f"{st.name} ({g.class_name}): {attended} sessions marked "
                             f"but the plan holds {total} — plan widened to fit")
                        total = attended

                    starts = st.paid_date or joined
                    expires = starts + timedelta(days=30 * (months or 1))
                    sub_id = repo.insert("subscriptions", {
                        "client_id": client_id, "class_id": cid_class,
                        "plan": plan_name, "sessions_total": total,
                        "price": st.price, "payment_note": st.paid_raw,
                        "months": months, "days_pattern": st.days,
                        "starts_on": starts.isoformat(),
                        "expires_on": expires.isoformat(),
                        # The sheet's own PAID DATE column, kept as the answer
                        # to "when was this paid" rather than only being spent
                        # on starts_on. A blank cell stays blank: unpaid, not
                        # guessed.
                        "paid_on": (st.paid_date.isoformat()
                                    if st.paid_date else None),
                        "created_at": db.now()})
                    subs.append(sub_id)

                    used = _book_attendance(repo, client_id, sub_id, st, grid,
                                            g.class_name, warn)
                    _book_forward(repo, client_id, sub_id, st, grid, total - used)
                    _fit_expiry(repo, sub_id, expires)
        return clients, subs


def _fit_expiry(repo, sub_id, expires):
    """
    Stretch the expiry to cover the sessions the plan is actually paying for.

    access.last_session_date() owns the rule now (plan_state() applies it
    live, on every read); the week added on top here is a seed-only concern
    -- the sheet gives a payment date, and several rows were paid weeks
    before the student started, so the plain arithmetic expires a plan
    halfway through the classes it bought.
    """
    covers = access.last_session_date(repo, sub_id)
    if covers is None:
        return
    end = date.fromisoformat(covers) + timedelta(days=7)
    if end > expires:
        repo.update("subscriptions", sub_id, {"expires_on": end.isoformat()})


def _book_attendance(repo, client_id, sub_id, student, grid, class_name, warn):
    """Turn the dates written across the row into settled bookings."""
    booked = 0
    seen = set()
    for slot in student.slots:
        if slot.on in seen:
            # The same date written into two columns. It was one class, so it
            # costs one slot; counting it twice would overstate what she used.
            warn(f"{student.name} ({class_name}): {slot.on} is written twice — "
                 f"counted once")
            continue
        seen.add(slot.on)
        entry = grid.get(slot.on)
        if not entry:
            continue
        session_id, starts = entry
        status = "present" if slot.present else "absent"
        repo.insert_ignore("bookings", {
            "client_id": client_id, "session_id": session_id,
            "subscription_id": sub_id, "status": status,
            "checked_in_at": starts + 600 if slot.present else None,
            # start+10min, derived rather than observed: the roster sheets
            # record *that* a student attended and never at what minute. Say
            # so in the column rather than letting it read as a door
            # check-in -- see db.py's note on checked_in_by.
            "checked_in_by": "sheet" if slot.present else None,
            "created_at": db.now()})
        booked += 1
    return booked


def _book_forward(repo, client_id, sub_id, student, grid, remaining):
    """
    Put the rest of the plan on the calendar.

    Every paid slot must point at a real session — an unassigned slot is a
    promise nobody has written down — so the leftovers go onto the next
    sessions this student's own days actually fall on.
    """
    if remaining <= 0:
        return
    after = max([s.on for s in student.slots] + [date.today() - timedelta(days=1)])
    wanted = set(student.weekdays)
    for when in sorted(d for d in grid if d > after):
        if remaining <= 0:
            break
        if wanted and when.weekday() not in wanted:
            continue
        session_id, _ = grid[when]
        made = repo.insert_ignore("bookings", {
            "client_id": client_id, "session_id": session_id,
            "subscription_id": sub_id, "status": "booked",
            "created_at": db.now()})
        if made is not None:
            remaining -= 1


# ---------------------------------------------------------------- the cards
def seed_cards(repo, make_pngs=True):
    """One card per client per class they hold a plan in."""
    # One read for the whole run rather than one per card.
    rooms = {r["id"]: r["name"] for r in repo.find("studios")}
    with repo.begin():
        import tokens
        n = 0
        plans = repo.find("subscriptions", {"class_id": {"ne": None}})
        people = {c["id"]: c for c in repo.find("clients")}
        klasses = {k["id"]: k for k in repo.find("classes")}
        # One card per (client, class). The query this replaces leaned on
        # SQLite letting a bare column through a GROUP BY, which picks an
        # arbitrary row; taking the first deterministically is the same
        # result and says so.
        seen = set()
        for plan in plans:
            key = (plan["client_id"], plan["class_id"])
            if key in seen:
                continue
            seen.add(key)
            client, klass = people[plan["client_id"]], klasses[plan["class_id"]]
            token = tokens.issue(plan["client_id"])
            repo.insert("credentials", {
                "client_id": plan["client_id"], "class_id": plan["class_id"],
                "token": token, "kind": "card", "issued_at": db.now()})
            if make_pngs:
                # Stored with the rest of the record, not written to cards/.
                png = cards.build_card(plan["client_id"], client["name_en"], token,
                                       plan["sessions_total"], plan["expires_on"],
                                       class_name=klass["name"],
                                       colour=klass["colour"],
                                       studio=rooms.get(klass.get("studio_id")))
                images.store(repo, images.CARD, plan["client_id"], png,
                             "image/png", variant=cards.class_slug(klass["name"]))
            n += 1
        return n


# ---------------------------------------------------------------- entry point
def main():
    argv = sys.argv[1:]
    dry = "--dry-run" in argv
    make_pngs = "--no-cards" not in argv

    if not dry:
        # Asked of the backend rather than of the filesystem. A database that
        # exists but was never seeded used to slip past this.
        probe = sqlite_repo()
        try:
            existing = not probe.is_empty()
        finally:
            probe.close()
        if existing and "--force" not in argv:
            print("The database already holds data. Re-run with --force to wipe it.")
            return
        if not os.environ.get("ENTRY_SECRET"):
            print("ENTRY_SECRET is not set — cards cannot be signed.\n"
                  "  set -a; source .env; set +a")
            return

    warnings = []

    def warn(*msgs):
        warnings.extend(m for m in msgs if m)

    rosters, payrolls = parse_sheets(warn)
    if not rosters and not payrolls:
        print("Nothing to seed. Put the academy's workbooks in sheets/ and list\n"
              "them in SHEETS at the top of seed.py. Expected:")
        for spec in SHEETS:
            print(f"  {spec['path']}")
        return

    if dry:
        for r in rosters:
            print(f"\n{r.path}")
            for g in r.groups:
                print(f"  {g.class_name:<24} {len(g.students):>3} students  "
                      f"{g.instructor or 'no instructor'}")
        for p in payrolls:
            print(f"\n{p.path}  {p.period}")
            for i in p.instructors:
                print(f"  {i.name:<18}{i.hours:>7}h  {i.hourly_rate:>7}/h")
        _report(warnings)
        return

    repo = sqlite_repo()
    try:
        repo.drop_all()
        seed_instructors(repo, payrolls, rosters, warn)
        class_of, sessions_of = seed_classes_and_sessions(repo, rosters, warn)
        seed_clients(repo, rosters, class_of, sessions_of, warn)
        # Rooms before cards, because the card prints the one its class is
        # in. The app does this on every start anyway and it is idempotent;
        # doing it here is what stops a freshly seeded database minting a
        # whole term of cards with the studio blank, which only reissuing
        # every one of them would fix. The sheets say nothing about rooms,
        # so every class lands in the default and is moved on the screen.
        access.ensure_studios(repo)
        seed_cards(repo, make_pngs)

        counts = {t: repo.count(t)
                  for t in ("instructors", "instructor_hours", "classes",
                            "sessions", "clients", "subscriptions",
                            "bookings", "credentials")}
        sold = repo.find("subscriptions", fields=["price"])
        money = {"paid": round(sum(p["price"] or 0 for p in sold), 2),
                 "unpriced": sum(1 for p in sold if p["price"] is None)}
    finally:
        repo.close()

    print("\nMB Ballet Academy loaded from the sheets:")
    for k, v in counts.items():
        print(f"  {k:<18}{v}")
    print(f"\n  recorded revenue  {money['paid']:.0f} EGP"
          f"   ({money['unpriced']} plans have no price in the sheet)")
    _report(warnings)
    print("\n  ENTRY_SECRET=... python server.py")
    print("  http://127.0.0.1:8000\n")


def _report(warnings):
    if not warnings:
        return
    print(f"\n{len(warnings)} thing(s) the sheets left ambiguous:")
    for w in warnings:
        print(f"  - {w}")


if __name__ == "__main__":
    main()
