"""Home 2: a second Home for trying the coach's talk. Today's /home uses none of this.

For the owner's own account only, checked here as well as on the page. Nothing is
read about anybody and nothing is saved.
"""
from typing import Any, Dict

from fastapi import APIRouter, Body, Depends, HTTPException

from routes.admin import require_admin
from routes.auth import User
from services import home_talk

router = APIRouter(prefix="/home-2", tags=["Home 2"])


@router.get("/talk")
async def get_talk(which: str = "a", user: User = Depends(require_admin)):
    try:
        return {"conversation": home_talk.start(f"practice_{which}")}
    except home_talk.CannotAnswer as exc:
        raise HTTPException(404, str(exc))


@router.post("/talk/answer")
async def post_answer(payload: Dict[str, Any] = Body(...), user: User = Depends(require_admin)):
    try:
        return home_talk.answer(payload)
    except home_talk.CannotAnswer as exc:
        raise HTTPException(409, str(exc))
