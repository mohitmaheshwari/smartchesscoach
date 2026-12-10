"""What the coach says before a game on the second Play with Coach page.

One true sentence about the student's last game with the coach, or nothing.
Every word of it is checked on the board of that game.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Mapping, Optional

import chess

from coach_play.coach_blunder_guard import see_gain
from services.unified_pwc_coaching_2 import _A_REAL_MISTAKE, _STILL_A_GAME, _given_up

# "Last time" is not something a coach says about a game months ago.
RECENT = timedelta(days=30)
# A piece, in hundredths of a pawn. Losing a pawn is not worth greeting anyone with.
A_PIECE = 200
_VALUE = {chess.PAWN: 100, chess.KNIGHT: 300, chess.BISHOP: 300,
          chess.ROOK: 500, chess.QUEEN: 900, chess.KING: 0}

GAME_FIELDS = {
    "_id": 0, "result": 1, "user_color": 1, "game_mode": 1, "experience_version": 1,
    "created_at": 1, "move_history.move": 1, "move_history.uci": 1,
    "move_history.by": 1, "move_history.fen_before": 1, "coaching_decisions": 1,
}


def _started(value: Any) -> Optional[datetime]:
    try:
        when = value if isinstance(value, datetime) else datetime.fromisoformat(
            str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


def _whole_game(moves: list) -> bool:
    """Played from the first move, not from a practice position."""
    first = str(moves[0].get("fen_before") or "") if moves else ""
    return first.split(" ")[0] == chess.STARTING_BOARD_FEN


def _could_take(board: chess.Board, square: chess.Square, side: chess.Color) -> bool:
    """Whether `side`, to move, wins a piece by taking on this square."""
    board = board.copy(stack=False)
    board.turn = side
    board.ep_square = None
    return any(
        see_gain(board, move) >= A_PIECE
        for move in board.legal_moves
        if move.to_square == square and board.is_capture(move)
    )


def _what_it_let_me_take(move: Mapping[str, Any], reply: Mapping[str, Any]) -> Optional[str]:
    """The sentence about a move that cost a piece at once, if it did."""
    try:
        before = chess.Board(move["fen_before"])
        played = before.parse_uci(move["uci"])
        after = before.copy(stack=False)
        after.push(played)
        took = after.parse_uci(reply["uci"])
    except (KeyError, TypeError, ValueError):
        return None
    square = took.to_square
    lost = after.piece_at(square)
    if lost is None or lost.color == after.turn:
        return None
    already_won = (_VALUE[before.piece_type_at(played.to_square)]
                   if before.piece_at(played.to_square) and before.is_capture(played) else 0)
    if see_gain(after, took) - already_won < A_PIECE:
        return None

    san = before.san(played).rstrip("+#")
    piece = chess.piece_name(lost.piece_type)
    moved_it = square == played.to_square
    if not moved_it and _could_take(before, square, after.turn):
        # It was there to be taken before this move as well.
        return f"Last time, {san} left your {piece} where I could take it. Ready for another game?"
    words = f"Last time, {san} let me take your {piece}."
    if not moved_it and not before.is_castling(played):
        origin = played.from_square
        stopped_guarding = (square in before.attacks(origin)
                            and square not in after.attacks(played.to_square))
        opened_the_line = origin in chess.SquareSet.between(took.from_square, square)
        if stopped_guarding or opened_the_line:
            return f"{words} Before each move today, check what it leaves behind."
    return f"{words} Ready for another game?"


def _mistakes(game: Mapping[str, Any]) -> list:
    """Where the student went badly wrong while it was still a game, the worst
    first. The coach need not have spoken then: what is said now is proved on
    the board again."""
    moves = game.get("move_history") or []
    color = str(game.get("user_color") or "white")
    side = -1 if color == "black" else 1  # scores are saved from White's side
    found = []
    for item in game.get("coaching_decisions") or []:
        number, _, uci = str(item.get("move_key") or "").partition(":")
        if (
            item.get("move_quality") not in _A_REAL_MISTAKE
            or item.get("outcome") not in {"continued", "overridden"}
            or side * float(item.get("eval_before") or 0) <= _STILL_A_GAME
            or not number.isdigit() or int(number) + 1 >= len(moves)
        ):
            continue
        index = int(number)
        if moves[index].get("uci") == uci and moves[index + 1].get("by") == "coach":
            found.append((_given_up(item, color), index))
    return [index for _, index in sorted(found, reverse=True)]


def welcome_words(game: Optional[Mapping[str, Any]], now: Optional[datetime] = None) -> Optional[str]:
    """What the coach has to say about the last finished game, or None."""
    if not game or game.get("game_mode") != "coach":
        return None
    started = _started(game.get("created_at"))
    if started is None or (now or datetime.now(timezone.utc)) - started > RECENT:
        return None
    moves = game.get("move_history") or []
    if not _whole_game(moves):
        return None
    if game.get("result") == "win":
        return "You beat me last time. I’d like another go."
    if game.get("result") != "loss":
        return None
    for index in _mistakes(game):
        words = _what_it_let_me_take(moves[index], moves[index + 1])
        if words:
            return words
    return None


async def last_finished_game(db, user_id: str) -> Optional[Mapping[str, Any]]:
    """The last game the student finished, whichever page it was played on.

    A game given up in the first two moves is not one. On 2026-12-10, 36 of the
    58 coach games students had lost stopped there, and none of the others
    before the fifth half-move.
    """
    games = await db.coach_sessions.find(
        {"user_id": user_id, "status": {"$in": ["completed", "resigned"]},
         "move_history.4": {"$exists": True}},
        GAME_FIELDS,
    ).sort("created_at", -1).limit(1).to_list(1)
    return games[0] if games else None
