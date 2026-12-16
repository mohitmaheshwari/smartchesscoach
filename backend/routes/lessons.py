"""Lessons built for one idea each (Milestone 6). First: Checks first.

Open to every signed-in student: no flag, no role gate (Mohit, 9 Dec:
everything open to all students). Nothing here is live before review.
"""

from __future__ import annotations

from typing import List

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from routes.auth import User, get_current_user
from services import checks_first_lesson as cf

router = APIRouter(prefix="/lessons", tags=["Lessons"])

db = None


def set_db(database):
    global db
    db = database


class TapsIn(BaseModel):
    position_id: str = Field(..., max_length=20)
    taps: List[str] = Field(default_factory=list, max_length=40)


class AnswerIn(TapsIn):
    move: str = Field(..., max_length=5)
    hint_shown: bool = False


class HintIn(BaseModel):
    position_id: str = Field(..., max_length=20)


def _position(position_id: str):
    pos = cf.position(position_id)
    if pos is None:
        raise HTTPException(status_code=404, detail="Position not found")
    return pos


@router.get("/checks-first")
async def checks_first(user: User = Depends(get_current_user)):
    return cf.lesson_view()


@router.post("/checks-first/hint")
async def checks_first_hint(body: HintIn, user: User = Depends(get_current_user)):
    return {"hint": cf.hint(_position(body.position_id))}


@router.post("/checks-first/taps")
async def checks_first_taps(body: TapsIn, user: User = Depends(get_current_user)):
    """Step 1 graded. Nothing is kept: the answer is kept once, with the move."""
    pos = _position(body.position_id)
    result = cf.grade_taps(pos["fen"], body.taps)
    return {**result, "words": cf.tap_words(result)}


@router.post("/checks-first/answer")
async def checks_first_answer(body: AnswerIn, user: User = Depends(get_current_user)):
    result = await cf.answer(db, user.user_id, body.position_id, taps=body.taps, move=body.move,
                             hint_shown=body.hint_shown)
    if result is None:
        raise HTTPException(status_code=404, detail="Position not found")
    return result
