"""The game's position WITH the moves that led to it.

Play with Coach rebuilds the position from a single FEN on every request:
`chess.Board(fen_before)`, then one push. That board has a move stack one
move deep, and python-chess answers every repetition question from the stack
-- so `is_fivefold_repetition()` is not merely false there, it cannot be
anything else. A tester repeated Rh7+ Kg8 Rg7+ Kh8 five times and the game
went on (report_2026-12-14, item e).

Replaying the stored moves is the same thing `_observe_session_objective`
already does, and for the same reason: `fen_history` holds a single entry on
a practice session, so it cannot be trusted.

Board only: no engine, no database.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, Optional

import chess


def starting_fen_of(session_doc: Dict[str, Any]) -> str:
    """Where this game began -- which is not always the initial position."""
    return (
        session_doc.get("starting_fen")
        or (session_doc.get("fen_history") or [None])[0]
        or chess.STARTING_FEN
    )


def board_with_history(
    session_doc: Dict[str, Any],
    also: Iterable[str] = (),
) -> Optional[chess.Board]:
    """The position after the session's moves, with its whole move stack.

    `also` is any move not yet written to move_history -- the one being
    applied right now -- in SAN. None when the moves cannot be replayed:
    then the caller keeps whatever it already had rather than guessing.
    """
    moves = [m.get("move") for m in (session_doc.get("move_history") or [])
             if m.get("move")]
    moves += [san for san in also if san]
    try:
        board = chess.Board(starting_fen_of(session_doc))
        for san in moves:
            board.push_san(san)
        return board
    except Exception:
        return None


def drawn_without_a_claim(board: Optional[chess.Board]) -> Optional[str]:
    """The reason this position is already a draw, needing nobody to claim it.

    Fivefold repetition and seventy-five moves end a game by themselves.
    Threefold and fifty are a player's to claim, and this product has no way
    for a student to claim one, so they are not said here.
    """
    if board is None:
        return None
    if board.is_fivefold_repetition():
        return "fivefold_repetition"
    if board.is_seventyfive_moves():
        return "seventyfive_moves"
    return None
