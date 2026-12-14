"""Home 3: Home 1's day and plan with Home 2's conversation (page-2 gate only).

Scope: chessguru_tasks/HOME2_CONV/combined_home_step1.md, approved 14 Dec 2026.
/home is not touched by this route. The coach's message is answered through
Home 2's own endpoint (POST /home-2/talk/answer), so there is one store of
answers.
"""
from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from routes.auth import User
from routes.page_two import require_page_two
from services import home_three

router = APIRouter(prefix="/home-3", tags=["Home 3"])

db = None


def set_db(database):
    global db
    db = database


def _viewing_as(request: Request) -> bool:
    return bool(getattr(getattr(request, "state", None), "view_as", None))


@router.get("")
async def get_page(request: Request, tz: Optional[str] = None,
                   user: User = Depends(require_page_two)):
    return await home_three.page(db, {"user_id": user.user_id}, tz,
                                 store=not _viewing_as(request))


@router.post("/goal")
async def post_goal(request: Request, body: Dict[str, Any] = Body(...),
                    user: User = Depends(require_page_two)):
    if _viewing_as(request):
        raise HTTPException(403, "View-as is read-only.")
    goal = await home_three.set_goal(db, user.user_id, body.get("goal"))
    if goal is None:
        raise HTTPException(400, "Pick a rating between 400 and 3000.")
    return {"goal": goal}


@router.post("/size")
async def post_size(request: Request, body: Dict[str, Any] = Body(...),
                    user: User = Depends(require_page_two)):
    from services import daily_plan as dp

    if _viewing_as(request):
        raise HTTPException(403, "View-as is read-only.")
    if not await dp.set_size(db, user.user_id, str(body.get("size") or ""), body.get("tz")):
        raise HTTPException(400, "Unknown size.")
    return {"ok": True}


@router.post("/tick")
async def post_tick(request: Request, body: Dict[str, Any] = Body(...),
                    user: User = Depends(require_page_two)):
    """A task that is done by opening it. Puzzles and games tick from proof."""
    from services import daily_plan as dp

    if _viewing_as(request):
        raise HTTPException(403, "View-as is read-only.")
    if not await dp.tick(db, user.user_id, str(body.get("task_id") or ""), body.get("tz")):
        raise HTTPException(400, "Unknown task.")
    return {"ok": True}
