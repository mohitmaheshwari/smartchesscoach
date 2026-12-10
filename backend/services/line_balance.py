"""Was the piece really lost? One answer, for every page that says so.

The coach told a student "Nxe5 lost a knight". It did take the knight, and six
plies later the student had a whole rook for it: the same capture opened a line
onto that rook. The first capture on a square is not the exchange.

So a piece is lost only when the best play after the move, as stored, leaves
that side down for the rest of the line: at every point where the dust has
settled, and at the end. Whatever the side took on the way counts for it.

Board only: no engine, no model, no database.
"""
from __future__ import annotations

from typing import Optional, Sequence

import chess

_VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}

# How far down, in pawns, that side must stay before the piece was lost. A
# knight for a pawn is a knight lost; a rook for a bishop is not a rook lost.
_STAYS_DOWN = {"knight": 2, "bishop": 2, "rook": 3, "queen": 5}


def _ahead(board: chess.Board, side: chess.Color) -> int:
    return sum(_VALUE.get(p.piece_type, 0) * (1 if p.color == side else -1)
               for p in board.piece_map().values())


def _can_win_now(board: chess.Board) -> int:
    """The most the side to move can win by captures on one square, in pawns."""
    from services.caption_facts import legal_exchange_gain
    squares = {m.to_square for m in board.legal_moves if board.is_capture(m)}
    return max((legal_exchange_gain(board, sq, board.turn) for sq in squares), default=0) // 100


def piece_lost(
    fen_before: str,
    line: Sequence[str],
    taken_at: int = 1,
) -> Optional[str]:
    """"knight", "bishop", "rook" or "queen" when the side that loses the piece
    taken at `line[taken_at]` really loses it, else None.

    `line` is the move played and the stored best play after it, in SAN, from
    `fen_before`. `taken_at` is where the piece is taken: 1 is the answer to the
    move played. A line that cannot be read proves nothing. The line matters:
    pass all of it, because a short one proves little and a claim is then made
    only when nothing on the board can be taken back.
    """
    moves = [str(san).strip() for san in line or [] if str(san).strip()]
    if not 0 <= taken_at < len(moves):
        return None
    try:
        board = chess.Board(fen_before)
        played = []
        for san in moves:
            move = board.parse_san(san)
            played.append((move, board.is_capture(move)))
            board.push(move)
        board = chess.Board(fen_before)
    except ValueError:
        return None

    name = side = None
    start = {color: _ahead(board, color) for color in chess.COLORS}
    down = []
    for i, (move, _) in enumerate(played):
        if i == taken_at:
            taken = board.piece_at(move.to_square)
            name = chess.piece_name(taken.piece_type) if taken else None
            if name not in _STAYS_DOWN:
                return None
            side = taken.color
        board.push(move)
        if side is None or i <= taken_at or i == len(played) - 1:
            continue
        # Settled: that side has just moved, and nothing is taken in reply.
        if board.turn != side and not played[i + 1][1]:
            down.append(start[side] - _ahead(board, side))

    at_the_end = start[side] - _ahead(board, side)
    if board.turn == side:
        at_the_end -= _can_win_now(board)
    down.append(at_the_end)
    return name if min(down) >= _STAYS_DOWN[name] else None
