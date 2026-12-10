"""Home: what the coach says, and the student's answers on Home's own board.

The contract is docs/home_contract.md. Open to every signed-in student. An
admin looking at somebody else's account reads and never writes: the POSTs are
refused before they get here (services/admin_view_as.py).
"""
from typing import Any, Dict

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from routes.auth import User, get_current_user
from services import home_coach, home_lesson, home_talk
from services.home_moment import CannotAnswer

router = APIRouter(tags=["Home"])

db = None


def set_db(database):
    global db
    db = database


async def _me(user: User) -> Dict[str, Any]:
    got = await db.users.find_one({"user_id": user.user_id}, {"_id": 0, "self_assessed_level": 1}) or {}
    return {"user_id": user.user_id, "self_assessed_level": got.get("self_assessed_level")}


@router.get("/home/coach")
async def get_home(request: Request, user: User = Depends(get_current_user)):
    viewing = getattr(getattr(request, "state", None), "view_as", None)
    page = await home_coach.for_page(db, user.user_id, may_write=not viewing)
    talk = home_talk.for_home()
    return {**page, "conversation": talk} if talk else page


@router.post("/home/conversation/answer")
async def post_conversation_answer(payload: Dict[str, Any] = Body(...), user: User = Depends(get_current_user)):
    try:
        return home_talk.answer(payload)
    except home_talk.CannotAnswer as exc:
        raise HTTPException(409, str(exc))


@router.post("/home/coach/opened")
async def post_opened(payload: Dict[str, Any] = Body(default={}), user: User = Depends(get_current_user)):
    await home_coach.opened(db, user.user_id, str(payload.get("id") or ""))
    return {"ok": True}


@router.post("/home/position/answer")
async def post_position_answer(payload: Dict[str, Any] = Body(...), user: User = Depends(get_current_user)):
    try:
        return await home_coach.answer_position(db, user.user_id, payload)
    except CannotAnswer as exc:
        raise HTTPException(409, str(exc))


@router.post("/home/position/hint")
async def post_position_hint(payload: Dict[str, Any] = Body(...), user: User = Depends(get_current_user)):
    try:
        return {"hint": await home_coach.position_hint(db, user.user_id, str(payload.get("position_id") or ""))}
    except CannotAnswer as exc:
        raise HTTPException(409, str(exc))


# The beginner's lessons. Whose they are comes from the login and nothing else.
@router.post("/home/lesson/start")
async def lesson_start(user: User = Depends(get_current_user)):
    return await home_lesson.start(db, await _me(user))


@router.post("/home/lesson/answer")
async def lesson_answer(payload: Dict[str, Any] = Body(...), user: User = Depends(get_current_user)):
    return await home_lesson.answer(db, await _me(user), payload)


@router.post("/home/lesson/next")
async def lesson_next(payload: Dict[str, Any] = Body(...), user: User = Depends(get_current_user)):
    return await home_lesson.next_item(db, await _me(user), payload)


@router.post("/home/lesson/retry")
async def lesson_retry(payload: Dict[str, Any] = Body(...), user: User = Depends(get_current_user)):
    return await home_lesson.retry(db, await _me(user), payload)
