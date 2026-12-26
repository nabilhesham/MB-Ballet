"""
/api/sessions/* — dated occurrences, their rosters, and booking moves.

`move_booking` lives here rather than under api/clients.py despite its URL
(`/api/clients/{cid}/move-booking/{from_sid}`) because it is a booking
operation through and through — same access.move_booking() call, same
JSONResponse-with-ok pattern as book/unbook right above it.
"""

from datetime import datetime, timedelta
from typing import Optional

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel

import access
import db
import repo as data


router = APIRouter()


def _room(repo, studio_id, cl):
    """
    Which room a session goes in: the one named, else its class's, else
    the academy's first active room.

    Three steps rather than two because the last one is what keeps the
    NULL out. See access.default_studio(); the same ladder is in
    api/classes.py for a class.
    """
    if studio_id is not None:
        return studio_id
    return cl["studio_id"] if cl["studio_id"] is not None else access.default_studio(repo)


def _length(hours) -> float:
    """
    The one check on a session's length, so the two create paths and the edit
    cannot disagree about what a length is.

    A zero or negative one is refused rather than stored: `ends_at` is
    `starts_at + hours*3600`, so a session of no length ends at the moment it
    begins -- it occupies no slot, which makes slot_conflict() blind to it,
    and its end-of-session event fires the instant it is created, writing off
    everybody booked into it. A sentence, not a 422 full of dicts.
    """
    if hours is None or hours <= 0:
        raise HTTPException(400, "How long is the class? Give a length in hours.")
    return float(hours)


# ---------------------------------------------------------------- models
# duration_hours is **required** on the two models that create a session,
# and that is the point of it rather than strictness for its own sake. It was
# optional, falling back to `classes.duration_hours` -- so a session's length
# was the class's length at the moment it was created, and a class corrected
# afterwards left the timetable disagreeing with itself. A session's length is
# its own; the class's is a starting value the *form* offers, and nothing on
# this side reads it.
class SessionIn(BaseModel):
    class_id: int
    instructor_id: Optional[int] = None
    starts_at: int
    duration_hours: float
    # The room. Left out, it falls back to the class's -- the same shape
    # instructor_id has, and deliberately *not* the shape duration_hours
    # has: a length must be chosen because nothing can stand in for it,
    # where a room has an obvious default and every class has one.
    studio_id: Optional[int] = None
    notes: Optional[str] = None


class SessionEdit(BaseModel):
    class_id: Optional[int] = None
    instructor_id: Optional[int] = None
    starts_at: Optional[int] = None
    duration_hours: Optional[float] = None
    studio_id: Optional[int] = None
    notes: Optional[str] = None
    status: Optional[str] = None


class RepeatIn(BaseModel):
    class_id: int
    instructor_id: Optional[int] = None
    starts_at: int
    weeks: int = 8
    weekdays: list[int] = []
    duration_hours: float
    studio_id: Optional[int] = None


class BookIn(BaseModel):
    client_id: int
    # Naming the plan is what lets a session of another class be booked: with
    # no plan in that session's class there is nothing for book() to resolve
    # on its own. Only the client profile's corrections send these two.
    subscription_id: Optional[int] = None
    allow_other_class: bool = False


class StatusIn(BaseModel):
    client_id: int
    status: str


class BulkDeleteIn(BaseModel):
    ids: list[int]
    force: bool = False


class MoveIn(BaseModel):
    to_session_id: int
    # Corrections made on the client profile may land on another class's
    # session; the booking keeps the plan that paid for it either way.
    allow_other_class: bool = False
    status: Optional[str] = None


# ---------------------------------------------------------------- routes
@router.get("/api/sessions")
def list_sessions(start: int = 0, end: int = 0, class_id: int = 0, available_for: int = 0):
    """
    The timetable, optionally windowed.

    Leaving `start` and `end` off means **no date bound at all** — every
    session there is. It used to mean a default window of last week plus
    four, which nothing ever asked for and which made "no range" quietly mean
    "some range": the Sessions screen carried its own hardcoded window
    instead, the calendar asked for whatever month you turned to, and the two
    disagreed about what existed. A session outside the list's range still
    showed in the calendar and still held its slot against `slot_conflict()`,
    so scheduling over it was refused by something the list gave no way to
    find or delete.

    0 is how a query string spells "not given", so it is what None means here.
    """
    repo = data.connect()
    try:
        # Half-open, where this was BETWEEN ... AND. `available_for` drops
        # sessions the client already holds a slot in.
        return repo.sessions_in_range(
            start or None, (end + 1) if end else None,
            class_id=class_id, not_booked_by=available_for)
    finally:
        repo.close()


@router.post("/api/sessions")
def create_session(body: SessionIn):
    repo = data.connect()
    try:
        cl = repo.get("classes", body.class_id)
        if not cl:
            raise HTTPException(404, "no such class")
        # No instructor named explicitly -> fall back to the class's default,
        # if it has one. Naming one, even a different one, always wins.
        instructor_id = body.instructor_id if body.instructor_id is not None else cl["instructor_id"]
        hours = _length(body.duration_hours)
        # No room named -> the class's, the same fallback the instructor
        # takes. Naming one, even the other room, always wins. And a class
        # that somehow has none falls through to the academy's first active
        # room rather than to NULL: a session in no room clashes with
        # nothing, which is the double booking slot_conflict() prevents.
        studio_id = _room(repo, body.studio_id, cl)
        # The check and the insert under one lock. Deferred, the slot could
        # be taken between deciding it was free and writing into it.
        with repo.begin():
            clash = access.slot_conflict(repo, body.starts_at, hours, studio_id)
            if clash:
                raise HTTPException(400, access.slot_taken_message(clash))
            new_id = repo.insert("sessions", {
                "class_id": body.class_id, "instructor_id": instructor_id,
                "starts_at": body.starts_at, "duration_hours": hours,
                "ends_at": access.ends_at_of(body.starts_at, hours),
                "studio_id": studio_id, "notes": body.notes})
        return {"id": new_id}
    finally:
        repo.close()


@router.post("/api/sessions/repeat")
def repeat_sessions(body: RepeatIn):
    repo = data.connect()
    try:
        cl = repo.get("classes", body.class_id)
        if not cl:
            raise HTTPException(404, "no such class")
        instructor_id = body.instructor_id if body.instructor_id is not None else cl["instructor_id"]
        base = datetime.fromtimestamp(body.starts_at)
        weekdays = body.weekdays or [base.weekday()]
        hours = _length(body.duration_hours)
        studio_id = _room(repo, body.studio_id, cl)
        # A term is generated as one change. Each date is still
        # skipped individually on a clash, but a failure partway
        # through must not leave half a term behind.
        candidates = []
        for w in range(body.weeks):
            monday = base - timedelta(days=base.weekday()) + timedelta(weeks=w)
            for wd in weekdays:
                when = monday.replace(hour=base.hour, minute=base.minute,
                                      second=0, microsecond=0) + timedelta(days=wd)
                ts = int(when.timestamp())
                if ts >= body.starts_at:
                    candidates.append(ts)
        candidates.sort()
        # The dates are this route's business; which of them may be used is
        # access.py's. A whole term is generated at once, so one taken evening
        # in week 7 must not cost the other eleven -- see access.repeat_sessions
        # for the three rules that survive the batching.
        with repo.begin():
            return access.repeat_sessions(repo, body.class_id, instructor_id,
                                          candidates, hours, studio_id)
    finally:
        repo.close()


@router.get("/api/sessions/{sid}")
def get_session(sid: int):
    repo = data.connect()
    try:
        s = repo.session_detail(sid)
        if not s:
            raise HTTPException(404, "no such session")
        s["roster"] = access.session_roster(repo, sid)
        # The classes each of them is in, the same column the Clients list
        # and the class roster carry. One round trip for the whole roster.
        classes = repo.classes_for([r["id"] for r in s["roster"]])
        for row in s["roster"]:
            row["classes"] = classes.get(row["id"], [])
        return s
    finally:
        repo.close()


@router.put("/api/sessions/{sid}")
def edit_session(sid: int, body: SessionEdit, clear_instructor: bool = False):
    """
    Partial update — only the fields sent are touched, via exclude_none. That
    is also why clearing the instructor needs its own flag: a plain
    instructor_id=null is indistinguishable from "wasn't sent" once
    exclude_none drops it, so it silently never reached the database. Pass
    ?clear_instructor=true instead of instructor_id to blank it back to none.
    """
    repo = data.connect()
    try:
        if not repo.exists("sessions", {"id": sid}):
            raise HTTPException(404, "no such session")
        fields = body.model_dump(exclude_none=True)
        if "duration_hours" in fields:
            fields["duration_hours"] = _length(fields["duration_hours"])
        if clear_instructor:
            fields["instructor_id"] = None
        if not fields:
            return {"ok": True}
        # Moving a session or stretching it can walk into another one, so the
        # slot is re-checked against the values this edit is about to write —
        # ignoring the session itself, which of course overlaps where it is.
        with repo.begin():
            # Moving a session, stretching it, or sending it to the other
            # room all change which slot it wants -- so all three re-check.
            if ("starts_at" in fields or "duration_hours" in fields
                    or "studio_id" in fields):
                cur = repo.get("sessions", sid)
                clash = access.slot_conflict(
                    repo,
                    fields.get("starts_at", cur["starts_at"]),
                    fields.get("duration_hours", cur["duration_hours"]),
                    fields.get("studio_id", cur["studio_id"]),
                    exclude_id=sid)
                if clash:
                    raise HTTPException(400, access.slot_taken_message(clash))
                # Moving or stretching a session moves its end. ends_at is
                # stored, not derived, so it has to travel with them. A room
                # change moves no end, and recomputing it from the values
                # already on the row writes back what is there.
                fields["ends_at"] = access.ends_at_of(
                    fields.get("starts_at", cur["starts_at"]),
                    fields.get("duration_hours", cur["duration_hours"]))
            repo.update("sessions", sid, fields)
        return {"ok": True, "changed": list(fields)}
    finally:
        repo.close()


@router.post("/api/sessions/{sid}/cancel")
def cancel_the_session(sid: int):
    repo = data.connect()
    try:
        return access.cancel_session(repo, sid)
    finally:
        repo.close()


@router.put("/api/sessions/{sid}/status/{status}")
def set_session_status(sid: int, status: str):
    if status not in ("scheduled", "completed", "cancelled"):
        raise HTTPException(400, "bad status")
    repo = data.connect()
    try:
        # Cancelling frees the slot, so bringing a session back has to find it
        # still free — otherwise cancel, schedule something else, un-cancel
        # would put two classes in one slot by the back door.
        with repo.begin():
            if status != "cancelled":
                row = repo.get("sessions", sid)
                if not row:
                    raise HTTPException(404, "no such session")
                clash = access.slot_conflict(repo, row["starts_at"],
                                             row["duration_hours"],
                                             row["studio_id"], exclude_id=sid)
                if clash:
                    raise HTTPException(400, access.slot_taken_message(clash))
            repo.update("sessions", sid, {"status": status})
        return {"ok": True}
    finally:
        repo.close()


@router.delete("/api/sessions/{sid}")
def delete_session(sid: int, force: bool = False):
    """Delete one session. Deleting one is deleting a list of one."""
    repo = data.connect()
    try:
        r = access.delete_sessions(repo, [sid], force=force)
        if r["blocked"]:
            held = r["blocked"][0]["attendance"]
            raise HTTPException(400, f"{held} attendance record(s) — cancel it instead")
        return {"ok": True, "released": r["released"]}
    finally:
        repo.close()


@router.post("/api/sessions/bulk-delete")
def bulk_delete_sessions(body: BulkDeleteIn):
    """
    Delete several sessions at once, applying the same rule delete_session
    applies to one: a session carrying attendance is kept back unless force
    is set, because losing the record of who turned up is worse than a
    cluttered timetable.

    Kept-back sessions are named in the response rather than failing the
    batch — clearing a term with one taught week in the middle of it should
    remove the other eleven and say why the twelfth stayed.
    """
    repo = data.connect()
    try:
        return access.delete_sessions(repo, body.ids, force=body.force)
    finally:
        repo.close()


@router.post("/api/sessions/{sid}/book")
def book_into_session(sid: int, body: BookIn):
    repo = data.connect()
    try:
        r = access.book(repo, body.client_id, sid,
                        subscription_id=body.subscription_id,
                        allow_other_class=body.allow_other_class)
        return JSONResponse(r, status_code=200 if r["ok"] else 400)
    finally:
        repo.close()


@router.delete("/api/sessions/{sid}/book/{cid}")
def unbook_from_session(sid: int, cid: int):
    repo = data.connect()
    try:
        r = access.unbook(repo, cid, sid)
        return JSONResponse(r, status_code=200 if r["ok"] else 400)
    finally:
        repo.close()


@router.post("/api/sessions/{sid}/status-of")
def set_attend_status(sid: int, body: StatusIn):
    repo = data.connect()
    try:
        r = access.set_status(repo, sid, body.client_id, body.status)
        return JSONResponse(r, status_code=200 if r["ok"] else 400)
    finally:
        repo.close()


@router.post("/api/clients/{cid}/move-booking/{from_sid}")
def move_booking(cid: int, from_sid: int, body: MoveIn):
    repo = data.connect()
    try:
        r = access.move_booking(repo, cid, from_sid, body.to_session_id,
                                allow_other_class=body.allow_other_class,
                                status=body.status)
        return JSONResponse(r, status_code=200 if r["ok"] else 400)
    finally:
        repo.close()
