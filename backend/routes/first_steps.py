"""First Steps for a signed-in student: learn how the pieces move.

A new student who told /welcome "I'm new and want to learn" gets the same
classes an academy child gets from a class link (docs/first_steps_scope.md):
the same content, the same grading in services/first_steps.py, and the same
session rows in `academy_class_sessions`, keyed by the student's own user_id
instead of an academy student_id. No new store: the account sweep
(services/account_deletion.py) removes them with everything else.

Every answer is judged by the rules of chess on the server, never by an LLM
and never in the browser.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException

from routes import academy as ac
from routes.auth import User, get_current_user
from services import academy_service as svc
from services import first_steps as fs

router = APIRouter(prefix="/first-steps", tags=["First Steps"])

# Where a student who is new to chess starts: the first class in the order.
FIRST_LEVEL = 0


async def _sessions(user_id: str) -> List[Dict[str, Any]]:
    return await ac.db[fs.SESSIONS].find(
        {"user_id": user_id, "self_serve": True}, {"_id": 0}).sort("started_at", 1).to_list(500)


def _open(sessions: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    return next((s for s in reversed(sessions) if not s.get("finished_at")), None)


def _overview(sessions: List[Dict[str, Any]]) -> Dict[str, Any]:
    passed = ac._passed(sessions)
    nxt = fs.next_class(FIRST_LEVEL, passed)
    return {
        "classes": [{"id": c["id"], "title": c["title"], "passed": c["id"] in passed,
                     "what": c.get("what") or ""} for c in fs.classes()],
        "next": {"id": nxt["id"], "title": nxt["title"], "what": nxt.get("what") or ""} if nxt else None,
        "all_done": nxt is None,
    }


async def _session_for(user: User, session_id: Any) -> Dict[str, Any]:
    session = await ac.db[fs.SESSIONS].find_one(
        {"session_id": session_id, "user_id": user.user_id, "self_serve": True}, {"_id": 0})
    if not session or session.get("finished_at"):
        raise HTTPException(409, "This lesson has ended. Start the next one.")
    return session


@router.get("")
async def first_steps_home(user: User = Depends(get_current_user)):
    sessions = await _sessions(user.user_id)
    open_ = _open(sessions)
    return {**_overview(sessions), "open": ac._session_view(open_) if open_ else None}


@router.post("/start")
async def first_steps_start(payload: Dict[str, Any] = Body(default={}),
                            user: User = Depends(get_current_user)):
    """The open lesson if there is one, else the next class not yet passed."""
    sessions = await _sessions(user.user_id)
    open_ = _open(sessions)
    if open_:
        return ac._session_view(open_)
    passed = ac._passed(sessions)
    cls = fs.next_class(FIRST_LEVEL, passed)
    if cls is None:
        raise HTTPException(409, "You have done every lesson. Time for real games!")
    refs = [{"owner": cls["id"], "item_id": i["id"], "part": i["part"]}
            for i in cls["items"] if not i.get("recall_only")]
    session = {"session_id": svc.new_id("cls"), "student_id": None, "user_id": user.user_id,
               "self_serve": True, "kind": "class", "class_id": cls["id"], "title": cls["title"],
               "items": refs, "index": 0, "item_state": {}, "mistakes": {}, "stars": 0,
               "started_at": ac._now(), "content_version": fs.load_content().get("schema_version")}
    await ac.db[fs.SESSIONS].insert_one(dict(session))
    return ac._session_view(session)


@router.post("/answer")
async def first_steps_answer(payload: Dict[str, Any] = Body(...),
                             user: User = Depends(get_current_user)):
    session = await _session_for(user, payload.get("session_id"))
    return await ac.answer_on_session(session, payload)


@router.post("/retry")
async def first_steps_retry(payload: Dict[str, Any] = Body(...),
                            user: User = Depends(get_current_user)):
    session = await _session_for(user, payload.get("session_id"))
    return await ac.retry_on_session(session)


@router.post("/next")
async def first_steps_next(payload: Dict[str, Any] = Body(...),
                           user: User = Depends(get_current_user)):
    session = await _session_for(user, payload.get("session_id"))
    moved = await ac.next_on_session(session)
    if moved is not None:
        return moved
    return await _finish(session)


async def _finish(session: Dict[str, Any]) -> Dict[str, Any]:
    """Close the class and say, to the student, what it showed."""
    states = session["item_state"]
    cls = fs.class_by_id(session["class_id"])
    passed = ac.class_passed(session)
    later = [c for c in fs.classes() if c["order"] > cls["order"]]
    nxt = (later[0] if later else None) if passed else cls
    if passed and not later:
        say = f"You now know {cls['learnt']}. That was the last lesson. Real games come next."
    elif passed:
        say = f"You now know {cls['learnt']}. The next lesson starts by checking it has stuck."
    else:
        say = f"The check at the end did not go through yet. Let's do {cls['title'].lower()} once more."
    played = [r for r in session["items"] if r["item_id"] in states]
    summary = {"say": say, "passed": passed, "steps": len(played),
               "first_try": sum(1 for r in played if (states.get(r["item_id"]) or {}).get("clean")),
               "next": nxt["title"] if nxt else None,
               "all_done": passed and not later,
               "rule": cls.get("rule")}
    update = {"finished_at": ac._now(), "index": len(session["items"]), "passed": passed,
              "summary": summary}
    await ac.db[fs.SESSIONS].update_one({"session_id": session["session_id"]}, {"$set": update})
    session.update(update)
    return ac._session_view(session)
