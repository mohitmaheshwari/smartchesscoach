"""Progress 2: a second Progress page, for the accounts in the page-2 gate.

Today's /progress and GET /api/player/progress/student are untouched by this
file. Both endpoints here depend on `require_page_two`, which answers 404 for
everyone else, so an account outside the gate does not learn the page exists.
"""
import logging
from typing import Any, Dict

from fastapi import APIRouter, Body, Depends, HTTPException

from routes.auth import User
from routes.page_two import require_page_two
from services import progress_two

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/progress-2", tags=["Progress 2"])

db = None


def set_db(database):
    global db
    db = database


@router.get("/story")
async def get_story(user: User = Depends(require_page_two)):
    """The coach's story of this student, or `{"story": null}` when their own
    games do not give one yet -- the page then shows a marked example."""
    try:
        story = await progress_two.story(db, user.user_id)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("progress-2: no story for %s (%s)", user.user_id, str(exc)[:200])
        story = None
    # The example, rather than an empty page, when their own games do not give
    # one yet. It says whose games it is about.
    return {"story": story or progress_two.sample_story()}


@router.post("/said")
async def post_said(payload: Dict[str, Any] = Body(...), user: User = Depends(require_page_two)):
    """What the student typed at the end of their story, in their own words."""
    # The move the question was about, so his words are read on that board.
    one = None
    if payload.get("game_id") and payload.get("ply") is not None:
        try:
            one = await progress_two.moment_for(db, user.user_id, payload["game_id"], payload["ply"])
        except Exception as exc:                               # noqa: BLE001
            logger.warning("progress-2: moment unread (%s)", str(exc)[:160])
    try:
        return await progress_two.save_said(
            db, user.user_id,
            str(payload.get("question_id") or "progress_2"),
            str(payload.get("question") or ""),
            str(payload.get("said") or ""),
            one=one,
        )
    except ValueError:
        raise HTTPException(400, "There was nothing to save.")
