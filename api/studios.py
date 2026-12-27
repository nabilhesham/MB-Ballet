"""
/api/studios/* — the rooms classes are taught in.

The academy has two, and which room a class is in is the thing that lets two
classes run at the same hour: `access.slot_conflict()` is scoped to a studio
rather than to the academy. Everything else here is the ordinary
resource shape — list, create, edit, archive, restore — written the way
api/instructors.py is, because an archived list with a way back is the
convention any resource in this app follows.
"""

from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

import access
import config
import db
import repo as data


router = APIRouter()


# ---------------------------------------------------------------- models
class StudioIn(BaseModel):
    name: str
    notes: Optional[str] = None
    # The EZVIZ serial of the lock on this room's door. Stored rather than
    # kept in .env because there is one per room now; a serial identifies a
    # device and opens nothing on its own (see CLAUDE.md's door section).
    # Nothing reads it yet -- door.py still opens the one lock .env names.
    lock_serial: Optional[str] = None


# ---------------------------------------------------------------- helpers
def _serial(raw):
    """
    The serial to store, or a refusal naming what is wrong with it.

    **Refused rather than cleaned**, unlike the `.env` seed. There a
    trailing `# comment` is a known artefact of the file's own syntax and
    dropping it is unambiguous; here somebody typed into a field labelled
    DOOR LOCK SERIAL, and a value that is not one usually means the whole
    thing was pasted from somewhere -- silently keeping its first word
    would store a serial nobody chose and open nothing, which is the
    failure this whole path has already produced once.
    """
    v = (raw or "").strip()
    if not v:
        return None
    if not config.looks_like_a_serial(v):
        raise HTTPException(400, "That does not look like a lock serial. It "
                                 "is on the EZVIZ device page under Device "
                                 "Information, and looks like BK5433560 -- "
                                 "letters and digits, with nothing after it.")
    return v.upper()


def _counts(repo, studios):
    """
    How much is riding on each room: classes that call it home, and sessions
    still to come in it.

    Two reads for the whole list rather than two per studio -- the list is
    short today, but an N+1 written on a short list is still the shape this
    app does not keep (see tests/test_query_budget.py).
    """
    any_own = access.any_room_has_a_lock(repo)
    homes, upcoming = {}, {}
    for c in repo.find("classes", {"active": 1}, fields=["id", "studio_id"]):
        homes[c["studio_id"]] = homes.get(c["studio_id"], 0) + 1
    for s in repo.find("sessions",
                       {"status": "scheduled", "starts_at": {"gt": db.now()}},
                       fields=["id", "studio_id"]):
        upcoming[s["studio_id"]] = upcoming.get(s["studio_id"], 0) + 1
    for st in studios:
        st["classes"] = homes.get(st["id"], 0)
        st["upcoming"] = upcoming.get(st["id"], 0)
        # Which lock this room will actually open. The same rule the kiosk
        # draws its buttons from (access.door_source), printed here per row
        # because a room with no serial quietly opening the `.env` lock is
        # the one thing about the fallback that must not be invisible.
        st["lock"] = access.door_source(st["lock_serial"], any_own)
    return studios


# ---------------------------------------------------------------- routes
@router.get("/api/studios")
def list_studios(status: str = "active"):
    """
    `status="archived"` is the other half of the list, not an overlay — the
    same switch /api/instructors, /api/classes and /api/clients carry.
    """
    repo = data.connect()
    try:
        active = 0 if status == "archived" else 1
        return _counts(repo, repo.find("studios", {"active": active},
                                       sort=[("name", 1), ("id", 1)]))
    finally:
        repo.close()


@router.post("/api/studios")
def create_studio(body: StudioIn):
    repo = data.connect()
    try:
        name = (body.name or "").strip()
        if not name:
            raise HTTPException(400, "Give the room a name.")
        return {"id": repo.insert("studios", {
            "name": name, "notes": body.notes,
            "lock_serial": _serial(body.lock_serial)})}
    finally:
        repo.close()


@router.put("/api/studios/{sid}")
def update_studio(sid: int, body: StudioIn):
    repo = data.connect()
    try:
        name = (body.name or "").strip()
        if not name:
            raise HTTPException(400, "Give the room a name.")
        if not repo.update("studios", sid, {
                "name": name, "notes": body.notes,
                "lock_serial": _serial(body.lock_serial)}):
            raise HTTPException(404, "no such studio")
        return {"ok": True}
    finally:
        repo.close()


@router.post("/api/studios/{sid}/unarchive")
def unarchive_studio(sid: int):
    repo = data.connect()
    try:
        if not repo.update("studios", sid, {"active": 1}):
            raise HTTPException(404, "no such studio")
        return {"ok": True}
    finally:
        repo.close()


@router.delete("/api/studios/{sid}")
def delete_studio(sid: int, hard: bool = False):
    """
    Archive a room, or delete it outright with `?hard=true`.

    **The last active room cannot go.** Every class and session needs one
    and the forms have nothing to offer without it, so an academy with no
    active studio cannot schedule anything — a state no screen could get
    itself out of.

    Archiving a room that classes and sessions still name is allowed, and
    says how many: the rows keep pointing at it, so the timetable is
    unchanged and `slot_conflict()` still holds that room's slots. It simply
    stops being offered when scheduling. A hard delete is refused while
    anything points at it, which is the deletion policy this app follows
    everywhere — a session in a room that no longer exists is a session
    nobody can explain.
    """
    repo = data.connect()
    try:
        studio = repo.get("studios", sid)
        if not studio:
            raise HTTPException(404, "no such studio")
        named = (repo.count("classes", {"studio_id": sid})
                 + repo.count("sessions", {"studio_id": sid}))
        if hard:
            if named:
                raise HTTPException(
                    400, f"{studio['name']} is still named by {named} class(es) "
                         f"and session(s) — archive it instead")
            repo.delete("studios", sid)
            return {"ok": True, "action": "delete"}

        if studio["active"] and repo.count("studios", {"active": 1}) <= 1:
            raise HTTPException(
                400, "This is the only room left — add another before "
                     "archiving this one, or nothing can be scheduled.")
        repo.update("studios", sid, {"active": 0})
        return {"ok": True, "action": "archive", "still_named_by": named}
    finally:
        repo.close()
