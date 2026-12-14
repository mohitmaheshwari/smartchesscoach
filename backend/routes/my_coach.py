"""My Coach: the classroom (chessguru_tasks/HOME_AND_MY_COACH/scope.md, piece 3).

Behind the page-2 gate until Mohit opens it (coordinator, 14 Dec). It reads
the same answer as Home 3 -- today's activities and Home 2's talk -- under its
own surface name, so coach memory says where a talk was presented. Answers
go through Home 2's endpoint and ticks through Home 3's: one store each.
/home is not touched.
"""
from typing import Optional

from fastapi import APIRouter, Depends, Request

from routes.auth import User
from routes.page_two import require_page_two
from services import home_three

router = APIRouter(prefix="/my-coach", tags=["My Coach"])

SURFACE = "my_coach"

db = None


def set_db(database):
    global db
    db = database


@router.get("")
async def get_page(request: Request, tz: Optional[str] = None,
                   user: User = Depends(require_page_two)):
    viewing_as = bool(getattr(getattr(request, "state", None), "view_as", None))
    return await home_three.page(db, {"user_id": user.user_id}, tz,
                                 store=not viewing_as, surface=SURFACE)
