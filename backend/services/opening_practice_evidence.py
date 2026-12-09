"""Server-owned evidence helpers for personalized opening practice.

This module deliberately contains no opening theory. The unified curriculum
remains the only source for authored moves; this code only verifies whether a
legal alternative is engine-sound from the mover's perspective.
"""

import asyncio
import logging
from collections import OrderedDict
from typing import Dict, Optional

import chess

from stockfish_service import StockfishEngine, _clamp_eval


logger = logging.getLogger(__name__)


async def evaluate_practice_alternative(
    board: chess.Board,
    move: chess.Move,
    depth: int = 18,
) -> Optional[Dict]:
    """Return mover-POV engine loss for a legal non-authored move.

    Engine failure returns None: nothing is known about the move, so the
    caller must not call it wrong (see `judge_alternative`).
    """

    def _run() -> Dict:
        mover_is_white = board.turn == chess.WHITE
        with StockfishEngine() as engine:
            before_cp, best_move, _ = engine.analyse_full(board, depth=depth)
            after = board.copy()
            after.push(move)
            after_cp, _, reply_line = engine.analyse_full(after, depth=depth, pv_length=2)
        # Clamped before subtracting: a mate score would otherwise report
        # thousands lost in a position that was already decided.
        before_cp, after_cp = _clamp_eval(before_cp), _clamp_eval(after_cp)
        cp_loss = max(
            0,
            int(before_cp - after_cp)
            if mover_is_white
            else int(after_cp - before_cp),
        )
        return {
            "cp_loss": cp_loss,
            "best_move_san": board.san(best_move) if best_move else None,
            "reply_line": reply_line,
        }

    try:
        return await asyncio.to_thread(_run)
    except Exception:
        logger.exception("[OPENING_PRACTICE] Alternative verification failed")
        return None


# ── is a move that is not the taught one really wrong? ──────────────────────
#
# Mohit's rule, 2026-12-09: a sound move must never be told it is wrong. So
# "wrong" is the answer that needs evidence. Every other case -- the engine
# likes the move, the engine could not be asked, the loss is small for this
# student -- is "also good".

ALSO_GOOD = "That is also good. Here I am looking for a different move."
# Costs something, but less than we would call a mistake for this student.
# It never says the taught move is better: measured 2026-12-09, a lesson's own
# move can lose as much as the student's alternative to it.
PLAYABLE = "You can play that too. Here I am looking for a different move."
MAYBE_GOOD = "That may be good too. Here I am looking for a different move."

# Deep enough to see a mistake, quick enough that the student is not left
# waiting. The full depth stays where a sound move counts as practice done.
QUICK_DEPTH = 13

# One verdict per position and move; a class or a retry asks for the same one.
_VERDICTS: "OrderedDict[tuple, int]" = OrderedDict()
_VERDICTS_KEPT = 2000


def _costly_cp(rating: Optional[int]) -> int:
    """How much a move must lose before it is called a mistake for this
    student: the bar the coach already uses for "this keeps costing you"."""
    from services.player_coach_file import HABIT_CUT_BY_BAND, _band

    return int(HABIT_CUT_BY_BAND.get(_band(rating), HABIT_CUT_BY_BAND["1000-1399"]))


async def judge_alternative(
    board: chess.Board,
    move: chess.Move,
    rating: Optional[int] = None,
    known_wrong: bool = False,
    depth: int = 18,
) -> Dict:
    """{"verdict": "also_good" | "wrong", "cp_loss": int | None, ...} for a
    legal move that is not the taught one. `cp_loss` is None when nothing
    could be measured, and then the verdict is never "wrong" unless the
    student's own games already measured this move as costly."""
    from services.opening_mastery_tracker import SOUND_ALTERNATIVE_MAX_CP

    key = (board.epd(), move.uci(), depth)
    reply_line = None
    cp = _VERDICTS.get(key)
    if cp is None and not known_wrong:
        judged = await evaluate_practice_alternative(board, move, depth=depth)
        if judged is not None:
            cp, reply_line = int(judged["cp_loss"]), judged.get("reply_line")
            _VERDICTS[key] = cp
            while len(_VERDICTS) > _VERDICTS_KEPT:
                _VERDICTS.popitem(last=False)
    if known_wrong or (cp is not None and cp > max(SOUND_ALTERNATIVE_MAX_CP, _costly_cp(rating))):
        return {"verdict": "wrong", "sound": False, "cp_loss": cp, "message": None}
    return {
        "verdict": "also_good",
        # Sound is stronger than "not wrong": the engine measured it and
        # found it as good as makes no difference.
        "sound": cp is not None and cp <= SOUND_ALTERNATIVE_MAX_CP,
        "cp_loss": cp,
        "reply_line": reply_line,
        "message": (MAYBE_GOOD if cp is None else
                    ALSO_GOOD if cp <= SOUND_ALTERNATIVE_MAX_CP else PLAYABLE),
    }


async def student_rating(db, user_id: str) -> Optional[int]:
    """The student's rating from their newest real games, or None."""
    try:
        from services.player_coach_file import _rating

        games = await db.games.find(
            {"user_id": user_id, "platform": {"$ne": "coach"}},
            {"_id": 0, "user_color": 1, "user_rating": 1, "white_rating": 1,
             "black_rating": 1, "white_elo": 1, "black_elo": 1, "platform": 1,
             "played_at_utc": 1},
        ).sort("played_at_utc", -1).limit(20).to_list(20)
        return _rating(games)
    except Exception:
        return None
