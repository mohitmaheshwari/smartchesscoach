"""
Free material is taken, whatever the lesson of the day is.

Mohit, 2026-12-14, about Play with Coach 2: "what level is it playing, it's
playing dumb games". One half of the answer was that the coach could hang its
own pieces (see step 8 of `teaching_evaluator.score_candidate`). The other half
is this file: when the student left something loose, the coach was free to
ignore it, because only the HANGING_PIECE_PUNISHMENT intent gives a capture any
intent credit (`_score_hanging_piece` sub-score "capture_punishment"), and the
engine term saturates at zero once a move is more than `max_eval_drop` worse
than the best one. Under a pin or fork intent, declining a free queen cost the
candidate nothing it could not make back on pattern-creation points.

So the rule here is not a score, it is a gate: if one of the candidate moves
really wins material, only the moves that win (about) as much stay eligible.
"Really wins" is not guesswork — `legal_exchange_gain` pushes every capture on
that square on a copied board, so x-rays, checks, pins and king recaptures are
all part of the number. A capture whose exchange loses material is worth 0 here
and the gate ignores it.
"""

from typing import List, Optional, Sequence, Tuple

import chess

from services.caption_facts import legal_exchange_gain

from .types import CandidateMove

# Below this, the material is not worth bending the lesson for: a pawn that
# comes with a tempo loss is a coaching decision, a loose knight is not.
LEAST_WORTH_TAKING_CP = 100

# Two captures within this much of each other are both "taking what is there";
# past it, taking the smaller one is the mistake the student would be punished
# for making.
SAME_MATERIAL_CP = 50


def proved_capture_gain(
    board: chess.Board,
    move: chess.Move,
    coach_color: chess.Color,
) -> int:
    """
    What the coach really wins by playing this capture, exchange played out.

    Returns 0 for a non-capture, and for a capture that wins nothing once the
    student answers. Never negative: the number is what is *gained*.
    """
    if coach_color != board.turn:
        raise ValueError("proved_capture_gain requires the coach to be to move")
    if not board.is_capture(move):
        return 0
    try:
        gain = legal_exchange_gain(
            board, move.to_square, coach_color, first_move=move
        )
    except ValueError:
        return 0
    return max(0, gain)


def material_on_offer(
    board: chess.Board,
    candidates: Sequence[CandidateMove],
    coach_color: chess.Color,
) -> Tuple[int, List[int]]:
    """
    (best proved gain, indices of the candidates that win about that much).

    When no candidate proves a gain of at least LEAST_WORTH_TAKING_CP the gain
    is 0 and the index list is empty, which means "no gate — score as usual".
    """
    if coach_color != board.turn:
        # Not the coach's move: nothing can be proved from here.
        return 0, []
    gains = [proved_capture_gain(board, c.move, coach_color) for c in candidates]
    best = max(gains) if gains else 0
    if best < LEAST_WORTH_TAKING_CP:
        return 0, []
    keep = [i for i, g in enumerate(gains) if g >= best - SAME_MATERIAL_CP]
    return best, keep


def restrict_to_free_material(
    board: chess.Board,
    candidates: Sequence[CandidateMove],
    coach_color: chess.Color,
) -> Tuple[Optional[int], List[int]]:
    """
    The eligible candidate indices for this position.

    Returns (material_cp, allowed_indices). material_cp is None when nothing
    was on offer and every candidate stays eligible.
    """
    best, keep = material_on_offer(board, candidates, coach_color)
    if not keep:
        return None, list(range(len(candidates)))
    return best, keep
