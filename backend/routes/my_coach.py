"""My Coach: the classroom (chessguru_tasks/HOME_AND_MY_COACH/scope.md, piece 3).

Behind the page-2 gate until Mohit opens it (coordinator, 14 Dec). It reads
the same answer as Home 3 -- today's activities and Home 2's talk -- under its
own surface name, so coach memory says where a talk was presented. Answers
go through Home 2's endpoint and ticks through Home 3's: one store each.
/home is not touched.
"""
import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from routes.auth import User
from routes.page_two import require_page_two
from services import home_three, player_trait_card

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/my-coach", tags=["My Coach"])

SURFACE = "my_coach"

db = None


def set_db(database):
    global db
    db = database


@router.get("")
async def get_page(request: Request, tz: Optional[str] = None,
                   user: User = Depends(require_page_two)):
    from services import daily_plan as dp

    viewing_as = _viewing_as(request)
    out = await home_three.page(db, {"user_id": user.user_id}, tz,
                                store=not viewing_as, surface=SURFACE)
    # Where the student left today's session (scope piece 4): a refresh, a
    # second device or "Back to My Coach" opens the same step.
    day = (out.get("today") or {}).get("day")
    out["session"] = await dp.session_of(db, user.user_id, day) if day else None
    # K16: one true thing about how they play, or nothing at all. A failure
    # here must never cost the student the rest of their page.
    try:
        out["noticed"] = await player_trait_card.card_for(
            db, user.user_id, surface=SURFACE, store=not viewing_as)
    except Exception:                                          # noqa: BLE001
        logger.exception("trait card failed for %s", user.user_id)
        out["noticed"] = None
    return out


@router.post("/noticed/not-me")
async def post_not_me(request: Request, user: User = Depends(require_page_two)):
    """The student says the card is not them. It goes, and stays gone."""
    if _viewing_as(request):
        raise HTTPException(403, "View-as is read-only.")
    await player_trait_card.not_me(db, user.user_id, surface=SURFACE)
    return {"noticed": None}


@router.post("/session")
async def post_session(request: Request, body: Dict[str, Any] = Body(...),
                       user: User = Depends(require_page_two)):
    """The step the student is on, and a step they finished. Saying the same
    thing twice changes nothing, so a retry is always safe."""
    from services import daily_plan as dp

    if _viewing_as(request):
        raise HTTPException(403, "View-as is read-only.")
    session = await dp.set_session(db, user.user_id, str(body.get("activity") or ""), body.get("tz"),
                                   step=body.get("step") or None, done=body.get("done") or None)
    if session is None:
        raise HTTPException(400, "Unknown step.")
    return {"session": session}


def _viewing_as(request: Request) -> bool:
    return bool(getattr(getattr(request, "state", None), "view_as", None))
