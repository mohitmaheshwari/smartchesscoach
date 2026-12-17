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


def _drill_url(idea_id: str) -> str:
    """The day card's own theme drill for the same idea: where a lesson with
    no positions sends the student, so it is never a dead end."""
    from services.daily_plan import theme_drill_url

    return theme_drill_url(idea_id.split(":", 1)[-1])


def _not_ready() -> HTTPException:
    return HTTPException(status_code=503, detail={"code": "lesson_not_ready", "message": cf.NOT_READY,
                                                  "drill_url": _drill_url(cf.IDEA_ID)})


def _position(position_id: str):
    try:
        pos = cf.position(position_id)
    except cf.LessonNotReady:
        raise _not_ready()
    if pos is None:
        raise HTTPException(status_code=404, detail="Position not found")
    return pos


@router.get("/checks-first")
async def checks_first(user: User = Depends(get_current_user)):
    try:
        return cf.lesson_view()
    except cf.LessonNotReady:
        raise _not_ready()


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
    try:
        result = await cf.answer(db, user.user_id, body.position_id, taps=body.taps, move=body.move,
                                 hint_shown=body.hint_shown)
    except cf.LessonNotReady:
        raise _not_ready()
    if result is None:
        raise HTTPException(status_code=404, detail="Position not found")
    return result


# --------------------------------------------------------------------------
# The defensive move (Milestone 8B): a lesson for strong students, built from
# their own games (services/defensive_move_lesson.py).
# --------------------------------------------------------------------------
import asyncio  # noqa: E402

from services import defensive_move_lesson as dm  # noqa: E402

DM_PHASES = dm.PHASES


class DmTokenIn(BaseModel):
    token: str = Field(..., max_length=4000)


class DmHintIn(DmTokenIn):
    level: int = Field(1, ge=1, le=2)


class DmShowIn(DmTokenIn):
    square: str = Field(..., max_length=2)


class DmAnswerIn(DmTokenIn):
    move: str = Field(..., max_length=5)
    hint_shown: bool = False


def _dm_item(token: str):
    item = dm.read_item(token)
    if item is None:
        raise HTTPException(status_code=400, detail="Unknown position")
    return item


@router.get("/defensive-move")
async def defensive_move(user: User = Depends(get_current_user)):
    """The lesson's opening: the idea, why it is for him (his own games), the
    routine, and where he stands now."""
    counts = await dm.threat_counts(db, user.user_id)
    words = dict(dm.WORDS)
    return {
        "idea_id": dm.IDEA_ID,
        "title": words["title"],
        "idea": words["idea"],
        "why_you": words["why_you"].format(**counts) if counts["n"] else None,
        "routine": words["routine"],
        "counts": counts,
        # When none of his positions pass the engine, the page sends him here.
        "drill_url": _drill_url(dm.IDEA_ID),
        **await dm.state_and_next(db, user.user_id, missed_in_games=counts["n"] > 0),
    }


@router.get("/defensive-move/items")
async def defensive_move_items(phase: str, n: int = 1, exclude: str = "",
                               user: User = Depends(get_current_user)):
    """`n` positions from his own games for one part of the lesson. Positions
    he answered before, or listed in `exclude`, are never given again."""
    if phase not in DM_PHASES:
        raise HTTPException(status_code=400, detail="Unknown phase")
    n = max(1, min(int(n), 4))
    rows = await dm.candidates(db, user.user_id)
    skip = set(dm.answered_ids(await dm.topic_doc(db, user.user_id))) | {x for x in exclude.split(",") if x}

    def work():
        eng = dm.open_engine()
        try:
            return dm.pick_items(rows, phase, n, skip, eng)
        finally:
            eng.quit()

    items = await asyncio.to_thread(work)
    if phase == "show":
        for it in items:
            it["show"] = dm.show_step(dm.read_item(it["token"]))
            for secret in ("target", "right", "game", "best", "arrows"):
                it["show"].pop(secret, None)
    return {"phase": phase, "items": items, "short": len(items) < n}


@router.post("/defensive-move/hint")
async def defensive_move_hint(body: DmHintIn, user: User = Depends(get_current_user)):
    return dm.hint(_dm_item(body.token), body.level)


@router.post("/defensive-move/show")
async def defensive_move_show(body: DmShowIn, user: User = Depends(get_current_user)):
    """The tap on the attacked piece, in the worked game step. Kept as an
    answer with the idea named (help)."""
    from services import answer_memory as am

    item = _dm_item(body.token)
    step = dm.show_step(item)
    correct = body.square.lower() == item["square"]
    await am.record_answer(db, user.user_id, dm.TOPIC_KEY, item_id=f"{item['id']}:threat", correct=correct,
                           help_state="idea_named", surface=dm.SURFACE, ref_kind=dm.REF_KIND)
    return {"correct": correct, "text": step["right"] if correct else step["wrong"],
            **({"game": step["game"], "best": step["best"], "arrows": step["arrows"],
                "best_uci": item["best"], "game_uci": item["game"], "reply_uci": item["reply"]} if correct else {})}


@router.post("/defensive-move/answer")
async def defensive_move_answer(body: DmAnswerIn, user: User = Depends(get_current_user)):
    """One answer: graded on the engine's accept set, kept in coach memory with
    honest help, then his state and next activity read again."""
    from services import answer_memory as am

    item = _dm_item(body.token)
    result = dm.grade(item, body.move)
    if not result.get("legal"):
        raise HTTPException(status_code=400, detail="Illegal move")
    help_state = dm.help_state(item["phase"], body.hint_shown)
    written = await am.record_answer(db, user.user_id, dm.TOPIC_KEY, item_id=item["id"],
                                     correct=result["correct"], help_state=help_state,
                                     surface=dm.SURFACE, ref_kind=dm.REF_KIND)
    counts = await dm.threat_counts(db, user.user_id)
    return {**result, "help": help_state, "answer_code": am.evidence_level(result["correct"], help_state),
            "events": written, **await dm.state_and_next(db, user.user_id, missed_in_games=counts["n"] > 0)}


# --------------------------------------------------------------------------
# Rook endings: is it the clock, or the ending? (Step 9D, teaching that
# investigates.) Three positions with no clock; the verdict and the next
# step are read back from his answers in coach memory.
# --------------------------------------------------------------------------
from services import rook_ending_check as rec  # noqa: E402


class RecAnswerIn(BaseModel):
    token: str = Field(..., max_length=4000)
    move: str = Field(..., max_length=5)


@router.get("/rook-endings-check")
async def rook_endings_check(user: User = Depends(get_current_user)):
    """Why the coach is asking, the positions he has not answered, and the
    verdict so far (with the next step once there is one)."""
    try:
        rec.theory_items()
    except (OSError, ValueError, KeyError):
        raise HTTPException(status_code=503, detail={"code": "lesson_not_ready", "message": cf.NOT_READY})
    doc = await rec.topic_doc(db, user.user_id)
    return {"title": rec.WORDS["title"], "suspicion": await rec.suspicion(db, user.user_id),
            "how": rec.WORDS["how"].format(total=len(rec.ORDER)), "total": len(rec.ORDER),
            "items": await rec.items_for(db, user.user_id, doc), **await rec.state(db, user.user_id, doc)}


@router.post("/rook-endings-check/answer")
async def rook_endings_check_answer(body: RecAnswerIn, user: User = Depends(get_current_user)):
    """One answer, graded on the stored list of moves that keep the result,
    kept in coach memory with no help (the page names no idea). 9C's vote
    hook inside record_answer moves the objective; state reads it back."""
    item = rec.read_item(body.token)
    if item is None:
        raise HTTPException(status_code=400, detail="Unknown position")
    result = rec.grade(item, body.move)
    if not result.get("legal"):
        raise HTTPException(status_code=400, detail="Illegal move")
    written = await rec.record(db, user.user_id, item, result["correct"])
    return {**result, "events": written, **await rec.state(db, user.user_id)}
