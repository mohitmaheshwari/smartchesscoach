"""Whose side each stored score of a game with the coach is from.

Four places keep a score for the same move, and they do not agree on the side:

    coach_sessions.coaching_decisions[]   White's side     in pawns
    coach_sessions.move_history[]         the student's    in pawns
    coach_sessions.evaluations[]          the student's    in pawns
    game_analyses ... move_evaluations[]  White's side     in centipawns

`cp_loss`, wherever it is stored, is what the student's move cost the student:
in centipawns, never below zero, the same for both colours.

For White the two sides are the same number, so reading one as the other goes
unseen. For Black it turns every mistake into a good move and every good move
into a mistake. That is what happened to every coach game played as Black from
2026-06-11 to 2026-12-11. So nothing works out a cost, or the other side's
score, from `move_history` or `evaluations` for itself: it asks here.
"""
from __future__ import annotations

from typing import Any, Mapping, Optional, Tuple

# A checkmate, in pawns. The engine's scores use the same number.
MATE = 100.0


def _number(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _is_black(user_color: Any) -> bool:
    return str(user_color or "white").strip().lower().startswith("b")


def white_side(value: Any, user_color: Any) -> Optional[float]:
    """One stored score from the student's side, seen from White's side."""
    number = _number(value)
    if number is None:
        return None
    # `0.0 - x` and not `-x`: a level game must not become "minus zero".
    return 0.0 - number if _is_black(user_color) else number


def student_scores(entry: Mapping[str, Any]) -> Optional[Tuple[float, float]]:
    """(before, after) the student's move, from the student's side, in pawns.

    None when either is missing: no score is not the same as a level game.
    """
    before = _number(entry.get("eval_before"))
    after = _number(entry.get("eval_after"))
    if before is None or after is None:
        return None
    if str(entry.get("move") or "").endswith("#"):
        # Once the game is over the engine has nothing to score and says
        # zero, which would make the winning move the worst of the game.
        after = MATE
    return before, after


def white_scores(
    entry: Mapping[str, Any], user_color: Any,
) -> Optional[Tuple[float, float]]:
    """`student_scores`, seen from White's side."""
    scores = student_scores(entry)
    if scores is None:
        return None
    return white_side(scores[0], user_color), white_side(scores[1], user_color)


def white_centipawns(
    entry: Mapping[str, Any], user_color: Any,
) -> Optional[Tuple[int, int]]:
    """`white_scores` as a saved game holds them: whole centipawns."""
    scores = white_scores(entry, user_color)
    if scores is None:
        return None
    return int(round(scores[0] * 100)), int(round(scores[1] * 100))


def student_loss(entry: Mapping[str, Any]) -> Optional[int]:
    """What the move cost the student, in centipawns. None when not known."""
    scores = student_scores(entry)
    if scores is None:
        return None
    if str(entry.get("move") or "").endswith("#"):
        return 0
    stored = _number(entry.get("cp_loss"))
    if stored is not None:
        return max(0, int(stored))
    return max(0, int(round((scores[0] - scores[1]) * 100)))
