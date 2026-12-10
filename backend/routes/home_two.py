"""Home 2: a second Home for trying the coach's talk. Today's /home uses none of this.

For one account only: the same gate as the other second pages. Nothing is read about
anybody and nothing is saved.
"""
from typing import Any, Dict

from fastapi import APIRouter, Body, Depends, HTTPException

from routes.auth import User
from routes.page_two import require_page_two
from services import home_talk

router = APIRouter(prefix="/home-2", tags=["Home 2"])


@router.get("/talk")
async def get_talk(which: str = "a", user: User = Depends(require_page_two)):
    try:
        return {"conversation": home_talk.start(f"practice_{which}")}
    except home_talk.CannotAnswer as exc:
        raise HTTPException(404, str(exc))


@router.post("/talk/answer")
async def post_answer(payload: Dict[str, Any] = Body(...), user: User = Depends(require_page_two)):
    try:
        return home_talk.answer(payload)
    except home_talk.CannotAnswer as exc:
        raise HTTPException(409, str(exc))
