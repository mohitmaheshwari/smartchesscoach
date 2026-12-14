"""
The coach plays its own pieces as if it wanted to keep them.

Mohit, 2026-12-14, about Play with Coach 2: "what level is it playing, it's
playing dumb games". Two things in the teaching opponent made it play badly in
ways no level setting could explain, and both are covered here:

1. A candidate that hangs one of the coach's own pieces was BOOSTED by 1.5
   whenever the intent was HANGING_PIECE_PUNISHMENT — which is the first intent
   tried for the threat_awareness and coordination clusters. A gift is now
   something a mode has to ask for with gifts_allowed=True, and nothing in the
   codebase asks.

2. Only HANGING_PIECE_PUNISHMENT credits a capture at all, so under a pin, fork
   or threat intent the coach could walk past a free queen. Taking proved
   material is now a gate on the choice, not a score.

Run directly:
    python -m pytest tests/test_the_coach_does_not_give_material_away.py
"""

import os
import re
import sys

import chess
import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from coach_play.teaching.free_material import (  # noqa: E402
    LEAST_WORTH_TAKING_CP,
    SAME_MATERIAL_CP,
    material_on_offer,
    proved_capture_gain,
    restrict_to_free_material,
)
from coach_play.teaching.teaching_evaluator import score_candidate  # noqa: E402
from coach_play.teaching.types import CandidateMove, TeachingIntent  # noqa: E402

BACKEND = os.path.join(os.path.dirname(__file__), "..")


def _candidate(board: chess.Board, san: str, *, rank: int = 1, eval_cp: int = 0,
               hangs: bool = False) -> CandidateMove:
    move = board.parse_san(san)
    return CandidateMove(
        move=move,
        san=san,
        eval_cp=eval_cp,
        eval_rank=rank,
        hangs_piece=hangs,
    )


# ─── 1. A gift has to be asked for ──────────────────────────────────

# White knight on g5 is en prise to the h6 pawn; it is White to move.
GIFT_FEN = "rnbqkbnr/ppp1pppp/7p/3p2N1/8/8/PPPPPPPP/RNBQKB1R w KQkq - 0 3"


def _score(intent, gifts_allowed, hangs=True):
    board = chess.Board(GIFT_FEN)
    candidate = _candidate(board, "Nf3", hangs=hangs)
    return score_candidate(
        board,
        candidate,
        intent,
        chess.WHITE,
        best_eval_cp=0,
        max_eval_drop=75,
        user_rating=1200,
        gifts_allowed=gifts_allowed,
    )


def test_a_hanging_move_scores_zero_when_no_mode_asked_for_it():
    score = _score(TeachingIntent.HANGING_PIECE_PUNISHMENT, gifts_allowed=False)
    assert score.final_score == 0.0


def test_a_mode_that_asks_for_a_gift_still_gets_one():
    score = _score(TeachingIntent.HANGING_PIECE_PUNISHMENT, gifts_allowed=True)
    assert score.final_score > 0.0


def test_no_other_intent_gets_a_gift_even_when_asked():
    for intent in (
        TeachingIntent.FORK_OPPORTUNITY,
        TeachingIntent.PIN_EXPLOITATION,
        TeachingIntent.THREAT_AWARENESS,
        TeachingIntent.SKEWER_OPPORTUNITY,
    ):
        assert _score(intent, gifts_allowed=True).final_score == 0.0, intent


def test_a_move_that_hangs_nothing_is_untouched_by_the_rule():
    with_gifts = _score(TeachingIntent.HANGING_PIECE_PUNISHMENT, True, hangs=False)
    without = _score(TeachingIntent.HANGING_PIECE_PUNISHMENT, False, hangs=False)
    # The only difference between these two runs is the random variety term.
    assert with_gifts.final_score > 0.0
    assert without.final_score > 0.0
    assert with_gifts.raw_score == without.raw_score


def test_gifts_are_off_by_default():
    board = chess.Board(GIFT_FEN)
    candidate = _candidate(board, "Nf3", hangs=True)
    score = score_candidate(
        board, candidate, TeachingIntent.HANGING_PIECE_PUNISHMENT,
        chess.WHITE, best_eval_cp=0,
    )
    assert score.final_score == 0.0


def test_nothing_in_the_codebase_asks_for_a_gift():
    """
    The parameter exists for a teaching mode that wants a loose piece. If a
    caller ever starts passing True, that caller has to be a mode the student
    opted into — and this test is where that gets argued.
    """
    hits = []
    for root, _dirs, files in os.walk(BACKEND):
        if any(part in root for part in (".git", "node_modules", "__pycache__")):
            continue
        for name in files:
            if not name.endswith(".py") or name == os.path.basename(__file__):
                continue
            path = os.path.join(root, name)
            try:
                text = open(path, encoding="utf-8", errors="replace").read()
            except OSError:
                continue
            for line in text.splitlines():
                if line.strip().startswith("#"):
                    continue  # the comments explaining the rule say the words too
                if re.search(r"gifts_allowed\s*=\s*True", line):
                    hits.append(f"{os.path.relpath(path, BACKEND)}: {line.strip()}")
    assert hits == [], f"a caller asks for a gift: {hits}"


# ─── 2. Proved material is taken ────────────────────────────────────

# Black knight on d5: attacked by the e4 pawn, defended by nothing (Black has
# no queen on d8 to recapture). The b5 pawn is loose too, and worth less.
FREE_PIECE_FEN = "r1b1kb1r/ppp1pppp/2n5/1p1n4/P3P3/5N2/1PPP1PPP/RNBQKB1R w KQkq - 0 5"

# Nxe5 here wins a pawn and loses the knight to Nxe5: nothing is on offer.
GUARDED_FEN = "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3"


def test_a_free_knight_is_proved_worth_taking():
    board = chess.Board(FREE_PIECE_FEN)
    gain = proved_capture_gain(board, board.parse_san("exd5"), chess.WHITE)
    assert gain == 300


def test_a_capture_that_loses_the_exchange_is_worth_nothing():
    board = chess.Board(GUARDED_FEN)
    gain = proved_capture_gain(board, board.parse_san("Nxe5"), chess.WHITE)
    assert gain == 0


def test_a_losing_capture_does_not_open_the_gate():
    board = chess.Board(GUARDED_FEN)
    candidates = [
        _candidate(board, "Bc4", rank=1),
        _candidate(board, "Nxe5", rank=2),
    ]
    material_cp, allowed = restrict_to_free_material(board, candidates, chess.WHITE)
    assert material_cp is None
    assert allowed == [0, 1]


def test_a_non_capture_is_worth_nothing():
    board = chess.Board(FREE_PIECE_FEN)
    assert proved_capture_gain(board, board.parse_san("Be2"), chess.WHITE) == 0


def test_the_gate_keeps_only_the_moves_that_take_the_piece():
    board = chess.Board(FREE_PIECE_FEN)
    candidates = [
        _candidate(board, "Be2", rank=1),
        _candidate(board, "exd5", rank=2),
        _candidate(board, "d4", rank=3),
        _candidate(board, "Nc3", rank=4),
    ]
    best, keep = material_on_offer(board, candidates, chess.WHITE)
    assert best == 300
    assert keep == [1]


def test_the_smaller_capture_does_not_satisfy_the_gate():
    board = chess.Board(FREE_PIECE_FEN)
    candidates = [
        _candidate(board, "exd5", rank=1),  # a knight, 300
        _candidate(board, "axb5", rank=2),  # a pawn, 100
    ]
    best, keep = material_on_offer(board, candidates, chess.WHITE)
    assert best == 300
    assert keep == [0]


def test_a_quiet_position_leaves_every_candidate_eligible():
    board = chess.Board()
    candidates = [
        _candidate(board, "e4", rank=1),
        _candidate(board, "d4", rank=2),
        _candidate(board, "Nf3", rank=3),
    ]
    material_cp, allowed = restrict_to_free_material(board, candidates, chess.WHITE)
    assert material_cp is None
    assert allowed == [0, 1, 2]


def test_the_gate_stays_quiet_when_it_is_not_the_coaches_move():
    board = chess.Board(FREE_PIECE_FEN)
    candidates = [_candidate(board, "exd5", rank=1)]
    best, keep = material_on_offer(board, candidates, chess.BLACK)
    assert (best, keep) == (0, [])


def test_the_thresholds_are_stated_not_hidden():
    assert LEAST_WORTH_TAKING_CP == 100
    assert SAME_MATERIAL_CP == 50


def test_proved_capture_gain_refuses_a_side_that_is_not_to_move():
    board = chess.Board(FREE_PIECE_FEN)
    with pytest.raises(ValueError):
        proved_capture_gain(board, board.parse_san("exd5"), chess.BLACK)
