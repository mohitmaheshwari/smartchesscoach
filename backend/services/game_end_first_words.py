"""The coach's first words when a live game ends, from the board alone.

Mohit, 2026-12-23, on the end-of-game card: *"this ux SUCKS / it should be
quick on the review and some things from coach"*. He then picked the shape
himself: the coach says something straight away, and the engine's finding
fills in afterwards. This is the straight-away half.

What it may use: the result Lichess already told us, the moves of the game,
and the local openings list. That is all. No engine, no model, no network, no
database -- so it costs nothing and cannot be late.

What it may NOT do: say anything about how well the student played. Judging a
move needs the engine, and the engine's answer arrives later and goes through
the review. Everything here is a fact of the finished board: how the game
ended, which piece delivered the mate, and what the opening was called.

Shape copied from services/punish_rate_coaching.py: the fact chooses the
sentence, and no number ever reaches the sentence.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

import chess

from services import lichess_openings_local

# Lichess's own status words, grouped by what we can honestly say about each.
MATE = "mate"
RESIGN = "resign"
OUT_OF_TIME = ("outoftime", "timeout")
DRAWN = ("draw", "stalemate")
# Nothing is said about these: there was no game to talk about.
NOT_A_GAME = ("aborted", "noStart", "created", "started")

# Plain words for the pieces. "man" and "piece" are avoided: a student who is
# told "you finished with the piece" has learned nothing.
PIECE_WORDS = {
    chess.QUEEN: "queen",
    chess.ROOK: "rook",
    chess.BISHOP: "bishop",
    chess.KNIGHT: "knight",
    chess.PAWN: "pawn",
    chess.KING: "king",
}


def final_board(initial_fen: Optional[str], moves: Optional[str]) -> Optional[chess.Board]:
    """The position the game finished in, or None if we cannot replay it."""
    try:
        board = (
            chess.Board()
            if initial_fen in ("startpos", "", None)
            else chess.Board(initial_fen)
        )
    except ValueError:
        return None
    for uci in (moves or "").split():
        try:
            board.push_uci(uci)
        except ValueError:
            # A move we cannot replay means we no longer know the position, so
            # we say nothing about it rather than something wrong.
            return None
    return board


def mating_pieces(board: Optional[chess.Board]) -> List[str]:
    """The piece or pieces giving mate, named. Empty when it is not mate.

    Read off the board, never guessed: `checkers()` is the set of squares
    attacking the mated king, which for a mate is one piece or two.
    """
    if board is None or not board.is_checkmate():
        return []
    words = []
    for square in board.checkers():
        piece = board.piece_at(square)
        if piece is not None:
            words.append(PIECE_WORDS.get(piece.piece_type, ""))
    return [w for w in words if w]


def opening_name(initial_fen: Optional[str], moves: Optional[str]) -> Optional[str]:
    """What the opening is called, as Lichess names it, cut to the family.

    The full names run long -- "Sicilian Defense: Najdorf Variation, English
    Attack" -- and the audience is six hundred to fifteen hundred. The part
    before the first colon or comma is the family, which is the part a student
    can actually carry around.
    """
    board = (
        chess.Board()
        if initial_fen in ("startpos", "", None)
        else None
    )
    if board is None:
        # A game that did not start from the usual position has no opening
        # name worth giving: the list is keyed on real openings.
        return None
    found = None
    for uci in (moves or "").split():
        try:
            board.push_uci(uci)
        except ValueError:
            break
        hit = lichess_openings_local.name_for_fen(board.fen())
        if hit:
            found = hit[0]
    if not found:
        return None
    family = found.split(":")[0].split(",")[0].strip()
    return family or None


def _how_it_ended(status: str, won: bool, drawn: bool, pieces: List[str]) -> Optional[str]:
    if drawn:
        return "It ended in stalemate." if status == "stalemate" else "It ended level."
    if status == MATE and pieces:
        with_what = (
            f"the {pieces[0]}"
            if len(pieces) == 1
            else f"the {pieces[0]} and the {pieces[1]} together"
        )
        return (
            f"You finished it with {with_what}."
            if won
            else f"They mated you with {with_what}."
        )
    if status == MATE:
        return "You finished it with mate." if won else "They mated you."
    if status == RESIGN:
        return "They gave up." if won else "You gave that one up."
    if status in OUT_OF_TIME:
        return "Their clock ran out." if won else "Your clock ran out."
    return "You won that one." if won else "They took that one."


def first_words(
    *,
    status: Optional[str],
    winner: Optional[str],
    our_color: Optional[str],
    initial_fen: Optional[str] = "startpos",
    moves: Optional[str] = "",
) -> Optional[Dict[str, Any]]:
    """What the coach says the moment the game ends, or None to stay quiet.

    None is a real answer: a game called off before it began, or a board we
    cannot replay. Saying nothing beats saying something that is not true.
    """
    status = (status or "").strip()
    if not status or status in NOT_A_GAME:
        return None
    board = final_board(initial_fen, moves)
    if board is None or len(board.move_stack) < 2:
        return None

    drawn = not winner
    won = bool(winner) and winner == our_color
    lines = []
    ended = _how_it_ended(status, won, drawn, mating_pieces(board))
    if ended:
        lines.append(ended)
    opening = opening_name(initial_fen, moves)
    if opening:
        lines.append(f"That was the {opening}.")
    if not lines:
        return None
    return {"lines": lines, "text": " ".join(lines), "opening": opening}
