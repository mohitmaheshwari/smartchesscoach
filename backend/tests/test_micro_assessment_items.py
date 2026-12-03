"""CG-15-12 items must require mental updating, not reading.

The 2026-12-03 ruling set two validity requirements, and these tests are
how they are kept:

  1. the answer must not be readable off the VISIBLE START BOARD, since
     in mode A that board stays in front of the player;
  2. the answer must not be copyable from the final move notation.

Answers are established by replaying the line with python-chess, so each
test can check the reference answer independently of the generator.
"""
from __future__ import annotations

import os
import sys

import chess
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from data.assessment_row_contracts import EvidenceMode              # noqa: E402
from services.micro_assessment import (                             # noqa: E402
    ItemForm, grade, validate_item,
)
from services.micro_assessment_items import (                       # noqa: E402
    CG_VISUALIZATION, MAX_PLIES, MIN_PLIES, Task, build_visualization_item,
    difficulty_features, present_moves,
)

# 1.e4 e5 2.Nf3 Nc6 reached; a quiet, legal, well-known start.
OPEN = "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 4 3"


def _item(fen=chess.STARTING_FEN, moves=("e2e4", "e7e5", "g1f3"),
          task=None, **kw):
    return build_visualization_item(fen, list(moves), item_id="t1",
                                    task=task, **kw)


# --------------------------------------------------- notation is stripped
def test_presented_notation_never_carries_a_check_or_mate_mark():
    """A check mark in the move list hands over a check-detection answer.

    The first fixture here used Qh5 after 1.e4 e5 and asserted it was a
    check. It is not -- the f7 pawn blocks the h5-e8 diagonal, which is
    why the Wayward Queen threatens rather than checks. A constructed
    position is used instead so the check is beyond doubt.
    """
    board = chess.Board("4k3/8/8/8/8/8/8/3QK3 w - - 0 1")
    mv = board.parse_san("Qd8")
    # python-chess writes the mark; the player must not see it.
    assert board.san(mv) == "Qd8+"
    assert present_moves(board, [mv]) == ["Qd8"]


def test_a_mate_mark_is_stripped_too():
    board = chess.Board("6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1")
    mv = board.parse_san("Ra8")
    assert board.san(mv) == "Ra8#"
    assert present_moves(board, [mv]) == ["Ra8"]


def test_stripped_notation_is_still_an_unambiguous_move():
    board = chess.Board(OPEN)
    moves = [board.parse_san("Bb5"), chess.Board(OPEN).parse_san("Bb5")][:1]
    shown = present_moves(board, moves)
    assert board.parse_san(shown[0]) == moves[0]


# ------------------------------------------------------------- guard one
def test_a_piece_task_never_asks_about_a_square_the_start_board_answers():
    """Mode A keeps the start position visible, so an unchanged square
    measures reading, not visualization."""
    it = _item(task=Task.PIECE_ON_SQUARE)
    assert it is not None
    sq_name = it.prompt.split("standing on ")[-1].rstrip("?").strip()
    sq = chess.parse_square(sq_name)

    start = chess.Board(it.fen)
    end = chess.Board(it.fen)
    for san in it.prompt.split("head without moving the pieces: ")[1].split(
            ". What")[0].split():
        end.push(end.parse_san(san))
    assert start.piece_at(sq) != end.piece_at(sq), (
        "the asked square is unchanged, so the visible board answers it")


def test_a_line_that_changes_nothing_yields_no_item():
    """A null sequence cannot carry a visualization task."""
    assert _item(moves=()) is None


def test_a_material_task_is_only_built_when_something_is_captured():
    quiet = _item(moves=("e2e4", "e7e5", "g1f3", "b8c6"),
                  task=Task.MATERIAL_COUNT)
    assert quiet is None, "a quiet line has no material answer to find"

    capture = build_visualization_item(
        OPEN, ["Nxe5", "Nxe5"], item_id="t2", task=Task.MATERIAL_COUNT)
    assert capture is not None
    assert grade(capture, {"choice": capture.answers[0]})


def test_a_material_task_never_asks_for_a_total_piece_count():
    """A total is countable from the move list, so it measures nothing.

    The first version of this generator asked "how many pieces and pawns
    are left", and on real games EVERY item it produced was answerable
    by counting the `x` characters in the notation: 32 minus the number
    of captures. Asking for one colour's one piece type is different --
    `Bxe6` does not say whether a pawn or a bishop came off.
    """
    it = build_visualization_item(OPEN, ["Nxe5", "Nxe5"], item_id="t3",
                                  task=Task.MATERIAL_COUNT)
    assert it is not None
    assert "pieces and pawns" not in it.prompt
    assert "left on the board" not in it.prompt
    # It must name a side and a piece type.
    assert ("White" in it.prompt) or ("Black" in it.prompt)
    assert any(w in it.prompt for w in
               ("pawn", "knight", "bishop", "rook", "queen"))

    # And the answer must not be derivable from the capture count.
    captures = it.prompt.count("x")
    start = chess.Board(it.fen)
    total_after = chess.popcount(start.occupied) - captures
    assert it.answers[0] != str(total_after), (
        "the answer equals 'total minus captures', which the notation "
        "already gives away")


def test_a_piece_task_can_answer_empty_for_a_square_the_line_vacated():
    """Needed for coverage: short capture chains vacate more than they fill."""
    it = build_visualization_item(OPEN, ["Nxe5", "Nxe5"], item_id="t4",
                                  task=Task.PIECE_ON_SQUARE)
    assert it is not None
    board = chess.Board(it.fen)
    for san in ("Nxe5", "Nxe5"):
        board.push(board.parse_san(san))
    asked = it.prompt.split("standing on ")[-1].rstrip("?").strip()
    piece = board.piece_at(chess.parse_square(asked))
    expected = "empty" if piece is None else it.answers[0]
    assert it.answers == (expected,)
    assert grade(it, {"choice": expected})


# ------------------------------------------------------------- guard two
def test_a_piece_task_never_asks_about_the_final_moves_destination():
    """The notation names that square outright."""
    for moves in (("e2e4", "e7e5", "g1f3"),
                  ("e2e4", "e7e5", "g1f3", "b8c6"),
                  ("d2d4", "d7d5", "c2c4")):
        it = _item(moves=moves, task=Task.PIECE_ON_SQUARE)
        if it is None:
            continue
        board = chess.Board(it.fen)
        last = None
        for u in moves:
            last = chess.Move.from_uci(u)
            board.push(last)
        asked = it.prompt.split("standing on ")[-1].rstrip("?").strip()
        assert chess.parse_square(asked) != last.to_square, (
            "asked about the square the last move names")


def test_a_check_task_is_only_built_when_the_answer_is_yes():
    """Otherwise 'no' is free, since a non-checking line is the default."""
    quiet = _item(task=Task.IN_CHECK)
    assert quiet is None


# ------------------------------------------- the answer is exact, verified
def test_the_piece_answer_matches_an_independent_replay():
    it = _item(task=Task.PIECE_ON_SQUARE)
    assert it is not None
    board = chess.Board(it.fen)
    for san in it.prompt.split("the pieces: ")[1].split(". What")[0].split():
        board.push(board.parse_san(san))
    asked = it.prompt.split("standing on ")[-1].rstrip("?").strip()
    piece = board.piece_at(chess.parse_square(asked))
    expected = "%s %s" % ("white" if piece.color else "black",
                          {chess.PAWN: "pawn", chess.KNIGHT: "knight",
                           chess.BISHOP: "bishop", chess.ROOK: "rook",
                           chess.QUEEN: "queen",
                           chess.KING: "king"}[piece.piece_type])
    assert it.answers == (expected,)
    assert grade(it, {"choice": expected})
    assert not grade(it, {"choice": "white rook"}) or expected == "white rook"


# ------------------------------------------------------- shape and strata
def test_every_generated_item_passes_the_item_contract():
    for moves in (("e2e4", "e7e5", "g1f3"),
                  ("e2e4", "e7e5", "g1f3", "b8c6"),
                  ("d2d4", "d7d5", "c2c4", "e7e6")):
        it = _item(moves=moves)
        if it is None:
            continue
        assert validate_item(it) == [], validate_item(it)
        assert it.canonical_ids == (CG_VISUALIZATION,)
        assert it.form == ItemForm.CHOICE
        assert "python-chess" in it.verified_by
        assert it.limitations


def test_strata_carry_the_factual_keys_and_the_counted_features():
    """Mode and sequence length stratify; difficulty is stored, not scored.

    The denominator strata are factual only. Weighting the difficulty
    features into one stratum would be the uncalibrated judgement the
    ruling forbids, so they travel as independent counts beside them.
    """
    it = _item(moves=("e2e4", "e7e5", "g1f3"))
    assert it is not None
    keys = dict(it.strata)
    assert keys["mode"] == EvidenceMode.INDEPENDENT
    assert keys["plies"] == "3"
    assert keys["feature_sequence_length"] == "3"
    assert "feature_capture_transformations" in keys
    assert "complexity" not in keys
    assert ("stratified by representation mode and sequence length"
            in it.denominator_unit)


def test_difficulty_features_describe_the_line_not_the_players_result():
    """Difficulty derived from the resulting error would be circular.

    This replaces a test of a quiet/mixed/forcing bucket. The ruling
    forbids treating a hand-weighted score as calibrated, so the bucket
    is gone and the features are counted separately.
    """
    board = chess.Board(OPEN)
    feats = difficulty_features(board, [board.parse_san("Bb5")])
    assert feats["capture_transformations"] == 0
    cap = difficulty_features(chess.Board(OPEN),
                              [chess.Board(OPEN).parse_san("Nxe5")])
    assert cap["capture_transformations"] == 1


def test_a_sequence_outside_the_ply_window_is_refused():
    assert _item(moves=("e2e4",)) is None                  # below MIN_PLIES
    long_line = ["e2e4", "e7e5", "g1f3", "b8c6", "f1b5", "g8f6", "e1g1"]
    assert len(long_line) > MAX_PLIES
    assert _item(moves=long_line) is None


def test_an_illegal_sequence_is_refused_rather_than_truncated_into_an_item():
    assert _item(moves=("e2e4", "e2e4", "e2e4")) is None


def test_an_unparseable_position_is_refused():
    assert build_visualization_item("not a fen", ["e2e4", "e7e5"],
                                    item_id="x") is None


# ------------------------------------------------- modes stay separable
def test_the_mode_travels_so_b_and_c_evidence_stays_separate():
    for mode in (EvidenceMode.INDEPENDENT, EvidenceMode.TRANSFER):
        it = _item(mode=mode)
        assert it is not None
        assert dict(it.strata)["mode"] == mode
        assert it.mode == mode


def test_a_reviewed_game_position_is_marked_and_demoted():
    it = _item(previously_reviewed=True)
    assert it is not None
    assert it.previously_reviewed is True
    assert not it.is_novel
    assert it.effective_mode() == EvidenceMode.DIAGNOSTIC_REPLAY


def test_an_unreviewed_own_game_position_stays_independent():
    it = _item(previously_reviewed=False)
    assert it is not None
    assert it.is_novel
    assert it.effective_mode() == EvidenceMode.INDEPENDENT


# ----------------------------------------- guessing resistance of the bank
def test_no_single_answer_may_dominate_the_bank():
    """A bank answered correctly by one constant string measures nothing.

    The first real-game run produced six piece-location items whose
    answer was "empty" every time: short capture chains vacate more
    squares than they fill, so always answering "empty" would have
    scored 100 per cent. That is a validity failure, not bad luck.
    """
    from services.micro_assessment_items import (
        MAX_SHARE_OF_ONE_ANSWER, balance_bank,
    )

    class Fake:
        def __init__(self, n, ans):
            self.item_id = "i%d" % n
            self.answers = (ans,)

    all_same = [Fake(n, "empty") for n in range(12)]
    kept = balance_bank(all_same)
    assert len(kept) < len(all_same)
    assert len(kept) <= max(1, int(MAX_SHARE_OF_ONE_ANSWER * 12)) + 1

    mixed = [Fake(n, a) for n, a in enumerate(
        ["empty", "white rook", "black pawn", "empty", "white queen",
         "black knight", "empty", "white bishop", "black rook"])]
    kept = balance_bank(mixed)
    answers = [k.answers[0] for k in kept]
    assert answers.count("empty") <= 3
    # The informative ones all survive.
    assert "white rook" in answers and "black knight" in answers


def test_balance_keeps_order_so_uncertainty_still_decides():
    class Fake:
        def __init__(self, n, ans):
            self.item_id = "i%d" % n
            self.answers = (ans,)

    from services.micro_assessment_items import balance_bank
    items = [Fake(0, "white rook"), Fake(1, "empty"), Fake(2, "black pawn")]
    kept = balance_bank(items)
    assert [k.item_id for k in kept] == ["i0", "i1", "i2"]


# ------------------------------------- the outcome taxonomy from the ruling
def _vis_item(**kw):
    from services.micro_assessment_items import build_visualization_item
    return build_visualization_item(
        OPEN, ["Bb5", "a6", "Bxc6", "dxc6"], item_id="e1", **kw)


def test_the_outcome_taxonomy_orders_contamination_before_correctness():
    """A revealed answer can never be read as a success."""
    from services.micro_assessment_items import (
        VisOutcome, evaluate_visualization,
    )
    it = _vis_item()
    assert it is not None
    truth = it.answers[0]

    # Correct, but the resulting position had been shown.
    assert evaluate_visualization(it, {
        "submitted": True, "answer": truth, "revealed": True,
    }) == VisOutcome.CONTAMINATED

    # Correct, but hinted.
    assert evaluate_visualization(it, {
        "submitted": True, "answer": truth, "hint_level": 1,
    }) == VisOutcome.ASSISTED


def test_a_clean_correct_attempt_is_a_success_and_a_wrong_one_a_failure():
    from services.micro_assessment_items import (
        SCORING_OUTCOMES, VisOutcome, evaluate_visualization,
    )
    it = _vis_item()
    assert it is not None
    assert evaluate_visualization(it, {
        "submitted": True, "answer": it.answers[0]}) == VisOutcome.SUCCESS
    wrong = "white queen" if it.answers[0] != "white queen" else "black king"
    assert evaluate_visualization(it, {
        "submitted": True, "answer": wrong}) == VisOutcome.FAILURE
    assert VisOutcome.SUCCESS in SCORING_OUTCOMES
    assert VisOutcome.ASSISTED not in SCORING_OUTCOMES


def test_an_answer_outside_the_question_space_abstains_not_fails():
    """Typing a square when asked for a piece is a comprehension problem.

    Scoring it as a visualization failure would blame the player for a
    question he did not understand.
    """
    from services.micro_assessment_items import (
        VisOutcome, evaluate_visualization,
    )
    it = _vis_item()
    assert it is not None
    assert evaluate_visualization(it, {
        "submitted": True, "answer": "e4"}) == VisOutcome.ABSTAIN
    assert evaluate_visualization(it, {
        "submitted": True, "answer": "no idea"}) == VisOutcome.ABSTAIN


def test_missing_and_familiar_attempts_are_their_own_outcomes():
    from services.micro_assessment_items import (
        VisOutcome, evaluate_visualization,
    )
    it = _vis_item()
    assert evaluate_visualization(it, {"submitted": False}) == \
        VisOutcome.MISSING_DATA
    assert evaluate_visualization(it, {"submitted": True, "answer": ""}) == \
        VisOutcome.MISSING_DATA

    seen = _vis_item(previously_reviewed=True)
    assert evaluate_visualization(seen, {
        "submitted": True, "answer": seen.answers[0],
    }) == VisOutcome.INVALID_ITEM


def test_a_shortcuttable_item_is_invalid_whatever_the_player_did():
    from services.micro_assessment import AssessmentItem, ItemForm
    from services.micro_assessment_items import (
        VisOutcome, evaluate_visualization,
    )
    leaky = AssessmentItem(
        item_id="leak", purpose="probe", canonical_ids=("CG-15-12",),
        form=ItemForm.CHOICE, fen=OPEN, answers=("white knight",),
        verified_by="fixture", denominator_unit="one task",
        limitations="fixture",
        prompt="From the position shown, play these moves in your head "
               "without moving the pieces: Bb5 a6. What is then standing "
               "on f3? ")
    assert evaluate_visualization(leaky, {
        "submitted": True, "answer": "white knight",
    }) == VisOutcome.INVALID_ITEM


# -------------------------------- difficulty features, counted not weighted
def test_difficulty_features_are_counted_independently():
    from services.micro_assessment_items import difficulty_features
    board = chess.Board(OPEN)
    moves = [board.parse_san(s) for s in ("Bb5",)]
    feats = difficulty_features(chess.Board(OPEN), moves)
    for key in ("sequence_length", "distinct_moved_squares",
                "capture_transformations", "checks_in_line",
                "repeated_piece_moves", "squares_attack_gained",
                "squares_attack_lost", "pieces_on_board_at_start",
                "legal_moves_at_end"):
        assert key in feats, key
        assert isinstance(feats[key], int)
    assert feats["sequence_length"] == 1
    assert feats["capture_transformations"] == 0


def test_capture_transformations_are_counted():
    from services.micro_assessment_items import difficulty_features
    start = chess.Board(OPEN)
    moves = []
    probe = chess.Board(OPEN)
    for san in ("Bb5", "a6", "Bxc6", "dxc6"):
        mv = probe.parse_san(san)
        moves.append(mv)
        probe.push(mv)
    feats = difficulty_features(start, moves)
    assert feats["sequence_length"] == 4
    assert feats["capture_transformations"] == 2


def test_no_hand_weighted_complexity_bucket_survives_in_the_strata():
    """The ruling forbids treating a weighted score as calibrated.

    An earlier version put quiet/mixed/forcing in the strata and used it
    as a difficulty stratum. The weights were mine and nothing had
    validated them.
    """
    it = _vis_item()
    assert it is not None
    keys = dict(it.strata)
    assert "complexity" not in keys
    for value in keys.values():
        assert value not in ("quiet", "mixed", "forcing")
    # The factual strata remain, and the features are stored beside them.
    assert keys["mode"] and keys["plies"]
    assert any(k.startswith("feature_") for k in keys)
    assert keys["feature_capture_transformations"] == "2"
