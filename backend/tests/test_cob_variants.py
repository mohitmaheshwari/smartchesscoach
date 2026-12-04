"""Fixtures for the counterfactual labeler (ruling A, steps 2 and 3).

The labeler is where ruling A's two judgments turn into one of six
outcomes, so its order of tests IS the argument. These fixtures pin the
cases that distinguish them, on real boards:

  * a position that offers nothing              -> NO_VALID_OPPORTUNITY
  * the move that takes the chance              -> EXECUTED
  * a move that forfeits it                     -> MISSED_OPPORTUNITY
  * a move after which the chance is still there-> PRESERVED_OR_DELAYED

Every fixture asserts its move is LEGAL first. The anchor and slot rules
are tested separately, because both have already produced a tautology that
read like a measurement.
"""
import os
import sys

import chess
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.cob_variants import (  # noqa: E402
    ANCHOR_IS_STRUCTURAL,
    EXECUTED,
    MISSED_OPPORTUNITY,
    NO_VALID_OPPORTUNITY,
    PRESERVED_OR_DELAYED,
    SLOTS,
    UNKNOWN,
    build_variants,
    family_opportunity,
    label_variant,
    split_of,
    standing_opportunity,
)

# A black pawn on b4 that nothing defends and that CANNOT MOVE: its own
# advance is blocked by White's b3 pawn and there is nothing on a3 or c3 to
# capture. Qxb4 takes it now, and because the pawn cannot run, a quiet move
# leaves the same chance standing next move. That is what makes this the
# position for PRESERVED_OR_DELAYED.
BLOCKED_PAWN = "7k/6pp/8/8/Qp6/1P6/6PP/6K1 w - - 0 1"

# A rook on a8 that looks free to the queen on a1 -- and is pointing back
# down the same open file at her. Qxa8+ wins it; anything else loses the
# queen to Rxa1, so a quiet move here really does forfeit. Written first as
# the PRESERVED fixture, which was my error twice over: the king also had
# no air, so Qxa8 was mate, not check.
FREE_ROOK_BUT_MUTUAL = "r6k/6p1/7p/8/8/8/6PP/Q5K1 w - - 0 1"

# Nothing hanging, nothing forced: a quiet opening position.
QUIET = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w - - 0 1"


def test_a_quiet_position_offers_no_opportunity():
    board = chess.Board(QUIET)
    assert family_opportunity(board, "free_material", board.turn) is None
    label = label_variant(board, "free_material", board.parse_san("e4"), None)
    assert label["outcome"] == NO_VALID_OPPORTUNITY


def test_no_valid_opportunity_is_not_an_accusation():
    """The point of the label: there is nothing to accuse anyone of.

    A detector that fires here is making something up, and the benchmark
    has to be able to say so without reference to any cp_loss.
    """
    board = chess.Board(QUIET)
    label = label_variant(board, "fork", board.parse_san("Nf3"), None)
    assert label["outcome"] == NO_VALID_OPPORTUNITY
    assert "no" in label["reason"]


def test_taking_the_free_pawn_is_executed():
    board = chess.Board(BLOCKED_PAWN)
    opportunity = family_opportunity(board, "free_material", board.turn)
    assert opportunity is not None
    assert opportunity["move_san"] == "Qxb4"
    move = board.parse_san("Qxb4")
    assert move in board.legal_moves
    label = label_variant(board, "free_material", move, opportunity)
    assert label["outcome"] == EXECUTED
    assert label["realizes_family"] is True


@pytest.mark.parametrize("quiet_san", ["h3", "Kf1", "g3"])
def test_a_quiet_move_that_leaves_the_pawn_hanging_preserves_the_chance(
        quiet_san):
    """PRESERVED_OR_DELAYED, the label that stops a false accusation.

    The b4 pawn cannot move, so after any quiet move it is still there to
    be taken. Calling that a missed opportunity would be wrong: the chance
    was not forfeited, only postponed.

    This case also fixed the labeler's test ORDER. A depth-4 material
    search already contains taking the pawn next move, so asking "same
    consequence?" first labelled all three of these EQUIVALENT_ALTERNATIVE
    at "+100 vs +100" and PRESERVED_OR_DELAYED went almost unused.
    """
    board = chess.Board(BLOCKED_PAWN)
    opportunity = family_opportunity(board, "free_material", board.turn)
    move = board.parse_san(quiet_san)
    assert move in board.legal_moves
    label = label_variant(board, "free_material", move, opportunity)
    assert label["outcome"] == PRESERVED_OR_DELAYED
    assert label["replies_preserving"] == label["replies_examined"]


def test_a_quiet_move_that_throws_the_chance_away_is_a_miss():
    """The contrast case, and it must not be confused with the one above.

    Here the "free" rook is also attacking the queen down the open file,
    so h3 does not postpone anything -- Rxa1 answers it and the chance is
    gone. Same shape of move, opposite label.
    """
    board = chess.Board(FREE_ROOK_BUT_MUTUAL)
    opportunity = family_opportunity(board, "free_material", board.turn)
    assert opportunity["move_san"] == "Qxa8+"
    label = label_variant(board, "free_material", board.parse_san("h3"),
                          opportunity)
    assert label["outcome"] == MISSED_OPPORTUNITY
    assert label["replies_preserving"] == 0


def test_the_two_judgments_are_both_recorded_on_every_label():
    board = chess.Board(BLOCKED_PAWN)
    opportunity = family_opportunity(board, "free_material", board.turn)
    label = label_variant(board, "free_material",
                          board.parse_san("Qxb4"), opportunity)
    assert "mechanism_truth" in label
    assert "realizes_family" in label
    assert "benefit_cp" in label and "best_available_cp" in label


def test_outcomes_are_only_ever_one_of_the_six():
    allowed = {EXECUTED, MISSED_OPPORTUNITY, PRESERVED_OR_DELAYED, UNKNOWN,
               NO_VALID_OPPORTUNITY, "EQUIVALENT_ALTERNATIVE"}
    for fen in (BLOCKED_PAWN, FREE_ROOK_BUT_MUTUAL):
        board = chess.Board(fen)
        opportunity = family_opportunity(board, "free_material", board.turn)
        for move in list(board.legal_moves):
            label = label_variant(board, "free_material", move, opportunity)
            assert label["outcome"] in allowed, move.uci()


# --------------------------------------------------------------------------
# the anchor, and the two tautologies it already produced
# --------------------------------------------------------------------------
def test_the_anchor_question_is_refused_where_it_cannot_discriminate():
    """mate, free material and fork answered the same way 100% of the time.

    For those families "the benefit was already available" is the very
    condition that admits the base position, so the check could only ever
    return True -- it answered already_standing 4 of 4 and 5 of 5 in the
    pilots. A tautology reported as a split is worse than no split.
    """
    board = chess.Board(BLOCKED_PAWN)
    for family in ("mate", "free_material", "fork"):
        assert family in ANCHOR_IS_STRUCTURAL
        assert standing_opportunity(board, family, board.turn) is None


def test_the_anchor_still_discriminates_for_the_alignment_families():
    """pin and skewer are the families where the split is real.

    Step 1 measured 237 of 400 pin puzzles as already standing. If this
    ever starts returning None the split silently disappears.
    """
    standing = chess.Board(
        "r1bqkbnr/pppp1ppp/2n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R b - - 0 1")
    answer = standing_opportunity(standing, "pin", chess.WHITE)
    assert answer is not None
    assert isinstance(answer, bool)


# --------------------------------------------------------------------------
# slots
# --------------------------------------------------------------------------
def test_slots_are_never_padded():
    """A fabricated variant would corrupt the measure it feeds.

    If a position offers no equivalent alternative, inventing one teaches
    the scorer that false accusations are rare when the position never gave
    it the chance to make one.
    """
    board = chess.Board(BLOCKED_PAWN)
    opportunity = family_opportunity(board, "free_material", board.turn)
    variants, diag = build_variants(board, "free_material",
                                    board.parse_san("Qxb4"), opportunity,
                                    None)
    assert set(variants) <= set(SLOTS)
    for slot, variant in variants.items():
        assert variant["slot"] == slot
        assert variant["construction"], "every variant says how it was made"
    moves = [v["move_uci"] for v in variants.values()]
    assert len(moves) == len(set(moves)), "a move must not fill two slots"


def test_an_empty_slot_says_whether_it_is_chess_or_budget():
    board = chess.Board(BLOCKED_PAWN)
    opportunity = family_opportunity(board, "free_material", board.turn)
    _variants, diag = build_variants(board, "free_material",
                                     board.parse_san("Qxb4"), opportunity,
                                     None, label_budget=2)
    assert diag["budget_exhausted"] is True
    assert diag["all_legal_moves_labelled"] is False
    _v2, d2 = build_variants(board, "free_material",
                             board.parse_san("Qxb4"), opportunity, None,
                             label_budget=500)
    assert d2["all_legal_moves_labelled"] is True


def test_the_original_solution_slot_is_always_the_puzzle_move():
    board = chess.Board(BLOCKED_PAWN)
    opportunity = family_opportunity(board, "free_material", board.turn)
    solution = board.parse_san("Qxb4")
    variants, _diag = build_variants(board, "free_material", solution,
                                     opportunity, None)
    assert variants["original_solution"]["move_uci"] == solution.uci()


# --------------------------------------------------------------------------
# the dev / held-out split
# --------------------------------------------------------------------------
def test_the_split_is_fixed_by_the_puzzle_id_and_is_stable():
    """Ruling A: split before tuning. A split that can move is not a split."""
    assert split_of("000Pw") == split_of("000Pw")
    assert split_of("abc") in ("dev", "held_out")


def test_the_split_does_not_depend_on_sample_order():
    ids = ["p%04d" % i for i in range(400)]
    first = {i: split_of(i) for i in ids}
    second = {i: split_of(i) for i in reversed(ids)}
    assert first == second


def test_the_split_is_roughly_even():
    ids = ["puzzle-%d" % i for i in range(2000)]
    dev = sum(1 for i in ids if split_of(i) == "dev")
    assert 850 < dev < 1150, dev
