"""The Home dashboard (chessguru_tasks/HOME_AND_MY_COACH/scope.md, piece 5).

Behind the page-2 gate until Mohit opens it. A new route beside /home, which
is not touched or re-pointed without Mohit's own OK. Size, goal and ticks
go through Home 3's endpoints: one store each.
"""
from typing import Optional

from fastapi import APIRouter, Depends, Request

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
