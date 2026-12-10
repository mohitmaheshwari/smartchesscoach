"""Coaching conversation routes — the Game Review coach, flag-gated.

2026-12-08, docs/coaching_conversations_scope.md.

    GET  /api/coach/conversation/{game_id}/moments   which moves are worth a word
    POST /api/coach/conversation/open                what the coach does at one
    POST /api/coach/conversation/demonstrate         validate a line he plays out
    POST /api/coach/conversation/reply               answer what he said

Every endpoint is behind `coaching_conversation_enabled` (env master switch AND a
per-user flag) and every one of them degrades to "nothing to say" rather than to an
error, because ordinary Game Review must keep working when the engine is missing,
the model is down or the flag is off.

`/moments` is deliberately cheap: it reads the stored analysis and runs no engine
and no model, so the review page can ask for it immediately. The engine and the
model only run on `/open`, for the one moment the page asks about.

Both model-calling endpoints label their spend with `usage_context`. Asked on
2026-12-09 what this surface costs per reviewed game, the answer could not be
measured: `llm_usage` holds 131,575 rows, and every call this file makes had
landed in the shared `unattributed` bucket with no user and no game on it --
104 rows mixing this surface with every other API-process caller, one of them
with 1,458 output tokens, which no coaching act produces. The ceiling could be
reasoned about from the constants, but the bill could not be read off the data.
Labelling it here is the whole fix: the worker has done this for captions since
the start, which is why that surface's $8.04 over 47 days IS answerable.
"""
from __future__ import annotations

import asyncio
import logging
import os
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from llm_service import usage_context
from routes.auth import User, get_current_user
from services.coaching_conversation import StudentReply
from services.coaching_conversation_runtime import (
    DEFAULT_MODEL,
    continue_conversation,
    legal_demonstration_moves,
    open_conversation,
    select_moments,
    warm_moments,
)
from services.game_review_contracts import coaching_conversation_enabled

logger = logging.getLogger(__name__)

# Preparing a review's candidate evidence when the page opens takes the
# engine's search off the student's first interaction. Switchable because it
# spends CPU on positions he may never visit -- at most four a review, and
# only for an account the pilot flag is on for.
WARM_ON_OPEN = os.environ.get("COACHING_CONVERSATION_WARM", "1") != "0"
_warming: set = set()

router = APIRouter(prefix="/coach/conversation", tags=["Coaching conversation"])

db = None


def set_db(database):
    global db
    db = database


SILENT = {"available": False, "act": {"kind": "silent"}}

# The stored analysis is 301 KB a document, so every read here is projected.
_ANALYSIS_PROJECTION = {
    "_id": 0,
    "game_id": 1,
    "stockfish_analysis.move_evaluations.move": 1,
    "stockfish_analysis.move_evaluations.move_number": 1,
    "stockfish_analysis.move_evaluations.cp_loss": 1,
    "stockfish_analysis.move_evaluations.evaluation": 1,
    "stockfish_analysis.move_evaluations.is_opponent_move": 1,
    "stockfish_analysis.move_evaluations.is_best": 1,
    "stockfish_analysis.move_evaluations.is_critical": 1,
    "stockfish_analysis.move_evaluations.fen_before": 1,
    "stockfish_analysis.move_evaluations.best_move": 1,
    "stockfish_analysis.move_evaluations.eval_before": 1,
    "stockfish_analysis.move_evaluations.threat": 1,
    "stockfish_analysis.move_evaluations.mate_info": 1,
    "stockfish_analysis.move_evaluations.time_spent_seconds": 1,
    "stockfish_analysis.move_evaluations.human_policy_top_san": 1,
    "stockfish_analysis.move_evaluations.human_policy_top_pct": 1,
    "stockfish_analysis.move_evaluations.human_policy_top_cp_loss": 1,
}


async def _enabled_for(user: User) -> bool:
    if db is None:
        return False
    try:
        user_doc = await db.users.find_one(
            {"user_id": user.user_id}, {"_id": 0, "feature_flags": 1})
    except Exception:                                      # noqa: BLE001
        user_doc = None
    return coaching_conversation_enabled(user_doc)


async def _moments_for(user: User, game_id: str) -> List[Dict[str, Any]]:
    game = await db.games.find_one(
        {"game_id": game_id, "user_id": user.user_id},
        {"_id": 0, "game_id": 1, "user_color": 1})
    if not game:
        raise HTTPException(status_code=404, detail="game not found")
    analysis = await db.game_analyses.find_one(
        {"game_id": game_id}, _ANALYSIS_PROJECTION)
    if not analysis:
        return []
    # eval_before is white-relative, so the colour is not optional: without it
    # "he was winning" is backwards for every black game.
    colour = str(game.get("user_color") or "").strip().lower()
    user_is_white = True if colour == "white" else (False if colour == "black" else None)
    # What he is working on, so a good move that is an instance of it can
    # become a moment too. A coach that only ever stops at mistakes teaches a
    # student that attention is something you get for getting things wrong.
    objective_kind: Optional[str] = None
    try:
        from services.player_coach_file import read_student

        objective_kind = ((await read_student(db, user.user_id))
                          .get("habit") or {}).get("kind")
    except Exception:                                      # noqa: BLE001
        objective_kind = None
    return select_moments(analysis, user_is_white=user_is_white,
                          objective_kind=objective_kind)


class OpenRequest(BaseModel):
    game_id: str
    move_number: int
    model: Optional[str] = None


class DemonstrateRequest(BaseModel):
    fen_before: str
    moves: List[str] = Field(default_factory=list)


class ReplyRequest(BaseModel):
    game_id: str
    move_number: int
    asked: Dict[str, Any] = Field(default_factory=dict)
    text: str = ""
    moves_played: List[str] = Field(default_factory=list)
    option_chosen: str = ""
    skipped: bool = False
    student_disagreed: bool = False
    reflection_id: Optional[str] = None
    model: Optional[str] = None


@router.get("/{game_id}/moments")
async def conversation_moments(game_id: str, user: User = Depends(get_current_user)):
    """Which decisions in this game are worth a coach's attention. No engine, no model."""
    if not await _enabled_for(user):
        return {"enabled": False, "moments": []}
    try:
        moments = await _moments_for(user, game_id)
    except HTTPException:
        raise
    except Exception as exc:                               # noqa: BLE001
        logger.warning("conversation moments failed for %s: %s", game_id, exc)
        return {"enabled": True, "moments": [], "reason": "analysis unavailable"}

    # Prepare the candidate evidence for this review in the background while the
    # student reads the page, so landing on a moment does not cost him the
    # engine's search. Fire-and-forget on purpose: this response must not wait,
    # and a failure to warm only means the first interaction pays as before.
    if moments and WARM_ON_OPEN:
        task = asyncio.create_task(warm_moments(moments))
        _warming.add(task)                   # keep a reference, else GC may kill it
        task.add_done_callback(_warming.discard)

    return {
        "enabled": True,
        "model": DEFAULT_MODEL,
        "moments": [{"move_number": m["move_number"],
                     "played_san": m["played_san"],
                     "reason": m["reason"],
                     "interest": m["interest"]} for m in moments],
    }


@router.post("/open")
async def conversation_open(body: OpenRequest, user: User = Depends(get_current_user)):
    """What the coach does at one moment. This is the call that costs something."""
    if not await _enabled_for(user):
        return {"enabled": False, **SILENT}
    try:
        moments = await _moments_for(user, body.game_id)
    except HTTPException:
        raise
    except Exception as exc:                               # noqa: BLE001
        logger.warning("conversation open failed: %s", exc)
        return {"enabled": True, **SILENT, "reason": "analysis unavailable",
                "outcome": "failed"}

    moment = next((m for m in moments
                   if int(m["move_number"]) == int(body.move_number)), None)
    if moment is None:
        return {"enabled": True, **SILENT, "reason": "not a selected moment",
                "outcome": "quiet"}

    try:
        with usage_context(surface="coaching_conversation",
                           user_id=user.user_id, game_id=body.game_id):
            result = await open_conversation(
                db, user_id=user.user_id, game_id=body.game_id, moment=moment,
                model=body.model or DEFAULT_MODEL)
    except Exception as exc:                               # noqa: BLE001
        # Ordinary review must survive anything that happens in here.
        logger.exception("conversation open error: %s", exc)
        return {"enabled": True, **SILENT, "reason": "coach unavailable",
                "outcome": "failed"}
    return {"enabled": True, **result}


@router.post("/demonstrate")
async def conversation_demonstrate(
    body: DemonstrateRequest, user: User = Depends(get_current_user)
):
    """Check a line the student is playing out. The engine does NOT reply.

    §3: while he is showing what he intended, both sides of the line are his. If
    we answered for the opponent we would overwrite the one thing we are trying
    to learn, which is what reply he was expecting.
    """
    if not await _enabled_for(user):
        return {"enabled": False, "ok": False}
    try:
        return {"enabled": True,
                **legal_demonstration_moves(body.fen_before, body.moves)}
    except Exception as exc:                               # noqa: BLE001
        logger.warning("demonstration check failed: %s", exc)
        raise HTTPException(status_code=400, detail="position could not be read")


@router.post("/reply")
async def conversation_reply(body: ReplyRequest, user: User = Depends(get_current_user)):
    """Answer what the student said, and keep what he said."""
    if not await _enabled_for(user):
        return {"enabled": False, **SILENT}
    try:
        moments = await _moments_for(user, body.game_id)
    except HTTPException:
        raise
    except Exception as exc:                               # noqa: BLE001
        logger.warning("conversation reply failed: %s", exc)
        return {"enabled": True, **SILENT, "reason": "analysis unavailable"}

    moment = next((m for m in moments
                   if int(m["move_number"]) == int(body.move_number)), None)
    if moment is None:
        return {"enabled": True, **SILENT, "reason": "not a selected moment"}

    reply = StudentReply(
        text=body.text.strip(),
        moves_played=tuple(body.moves_played),
        option_chosen=body.option_chosen.strip(),
        skipped=bool(body.skipped),
    )
    try:
        with usage_context(surface="coaching_conversation",
                           user_id=user.user_id, game_id=body.game_id):
            result = await continue_conversation(
                db, user_id=user.user_id, game_id=body.game_id, moment=moment,
                asked=body.asked, reply=reply,
                student_disagreed=bool(body.student_disagreed),
                reflection_id=body.reflection_id,
                model=body.model or DEFAULT_MODEL)
    except Exception as exc:                               # noqa: BLE001
        logger.exception("conversation reply error: %s", exc)
        return {"enabled": True, **SILENT, "reason": "coach unavailable"}
    return {"enabled": True, **result}
