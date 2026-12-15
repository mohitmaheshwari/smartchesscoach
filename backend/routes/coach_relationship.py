"""The coach's memory of the student: one read and one write.

  GET  /api/coach/next-conversation  what to talk about next, why, and the
                                     topic's history (services/coaching_relationship)
  GET  /api/coach/week               what carries over into this week, and the
                                     week's balance (master §33); reads only
  POST /api/coach/topic-event        what the page alone can know: the talk was on
                                     screen, the student skipped, postponed or
                                     dismissed it, or a curriculum learning step

Every other event is written on the server, where the thing happened, so a
page cannot record something that did not occur. Open to every signed-in
student: no admin or per-user gate.
"""
from typing import Any, Dict

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from routes.auth import User, get_current_user
from services import coaching_relationship as cr

router = APIRouter(prefix="/coach", tags=["Coach memory"])

db = None


def set_db(database):
    global db
    db = database


def viewing_as(request: Request) -> bool:
    """An admin looking at a student's account (routes/auth.py sets it). The
    look must not become the student's history; view-as already refuses
    every POST, so only reads need this."""
    return bool(getattr(getattr(request, "state", None), "view_as", None))


@router.get("/next-conversation")
async def get_next_conversation(request: Request, tz: str = "",
                                user: User = Depends(get_current_user)):
    return await cr.next_conversation(db, user.user_id, tz_name=tz or None,
                                      write=not viewing_as(request))


@router.get("/week")
async def get_week(user: User = Depends(get_current_user)):
    """What this week carries over and its balance (master §33). Reads only,
    so view-as needs no guard."""
    return await cr.week(db, user.user_id)


@router.post("/topic-event")
async def post_topic_event(payload: Dict[str, Any] = Body(...),
                           user: User = Depends(get_current_user)):
    topic_key = payload.get("topic_key")
    event_type = str(payload.get("type") or "")
    if not cr.valid_topic(topic_key):
        raise HTTPException(422, "topic_key is not a topic")
    if event_type not in cr.CLIENT_EVENTS:
        raise HTTPException(422, "this event is written by the server, not the page")
    ref = payload.get("ref")
    concepts = payload.get("concepts")
    try:
        ev = await cr.record_once(
            db, user.user_id, topic_key, event_type, str(payload.get("surface") or "page"),
            ref=ref if isinstance(ref, dict) else None,
            concepts=concepts if isinstance(concepts, list) else None)
    except ValueError as exc:
        raise HTTPException(422, str(exc))
    return {"recorded": ev is not None}
