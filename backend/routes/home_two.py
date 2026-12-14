"""Home 2: a second Home, where the coach talks. Today's /home uses none of this.

For the accounts in the page-2 gate only. The talk is the student's own when
his games give one (`services/home_two_student`): one moment out of his newest
game, one question, one reply that teaches. When they do not, it falls back to
a written practice talk about a stranger's games, which says so on the page.

`?which=a|b` always means the practice talks, so their two tabs keep working
where they are shown.
"""
from typing import Any, Dict

from fastapi import APIRouter, Body, Depends, HTTPException, Request

from routes.auth import User
from routes.page_two import require_page_two
from services import coaching_relationship, home_talk, home_two_student

router = APIRouter(prefix="/home-2", tags=["Home 2"])

db = None


def set_db(database):
    global db
    db = database


@router.get("/talk")
async def get_talk(request: Request, which: str = "", user: User = Depends(require_page_two)):
    if not which:
        # View-as reads the same pick and writes nothing into the student's
        # coach memory (GETs are not blocked by admin_view_as, POSTs are).
        mine = await home_two_student.talk(
            db, user.user_id, write=not getattr(request.state, "view_as", None))
        if mine:
            if not getattr(request.state, "view_as", None):   # an admin's look is not history
                await coaching_relationship.home_presented(db, user.user_id, mine)
            return {"conversation": mine}
    try:
        return {"conversation": home_talk.start(f"practice_{which or 'a'}")}
    except home_talk.CannotAnswer as exc:
        raise HTTPException(404, str(exc))


@router.post("/talk/answer")
async def post_answer(payload: Dict[str, Any] = Body(...), user: User = Depends(require_page_two)):
    if home_two_student.is_mine(payload.get("conversation_id")):
        out = await home_two_student.answer(db, user.user_id, payload)
        await coaching_relationship.home_answered(db, user.user_id, payload, out.get("turns") or [])
        return out
    try:
        return home_talk.answer(payload)
    except home_talk.CannotAnswer as exc:
        raise HTTPException(409, str(exc))
