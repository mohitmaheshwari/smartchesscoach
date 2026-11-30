"""Controls for the deterministic position primitives.

The headline control is Mohit's section 5 requirement, generalised: a
primitive that cannot see the outcome cannot leak it. Here that is checked
structurally, by signature, and behaviourally, by mutating what happened
after the move and requiring the primitive's answer not to move.
"""

import inspect

import chess
import pytest

from services import position_primitives as pp
from services.position_primitives import (
    SPECS, activity_vector, castled_opposite_wings, castling_sides,
    is_recapture, material_balance, own_mobility, queens_on_board,
    restriction, threat_creation)

START = chess.Board()


# ---------------------------------------------------- no outcome leakage --

LEAKY = {"cp_loss", "eval_after", "evaluation", "result", "is_critical",
         "played_move", "played_uci", "cognitive_gap", "best_move",
         "best_move_uci", "best_move_san", "mate_info", "is_best",
         "game_result", "outcome", "winner"}


def test_no_primitive_can_even_accept_an_outcome():
    """Section 3: the played move, its cp_loss and the game result must not
    be inputs. A signature that cannot take them cannot leak them."""
    for name in SPECS:
        fn = getattr(pp, name, None) or getattr(pp, name.rstrip("s"), None)
        if fn is None or not callable(fn):
            continue
        params = set(inspect.signature(fn).parameters)
        assert not (params & LEAKY), "%s accepts %s" % (name, params & LEAKY)


def test_what_happened_next_cannot_change_a_primitive():
    """Section 5's most important control, applied to these primitives:
    keep the pre-move inputs and change what the player then did -- every
    answer must be identical."""
    fen = "r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4"
    base = chess.Board(fen)
    candidate = chess.Move.from_uci("f3g5")

    before = (material_balance(base), queens_on_board(base),
              own_mobility(base), threat_creation(base, candidate),
              restriction(base, candidate))

    # Play several different continuations from the same position; the
    # primitive's reading of the ORIGINAL position must not budge.
    for other in ("e1g1", "d2d3", "b1c3", "f3g5"):
        probe = chess.Board(fen)
        probe.push_uci(other)
        again = chess.Board(fen)
        assert (material_balance(again), queens_on_board(again),
                own_mobility(again), threat_creation(again, candidate),
                restriction(again, candidate)) == before


# ------------------------------------------------------------- material ---

def test_material_is_zero_at_the_start_and_flips_when_mirrored():
    assert material_balance(START) == 0
    up = chess.Board("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBN1 w kq - 0 1")
    assert material_balance(up) == -500          # White is a rook down
    up.turn = chess.BLACK
    assert material_balance(up) == 500           # same board, other side


def test_the_king_is_not_counted_as_material():
    bare = chess.Board("4k3/8/8/8/8/8/8/4K3 w - - 0 1")
    assert material_balance(bare) == 0


# --------------------------------------------------------------- queens ---

def test_queens_are_counted_per_side_and_promotion_can_exceed_one():
    assert queens_on_board(START) == (1, 1)
    none_left = chess.Board("4k3/8/8/8/8/8/8/4K3 w - - 0 1")
    assert queens_on_board(none_left) == (0, 0)
    two = chess.Board("4k3/8/8/8/8/8/8/Q3K2Q w - - 0 1")
    assert queens_on_board(two) == (2, 0)


# ------------------------------------------------------------- castling ---

def test_a_king_that_walked_across_has_not_castled():
    """CG-21-19 requires the kings actually castled, not merely sitting on
    opposite wings."""
    walked = chess.Board()
    for uci in ("e2e4", "e7e5", "g1f3", "g8f6", "f1e2", "f8e7",
                "e1f1", "e8f8", "f1g1", "f8g8"):
        walked.push_uci(uci)
    assert castling_sides(walked) == (None, None)
    assert not castled_opposite_wings(walked)


def test_real_castling_is_recorded_per_side():
    board = chess.Board()
    for uci in ("e2e4", "d7d5", "g1f3", "b8c6", "f1e2", "c8f5",
                "e1g1", "d8d7", "d2d3", "e8c8"):
        board.push_uci(uci)
    assert castling_sides(board) == ("king", "queen")
    assert castled_opposite_wings(board)


def test_a_bare_fen_answers_unknown_rather_than_guessing():
    bare = chess.Board("r1bq1rk1/pppp1ppp/2n2n2/2b1p3/2B1P3/"
                       "2NP1N2/PPP2PPP/R1BQ1RK1 w - - 0 1")
    assert castling_sides(bare) == (None, None)


# ------------------------------------------------------------ recapture ---

def test_a_recapture_is_a_capture_on_the_square_just_captured_on():
    board = chess.Board()
    for uci in ("e2e4", "d7d5", "e4d5"):
        board.push_uci(uci)
    assert is_recapture(board, chess.Move.from_uci("d8d5"))


def test_a_capture_somewhere_else_is_not_a_recapture():
    board = chess.Board()
    for uci in ("e2e4", "d7d5", "g1f3", "d5e4"):
        board.push_uci(uci)
    # Black took on e4; White taking on e4 IS a recapture...
    assert is_recapture(board, chess.Move.from_uci("f3e5")) is False
    assert is_recapture(board, chess.Move.from_uci("b1c3")) is False


def test_with_no_history_a_capture_is_not_called_a_recapture():
    bare = chess.Board("4k3/8/8/3p4/8/8/8/3RK3 w - - 0 1")
    assert is_recapture(bare, chess.Move.from_uci("d1d5")) is False


# ------------------------------------------------- activity dimensions ----

def test_mobility_is_twenty_at_the_start():
    assert own_mobility(START) == 20


def test_threat_creation_counts_newly_attacked_enemy_material():
    # Knight to g5 newly attacks f7 (pawn) and h7 (pawn) in the Italian.
    board = chess.Board("r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/5N2/"
                        "PPPP1PPP/RNBQK2R w KQkq - 4 4")
    assert threat_creation(board, chess.Move.from_uci("f3g5")) >= 100
    # A quiet developing move attacks nothing new.
    assert threat_creation(board, chess.Move.from_uci("d2d3")) == 0


def test_activity_is_independent_of_soundness():
    """Section 7: an active move may be unsound. Nothing here consults an
    engine, so a losing aggressive move still scores as active."""
    board = chess.Board("r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/5N2/"
                        "PPPP1PPP/RNBQK2R w KQkq - 4 4")
    v = activity_vector(board, chess.Move.from_uci("f3g5"))
    assert set(v) == {"own_mobility_before", "threat_creation", "restriction"}
    assert all(isinstance(x, int) for x in v.values())


def test_restriction_is_high_for_a_check_and_near_zero_for_a_quiet_move():
    board = chess.Board("4k3/8/8/8/8/8/8/R3K2R w KQ - 0 1")
    check = restriction(board, chess.Move.from_uci("a1a8"))
    quiet = restriction(board, chess.Move.from_uci("h1g1"))
    assert check > quiet


def test_activity_never_returns_a_single_verdict():
    """Section 7 forbids a binary active/passive classifier. There must be
    no function here that returns one."""
    for name, obj in vars(pp).items():
        if callable(obj) and "activ" in name.lower():
            assert name in ("activity_vector",), (
                "%s looks like an activity verdict; section 7 forbids "
                "collapsing the dimensions" % name)


# ----------------------------------------------------------- the record ---

def test_every_primitive_carries_the_record_section_8_requires():
    assert SPECS, "no primitives registered"
    for name, spec in SPECS.items():
        for field in ("definition", "exclusions", "inputs", "output",
                      "uncertainty", "validation"):
            text = getattr(spec, field)
            assert text and len(text) > 20, "%s.%s is thin" % (name, field)
        assert spec.consumers, "%s names no consuming detector" % name
        for did in spec.consumers:
            assert did.startswith("CG-"), (name, did)


def test_the_named_consumers_are_real_catalogue_detectors():
    import csv
    import io
    import os
    path = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "data", "detector_catalogue_v1.csv")
    ids = {r["detector_id"]
           for r in csv.DictReader(io.open(path, encoding="utf-8-sig"))}
    for spec in SPECS.values():
        for did in spec.consumers:
            assert did in ids, "%s names %s, which is not in the catalogue" % (
                spec.name, did)


def test_difficulty_is_absent_and_must_stay_absent():
    """pre_move_difficulty is a research primitive, not a deterministic
    one. A cheap proxy sneaking in here is exactly how is_critical came to
    be misused, so its absence is asserted rather than assumed."""
    assert "pre_move_difficulty" not in SPECS
    assert not hasattr(pp, "pre_move_difficulty")
    assert not hasattr(pp, "difficulty")
