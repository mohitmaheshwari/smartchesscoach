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

from routes.auth import User, get_current_user
from routes.page_two import require_page_two
from services import coaching_relationship, home_talk, home_two_student

router = APIRouter(prefix="/home-2", tags=["Home 2"])

db = None


def set_db(database):
    global db
    db = database


@router.get("/talk")
async def get_talk(request: Request, which: str = "", tz: str = "",
                   user: User = Depends(require_page_two)):
    if not which:
        # View-as reads the same pick and writes nothing into the student's
        # coach memory (GETs are not blocked by admin_view_as, POSTs are).
        store = not getattr(request.state, "view_as", None)
        mine = await home_two_student.talk(db, user.user_id, write=store,
                                           with_day=True, tz=tz or None)
        if mine and mine.get("day") and not mine.get("turns"):
            # No move to talk about: the same line Home 3 says, naming today's
            # step, with its button (this page has no day card of its own).
            mine = await _day_line(user.user_id, mine, tz or None, store)
        if mine:
            if not getattr(request.state, "view_as", None):   # an admin's look is not history
                await coaching_relationship.home_presented(db, user.user_id, mine)
            return {"conversation": mine, "view_as": not store}
    try:
        return {"conversation": home_talk.start(f"practice_{which or 'a'}")}
    except home_talk.CannotAnswer as exc:
        raise HTTPException(404, str(exc))


async def _day_line(user_id: str, pick: Dict[str, Any], tz: Any, store: bool) -> Any:
    from routes.home import coach_file_for
    from services import home_three

    file = await coach_file_for(user_id)
    today = await home_three.day(db, user_id, tz, file, has_talk=False, store=store)
    return home_two_student.day_talk(pick, today.get("activities") or [])


@router.post("/talk/answer")
async def post_answer(payload: Dict[str, Any] = Body(...), user: User = Depends(require_page_two)):
    if home_two_student.is_mine(payload.get("conversation_id")):
        out = await home_two_student.answer(db, user.user_id, payload)
        # Home 3 answers through this same endpoint and says so.
        changed = await coaching_relationship.home_answered(db, user.user_id, payload,
                                                            out.get("turns") or [],
                                                            surface=payload.get("surface"))
        # What his answer changed in his practice, said to him (22 Dec).
        return {**out, "turns": home_two_student.with_method_line(out.get("turns") or [], changed)}
    try:
        return home_talk.answer(payload)
    except home_talk.CannotAnswer as exc:
        raise HTTPException(409, str(exc))


# ---------------------------------------------------------------------------
# Ask your coach on Home 1 (ASK_YOUR_COACH_HOME1_scope.md, point 5, signed 17
# Dec): the same move talk, open to every student. Home 2's page stays gated
# (/talk above). Coach memory's events are written under surface home_chat,
# and his typed words are not kept: only their reading.
# ---------------------------------------------------------------------------

@router.get("/move-talk")
async def get_move_talk(request: Request, tz: str = "", peek: bool = False,
                        user: User = Depends(get_current_user)):
    """The move question Home 2's talk picks for him, or None.

    `peek`: only whether there is one, so the box can offer it; writes
    nothing. Without it the pick is recorded and the talk counts as shown."""
    store = not peek and not getattr(request.state, "view_as", None)
    mine = await home_two_student.talk(db, user.user_id, write=store, with_day=False,
                                       tz=tz or None)
    if not mine or not mine.get("turns") or not home_two_student.is_mine(mine.get("id")):
        return {"conversation": None}
    if store:
        await coaching_relationship.home_presented(db, user.user_id, mine,
                                                   surface=coaching_relationship.HOME_CHAT)
    return {"conversation": mine}


@router.post("/move-talk/answer")
async def post_move_talk_answer(payload: Dict[str, Any] = Body(...),
                                user: User = Depends(get_current_user)):
    if not home_two_student.is_mine(payload.get("conversation_id")):
        raise HTTPException(409, "not a talk about one of your moves")
    out = await home_two_student.answer(db, user.user_id, payload, keep_words=False)
    changed = await coaching_relationship.home_answered(db, user.user_id, payload,
                                                        out.get("turns") or [],
                                                        surface=coaching_relationship.HOME_CHAT)
    return {**out, "turns": home_two_student.with_method_line(out.get("turns") or [], changed)}
