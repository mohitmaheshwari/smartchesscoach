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

from typing import Optional, Sequence, Tuple

import chess

_VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}

# How far down that side must stay before the piece was lost, in pawns: first
# counting everything, then counting pieces without pawns. A knight for two
# pawns is a knight lost. A rook for a bishop is not a rook lost, and two
# knights traded and a pawn gone is not a knight lost.
_STAYS_DOWN = {"knight": (1, 3), "bishop": (1, 3), "rook": (3, 4), "queen": (5, 5)}


# This few moves from the capture on, counting it, a line can stop just before
# the piece comes back, so what that side threatens there counts as well.
_SHORT = 4


def _ahead(board: chess.Board, side: chess.Color) -> Tuple[int, int]:
    """(everything, pieces without pawns): how far ahead `side` is, in pawns."""
    everything = pieces = 0
    for p in board.piece_map().values():
        worth = _VALUE.get(p.piece_type, 0) * (1 if p.color == side else -1)
        everything += worth
        pieces += 0 if p.piece_type == chess.PAWN else worth
    return everything, pieces


def _is_down(start: Tuple[int, int], now: Tuple[int, int], name: str, won_back: int = 0) -> bool:
    everything, pieces = _STAYS_DOWN[name]
    piece_back = won_back if abs(won_back) > 1 else 0      # one pawn is not a piece
    return (start[0] - now[0] - won_back >= everything
            and start[1] - now[1] - piece_back >= pieces)


def _can_win_now(board: chess.Board) -> int:
    """The most the side to move can win by captures on one square, in pawns."""
    from services.caption_facts import legal_exchange_gain
    squares = {m.to_square for m in board.legal_moves if board.is_capture(m)}
    return max((legal_exchange_gain(board, sq, board.turn) for sq in squares), default=0) // 100


LOST = "lost"                  # the best play leaves that side down the piece
NOT_LOST = "not_lost"          # the best play gives it back, or it was a trade
CANNOT_TELL = "cannot_tell"    # no line, or one that stops too soon, or a mate


def piece_lost(
    fen_before: str,
    line: Sequence[str],
    taken_at: int = 1,
) -> Optional[str]:
    """The name of the piece really lost at `line[taken_at]`, else None."""
    verdict, name = lost_or_not(fen_before, line, taken_at)
    return name if verdict == LOST else None


def lost_or_not(
    fen_before: str,
    line: Sequence[str],
    taken_at: int = 1,
) -> Tuple[str, Optional[str]]:
    """(LOST | NOT_LOST | CANNOT_TELL, the piece taken at `line[taken_at]`).

    `line` is the move played and all of the stored best play after it, in SAN,
    from `fen_before`. `taken_at` is where the piece is taken: 1 is the answer
    to the move played, 0 is the move itself. The side judged is the one whose
    piece is taken there. The piece is None when nothing but a pawn is.
    """
    moves = [str(san).strip() for san in line or [] if str(san).strip()]
    # One answer to the capture at least: without it the line says nothing.
    if taken_at < 0 or len(moves) < taken_at + 2:
        return CANNOT_TELL, None
    try:
        board = chess.Board(fen_before)
        played = []
        for san in moves:
            move = board.parse_san(san)
            played.append((move, board.is_capture(move)))
            board.push(move)
        mate = board.is_checkmate()
        board = chess.Board(fen_before)
    except ValueError:
        return CANNOT_TELL, None

    name = side = start = None
    at_first = board.copy(stack=False)
    for i, (move, _) in enumerate(played):
        if i == taken_at:
            taken = board.piece_at(move.to_square)
            name = chess.piece_name(taken.piece_type) if taken else None
            if name not in _STAYS_DOWN:
                return CANNOT_TELL, None
            if mate:
                return CANNOT_TELL, name      # a mate is not about the piece
            side = taken.color
            start = _ahead(at_first, side)
        board.push(move)
        if side is None:
            continue
        # The capture itself only finished a trade: what goes after it is
        # another piece, for another reason.
        if i == taken_at and not _is_down(start, _ahead(board, side), name):
            return NOT_LOST, name
        if i == taken_at or i == len(played) - 1:
            continue
        # Settled: that side has just moved, and nothing is taken in reply.
        if board.turn != side and not played[i + 1][1] and not _is_down(start, _ahead(board, side), name):
            return NOT_LOST, name

    now = _ahead(board, side)
    if not _is_down(start, now, name):
        # The line stops on that side's own capture, and it can be answered.
        answered = board.turn != side and _is_down(start, now, name, -_can_win_now(board))
        return (CANNOT_TELL if answered else NOT_LOST), name
    # The line stops there, and something is about to be taken back.
    if board.turn != side and len(played) - taken_at <= _SHORT and not board.is_check():
        board.push(chess.Move.null())
    if board.turn == side and not _is_down(start, now, name, _can_win_now(board)):
        return CANNOT_TELL, name
    return LOST, name


def taken_for_nothing(fen_before: str, moves: Sequence[str]) -> Optional[str]:
    """The piece the last of `moves` takes, when nothing on the board can be
    taken back for it.

    Weaker than `piece_lost`, for one case: the engine stores no line after a
    move that was its own choice. It proves the piece was there for the taking
    and no more, so use it only for a move the engine chose.
    """
    try:
        board = chess.Board(fen_before)
        first = board.copy(stack=False)
        taken = None
        for san in moves:
            move = board.parse_san(str(san))
            taken = board.piece_at(move.to_square)
            board.push(move)
    except ValueError:
        return None
    name = chess.piece_name(taken.piece_type) if taken else None
    if name not in _STAYS_DOWN or board.is_game_over():
        return None
    side = taken.color
    return name if _is_down(_ahead(first, side), _ahead(board, side), name, _can_win_now(board)) else None


def exchange(fen_before: str, line: Sequence[str], taken_at: int = 1
             ) -> Optional[Tuple[Tuple[str, ...], Tuple[str, ...]]]:
    """(what it gives, what it gets) for the side whose piece is taken at
    `line[taken_at]`, from the start of the line to where it settles: that
    side has just moved and nothing is taken in reply. Piece names, pawns
    included. None when the line does not parse or nothing is taken there."""
    moves = [str(san).strip() for san in line or [] if str(san).strip()]
    try:
        board = chess.Board(fen_before)
        played = []
        for san in moves:
            move = board.parse_san(san)
            played.append((move, board.piece_at(move.to_square)))
            board.push(move)
    except ValueError:
        return None
    if not 0 <= taken_at < len(played) or played[taken_at][1] is None:
        return None
    side = played[taken_at][1].color
    gave, got = [], []
    board = chess.Board(fen_before)
    for i, (move, taken) in enumerate(played):
        if taken is not None:
            (gave if taken.color == side else got).append(chess.piece_name(taken.piece_type))
        board.push(move)
        if (i > taken_at and board.turn != side
                and (i + 1 == len(played) or played[i + 1][1] is None)):
            break
    return tuple(gave), tuple(got)
