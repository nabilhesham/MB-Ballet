"""/api/classes/* — the offering: class definitions and their rosters."""

from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import access
import db
import repo as data


router = APIRouter()


# ---------------------------------------------------------------- models
class ClassIn(BaseModel):
    name: str
    description: Optional[str] = None
    colour: str = "#141414"
    # The length a session of this class *usually* runs, offered as the
    # starting value in the session form and shown on the class page. It is
    # not the length of any session: that is the session's own field, and
    # nothing here writes it. See update_class below.
    duration_hours: float = 1.5
    level: Optional[str] = None
    # The room this class is normally taught in. A default that cascades
    # onto its upcoming sessions, exactly like instructor_id below -- and
    # unlike duration_hours, which deliberately does not; see update_class.
    #
    # Left out, it falls back to the first active room (Studio 1), not to
    # NULL: a class in no room puts its sessions in no room, where
    # slot_conflict() can see nothing to clash with -- see access.py.
    studio_id: Optional[int] = None
    # A default, not a lock: what a new session falls back to when no
    # instructor is chosen, and what every upcoming session's instructor is
    # overwritten to when this changes (see update_class below).
    instructor_id: Optional[int] = None


# ---------------------------------------------------------------- helpers
def _room(repo, studio_id, keep=None):
    """
    The room to write: the one chosen, else `keep`, else the academy's
    first active room.

    Never NULL where a row can carry one. A class in no room hands its
    sessions no room either, and a session in no room clashes with nothing
    -- which is the double booking slot_conflict() exists to prevent. See
    access.default_studio().

    **`keep` is what an edit passes, and leaving it out was a real bug the
    relabelling exposed.** An omitted room on a PUT used to fall straight
    to the default, which is not "do not clear it" -- it is "move this
    class to the default room", and because the cascade below follows the
    class, every upcoming session went with it. It was invisible for as
    long as the default happened to be the room the class was already in;
    the moment the academy relabelled its rooms and the default moved, a
    save from any caller that omits the field silently emptied a class out
    of its own room. A create has nothing to keep, so it still takes the
    default.
    """
    if studio_id is not None:
        return studio_id
    return keep if keep is not None else access.default_studio(repo)


# ---------------------------------------------------------------- routes
@router.get("/api/classes")
def list_classes(status: str = "active"):
    """
    `status="archived"` is the whole other half of this list, not an overlay
    on top of the active one -- same convention as /api/instructors' status
    param.
    """
    repo = data.connect()
    try:
        active = 0 if status == "archived" else 1
        return repo.classes_with_counts(active, access.lapsed_cutoff())
    finally:
        repo.close()


@router.post("/api/classes")
def create_class(body: ClassIn):
    repo = data.connect()
    try:
        return {"id": repo.insert("classes", {
            "name": body.name, "description": body.description,
            "colour": body.colour, "duration_hours": body.duration_hours,
            "level": body.level, "instructor_id": body.instructor_id,
            "studio_id": _room(repo, body.studio_id)})}
    finally:
        repo.close()


@router.put("/api/classes/{clid}")
def update_class(clid: int, body: ClassIn):
    repo = data.connect()
    try:
        # Resolved before the block, so the cascade below and the row it
        # writes are given the same room. A save that left this out keeps
        # the room the class is already in -- clearing it would leave the
        # one state slot_conflict() cannot reason about, and defaulting it
        # would move the class and its sessions somewhere nobody asked for.
        current = repo.get("classes", clid)
        if not current:
            raise HTTPException(404, "no such class")
        studio_id = _room(repo, body.studio_id, keep=current["studio_id"])
        # The class and its cascade are one change: a run that set the
        # default and then failed to apply it would leave the sessions
        # disagreeing with the class they belong to.
        with repo.begin():
            repo.update("classes", clid, {
                "name": body.name, "description": body.description,
                "colour": body.colour, "duration_hours": body.duration_hours,
                "level": body.level, "instructor_id": body.instructor_id,
                "studio_id": studio_id})
            # The class's instructor is a default that cascades: every session
            # that hasn't happened yet is overwritten to match, whatever
            # instructor it had before — not just the ones with none. Past and
            # cancelled sessions are untouched; the "upcoming" predicate here is
            # the same one list_classes' own `upcoming` count uses.
            cascaded = repo.update_where(
                "sessions",
                {"class_id": clid, "status": "scheduled",
                 "starts_at": {"gt": db.now()}},
                {"instructor_id": body.instructor_id})
            # **The length does not cascade, and that is deliberate.** It
            # used to: access.relength_sessions() rewrote every upcoming
            # session's duration and its stored `ends_at` to match the
            # class, which meant editing a class silently moved the moment
            # a dozen already-scheduled sessions end -- and a session that
            # could not be lengthened without running into the next one was
            # left behind, so the timetable ended up holding both answers
            # anyway. A session's length is its own from the moment it is
            # scheduled; this field is only the value the form offers next
            # time. Changing it changes nothing already on the timetable.
            #
            # The **studio** does cascade, like the instructor: moving a
            # class to the other room is what somebody means by editing it
            # here, and a room changes nothing about when a session ends.
            # The one thing it can hit is the other room being busy at that
            # hour -- two classes legitimately run at once in two rooms --
            # so a session that cannot move stays where it is and is named.
            # See access.restudio_sessions().
            rooms = access.restudio_sessions(repo, clid, studio_id)
        return {"ok": True, "cascaded_sessions": cascaded,
                "moved_sessions": rooms["moved"],
                "studio_clashes": rooms["skipped"]}
    finally:
        repo.close()


@router.get("/api/classes/{clid}")
def get_class(clid: int):
    repo = data.connect()
    try:
        c = repo.get("classes", clid)
        if not c:
            raise HTTPException(404, "no such class")
        # The room, named. One `get` of a tiny row rather than a port
        # change: the class page is the only screen that reads a single
        # class, and classes_with_counts() already carries the name for
        # the list.
        room = repo.get("studios", c["studio_id"]) if c["studio_id"] else None
        c["studio_name"] = room["name"] if room else None
        c["sessions"] = repo.class_sessions(clid, 80)
        # A month after their last plan here ran out, a client stops being
        # a student of this class. Nothing is deleted — see repo/ports.py.
        c["students"] = repo.class_students(clid, access.lapsed_cutoff())
        _with_plan_state(repo, clid, c["students"])
        return c
    finally:
        repo.close()


def _with_plan_state(repo, clid: int, students: list) -> None:
    """
    Put each student's balance for **this class** onto their row, in place.

    The roster said how many slots they have held and how many they attended
    — the history — and nothing about whether they can still come. A
    receptionist looking at who is in Ballet Level 8 wants to see the one
    whose plan ran out last week and the one down to a single session, and
    was having to open each profile to find out.

    **This class's plan, never "their plan".** `repo.active_plans_for()`
    answers with a client's soonest-to-expire plan across every class, which
    on this page would print a Flexibility balance on the Ballet roster —
    true about the client and not an answer to the question the screen is
    asking. One plan per class per client is the invariant that makes
    `active_plan()` answerable at all, so the class's own live plans are
    enough, and the soonest-to-expire wins if that invariant is ever broken.

    Two round trips for the whole page, not two per student: one `find` over
    this class's live plans and one `plan_states()` behind it. A student with
    no live plan here keeps no balance fields at all, which `<BalancePill>`
    reads as "no plan" — correct for somebody on the roster from bookings
    they attended under a plan that has since gone.
    """
    if not students:
        return
    # The classes each of them is in, which on *this* page is worth a column
    # precisely because it shows the others: a child on the Ballet roster who
    # also comes to Flexibility reads as both, and the receptionist taking
    # the register can see it without opening a profile. One round trip for
    # the whole roster -- see repo.classes_for().
    classes = repo.classes_for([r["id"] for r in students])
    for row in students:
        row["classes"] = classes.get(row["id"], [])
    subs = repo.find("subscriptions", {"class_id": clid, "active": 1},
                     sort=[("expires_on", 1)])
    by_client = {}
    for sub in subs:
        by_client.setdefault(sub["client_id"], sub)
    states = access.plan_states(repo, [s["id"] for s in by_client.values()])
    for row in students:
        sub = by_client.get(row["id"])
        st = states.get(sub["id"]) if sub else None
        if not st:
            continue
        row.update({
            "plan": st["plan"], "remaining": st["remaining"],
            "expires_on": st["expires_on"], "unassigned": st["unassigned"],
            "frozen": st["frozen"], "frozen_until": st["frozen_until"],
        })


@router.delete("/api/classes/{clid}")
def delete_class(clid: int, hard: bool = False):
    """Archive, or remove entirely. The rules live in access.delete_class()."""
    repo = data.connect()
    try:
        r = access.delete_class(repo, clid, hard=hard)
        if not r["ok"]:
            raise HTTPException(r.get("status", 400), r["error"])
        return r
    finally:
        repo.close()

@router.post("/api/classes/{clid}/unarchive")
def unarchive_class(clid: int):
    repo = data.connect()
    try:
        if not repo.update("classes", clid, {"active": 1}):
            raise HTTPException(404, "no such class")
        return {"ok": True}
    finally:
        repo.close()
