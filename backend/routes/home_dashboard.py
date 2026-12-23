"""The Home dashboard (chessguru_tasks/HOME_AND_MY_COACH/scope.md, piece 5).

Behind the page-2 gate until Mohit opens it. A new route beside /home, which
is not touched or re-pointed without Mohit's own OK. Size, goal and ticks
go through Home 3's endpoints: one store each.
"""
import asyncio
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel

from routes.auth import User
from routes.page_two import require_page_two
from services import home_dashboard

router = APIRouter(prefix="/home-dashboard", tags=["Home dashboard"])

db = None


def set_db(database):
    global db
    db = database


@router.get("")
async def get_page(request: Request, tz: Optional[str] = None,
                   user: User = Depends(require_page_two)):
    viewing_as = bool(getattr(getattr(request, "state", None), "view_as", None))
    return await home_dashboard.page(db, {"user_id": user.user_id}, tz, store=not viewing_as)


class ReadingMove(BaseModel):
    san: str
    # 2: the second try, after the coach's hint.
    attempt: int = 1
    # A habit lesson: the one question his thinking must answer, in his words.
    question: Optional[str] = None


@router.post("/reading/answer")
async def reading_answer(body: ReadingMove, request: Request,
                         user: User = Depends(require_page_two)):
    """His move at the reading's teaching moment: the engine judges it (no
    model), the reading's own lines answer it. 404 when the switch is off for
    him or there is no reading. View-as keeps nothing."""
    viewing_as = bool(getattr(getattr(request, "state", None), "view_as", None))
    try:
        out = await home_dashboard.answer_reading(db, user.user_id, body.san,
                                                  max(1, min(int(body.attempt), 2)),
                                                  store=not viewing_as,
                                                  question=(body.question or "")[:200] or None)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except asyncio.TimeoutError as exc:
        raise HTTPException(status_code=504, detail="The coach took too long to read this move") from exc
    if out is None:
        raise HTTPException(status_code=404, detail="No reading")
    return out
