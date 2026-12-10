"""The second page's coach finishes a game it has already won.

Everywhere else its moves are chosen to teach. With two queens against a bare
king there is nothing left to teach, and a coach who wanders for thirty moves
looks as if it cannot mate. Nothing changes until the coach is a whole queen
ahead, or the student's king stands alone.
"""
from __future__ import annotations

import logging
from typing import Optional

import chess
import chess.engine

from services.caption_facts import PIECE_VALUE_CP

logger = logging.getLogger(__name__)

# Ahead by a queen.
WON_LEAD_CP = PIECE_VALUE_CP[chess.QUEEN]
_LIMIT = chess.engine.Limit(time=0.4, depth=18)


def _material(board: chess.Board, color: chess.Color) -> int:
    return sum(len(board.pieces(kind, color)) * PIECE_VALUE_CP.get(kind, 0)
               for kind in chess.PIECE_TYPES if kind != chess.KING)


def finishing_move(fen: str) -> Optional[str]:
    """The coach's move when the game is won and a mate is there, or when the
    student has only a king and pawns left. None means: choose as usual."""
    try:
        board = chess.Board(fen)
        me = board.turn
        theirs = _material(board, not me)
        # A rook is enough once the king stands alone.
        needed = WON_LEAD_CP if theirs else PIECE_VALUE_CP[chess.ROOK]
        if _material(board, me) - theirs < needed:
            return None
        from services.engine_pool import warm_engine_scope

        with warm_engine_scope(full_strength=True) as engine:
            info = engine.analyse(board, _LIMIT)
        score, line = info["score"].pov(me), info.get("pv") or []
        mates = score.is_mate() and score.mate() > 0
        pieces_left = board.occupied_co[not me] & ~(board.pawns | board.kings)
        if line and (mates or not pieces_left):
            return board.san(line[0])
    except Exception as error:
        logger.warning("finishing move failed, choosing as usual: %s", str(error)[:160])
    return None
