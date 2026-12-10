"""The calm-then-clock test, playable.

Three requests: start a pair, play an arm, read the verdict. The board, the
client-safe payload and the move check are the diagnostic's own
(routes/diagnostic.py) rather than new ones, so a student meets the board they
already know and nothing re-implements move equivalence.

The solution never leaves the server: `_v2_puzzle_payload` strips it.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from routes.auth import User, get_current_user
from services import pressure_test as pt

logger = logging.getLogger(__name__)
router = APIRouter()

db = None


def set_db(database):
    global db
    db = database


class StartRequest(BaseModel):
    # Left optional on purpose. With nothing given, the pair is built from the
    # student's own worst low-clock moment through
    # services/pressure_moments.low_clock_misses, which
    # smartchesscoach-93 owns -- one finder, called here, so the moment is
    # never found two different ways. Passing a concept is for testing a kind
    # deliberately, and for a caller that already has a moment in hand.
    concept: Optional[str] = None
    theme: Optional[str] = None
    tier: str = "mid"


class AttemptRequest(BaseModel):
    pair_id: str
    arm: str
    move_san: str = ""
    ms: Optional[int] = None


#: A pair in flight. Kept in Mongo rather than in memory so the clock arm can
#: be served minutes or days after the calm one, which is the whole design:
#: the two must not feel like one sitting.
PAIRS = "pressure_test_pairs"


@router.post("/pressure-test/start")
async def start_pair(req: StartRequest, user: User = Depends(get_current_user)):
    """Draw two different positions of one kind and serve the calm one."""
    moment = None
    concept, theme = req.concept, req.theme
    if not concept:
        moment = await _own_moment(user.user_id)
        if not moment:
            # No moment means no test. Inventing a kind would ask the student
            # about something they have not got wrong under a clock.
            raise HTTPException(
                status_code=409,
                detail="no low-clock mistake of a kind this test can ask about")
        concept, theme = moment.get("concept"), moment.get("theme")

    try:
        pair = await pt.build_pair(db, user.user_id, concept, req.tier,
                                   source_moment=moment, theme=theme)
    except pt.NoPairAvailable as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    # This student's own hurry, not the average student's.
    pair["clock_seconds"] = await pt.clock_budget_for(db, user.user_id)
    await db[PAIRS].insert_one(dict(pair))
    return {
        "pair_id": pair["pair_id"],
        "concept": pair["concept"],
        "arm": pt.CALM,
        # No clock on this arm, and the client is told so explicitly rather
        # than left to infer it from a missing field.
        "clock_seconds": None,
        "puzzle": _board(pair["items"][pt.CALM]),
    }


async def _own_moment(user_id: str) -> Optional[Dict[str, Any]]:
    """The student's own worst low-clock mistake, from the one finder.

    smartchesscoach-93 owns services/pressure_moments.low_clock_misses
    (branch pressure-moments). Called, never re-implemented: two readers of
    the same clock would eventually disagree about which moment this is, and
    the moment is the evidence the coach quotes back.

    Deliberately tolerant of the module not being merged yet, because the
    explicit-concept path above must keep working either way.
    """
    try:
        from services.pressure_moments import low_clock_misses
    except Exception:                                          # noqa: BLE001
        logger.info("[pressure_test] pressure_moments not available yet")
        return None
    try:
        found = await low_clock_misses(db, user_id, limit=3)
    except Exception:                                          # noqa: BLE001
        logger.warning("[pressure_test] moment finder failed", exc_info=True)
        return None
    moments = (found or {}).get("moments") or []
    for moment in moments:
        # A kind with no pool concept is skipped, as 93's map says: a mistake
        # about the student's own move has no puzzle that asks it.
        if moment.get("concept"):
            return moment
    return None


@router.post("/pressure-test/clock")
async def serve_clock_arm(req: StartRequest, user: User = Depends(get_current_user)):
    """Serve the clock arm of the newest pair that has not had one."""
    pair = await _newest_unfinished(user.user_id, req.concept)
    if not pair:
        raise HTTPException(status_code=404, detail="no pair waiting for its clock arm")
    return {
        "pair_id": pair["pair_id"],
        "concept": pair["concept"],
        "arm": pt.CLOCK,
        "clock_seconds": pair.get("clock_seconds", pt.CLOCK_SECONDS),
        "puzzle": _board(pair["items"][pt.CLOCK]),
    }


@router.post("/pressure-test/attempt")
async def attempt(req: AttemptRequest, user: User = Depends(get_current_user)):
    """Check one arm's move, keep the result and the time, and say where we are.

    The verdict is read back from the store rather than computed from this
    request, so what the student is told and what was kept can never differ.
    """
    if req.arm not in pt.ARMS:
        raise HTTPException(status_code=400, detail="unknown arm")
    pair = await db[PAIRS].find_one(
        {"pair_id": req.pair_id, "user_id": user.user_id}, {"_id": 0})
    if not pair:
        raise HTTPException(status_code=404, detail="unknown pair")

    item = (pair.get("items") or {}).get(req.arm) or {}
    correct = _is_right(item, req.move_san)
    await pt.record_attempt(
        db, user_id=user.user_id, pair_id=req.pair_id, arm=req.arm,
        concept=pair.get("concept", ""), puzzle_id=item.get("puzzle_id"),
        correct=correct, ms=req.ms, clock_seconds=pair.get("clock_seconds"),
    )
    result = await pt.pair_result(db, user.user_id, req.pair_id)
    return {"correct": correct, **result}


@router.get("/pressure-test/result/{pair_id}")
async def result(pair_id: str, user: User = Depends(get_current_user)):
    return await pt.pair_result(db, user.user_id, pair_id)


@router.get("/pressure-test/student")
async def student(concept: Optional[str] = None,
                  user: User = Depends(get_current_user)):
    """Every pair this student has played, and what may be said about them.

    One pair is an observation, not a verdict: `settled` is False until
    several pairs agree, and the coach must say only what it has seen so far
    until then.
    """
    return await pt.student_result(db, user.user_id, concept)


# --- the diagnostic's own board and checking ---------------------------------

def _board(item: Dict[str, Any]) -> Dict[str, Any]:
    from routes.diagnostic import _v2_puzzle_payload

    return _v2_puzzle_payload(item)


def _is_right(item: Dict[str, Any], move_san: str) -> bool:
    """Did they play the pool's answer?

    `diagnostic_pool.moves` holds UCI, not SAN -- verified against prod on
    2026-12-10, where the first entry of a real row is "d1d5". An earlier
    version of this passed moves[0] to the diagnostic's _check_move, which
    parses its argument as SAN: "d1d5" does not parse, so every answer a
    student gave would have been marked wrong. The comparison is UCI to UCI.

    The student's move still arrives as SAN and goes through parse_san, so
    Nbd2 and N1d2 are the same move here as everywhere else.
    """
    import chess

    moves = item.get("moves") or []
    if not moves or not move_san:
        return False
    try:
        board = chess.Board(item.get("fen") or "")
        return board.parse_san(move_san).uci() == moves[0]
    except Exception:                                          # noqa: BLE001
        return False


async def _newest_unfinished(user_id: str, concept: str) -> Optional[Dict[str, Any]]:
    """The newest pair of this kind whose calm arm is done and clock arm is not.

    Serving the clock arm before the calm one would measure nothing, so the
    order is enforced here rather than trusted to the client.
    """
    pairs = await db[PAIRS].find(
        {"user_id": user_id, "concept": concept}, {"_id": 0},
    ).sort("created_at", -1).to_list(20)
    for pair in pairs:
        seen = await pt.pair_result(db, user_id, pair["pair_id"])
        if seen["calm"]["played"] and not seen["clock"]["played"]:
            return pair
    return None
