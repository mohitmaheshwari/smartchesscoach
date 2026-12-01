"""A move detector can be given the previous move. None ever could be.

Found while reading what Lichess labels `intermezzo`: seven of eight
sampled solutions are a capture inserted BEFORE resolving a recapture,
which is a claim about what came immediately before and cannot be read
off one position.

`shape_detectors.detect_in_between_move` has existed all along and is
unreachable through the bus. Measured on a labelled intermezzo position
-- r2q1rk1/pppB1ppp/8/3pP3/3n4/5N2/PP1Q1PPP/R4RK1 b, where white has
just taken on d7 and the solution is Nxf3+ before recapturing:

    detect_in_between_move(board, prev=Bxd7)   2 shapes
    detect_in_between_move(board, prev=None)   0 shapes
    detect_all_shapes(board), as the bus calls it
                                               0 in_between_move shapes

and production builds the MoveContext from chess.Board(fen_before),
whose move stack is empty. No catalogue row claims in_between_move, so
nothing on the board was mis-stated -- but CG-08-20 Zwischenzug could
not have been built at all.

The change is additive on purpose. The `shapes` property still calls
detect_all_shapes with the board alone, so no caption or decryption
consumer of that list sees a new pattern_id appear
([[feedback_default_off_can_still_ship_live_changes]]). A row that wants
history declares the need and reads ctx.prev_move.
"""

import os
import sys

import chess

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.detector_bus import (DetectorSpec, MoveContext,   # noqa: E402
                                   NEEDS, register, registry,
                                   run_move_detectors)
from services.shape_detectors import (detect_all_shapes,        # noqa: E402
                                      detect_in_between_move)

INTERMEZZO = "r2q1rk1/pppB1ppp/8/3pP3/3n4/5N2/PP1Q1PPP/R4RK1 b - - 0 14"
PREV = "h3d7"          # white has just taken on d7; only to_square is read
PLAYED = "d4f3"        # Nxf3+, the in-between move


def test_prev_move_is_a_declarable_need():
    assert "prev_move" in NEEDS


def test_have_says_no_when_the_caller_did_not_supply_one():
    """It cannot be computed from one position, so `have` must answer
    False rather than lazily invent something: a row that needs history
    has to be SKIPPED, not told no."""
    board = chess.Board()
    ctx = MoveContext(board=board, move=chess.Move.from_uci("e2e4"))
    assert ctx.have("prev_move") is False


def test_have_says_yes_when_it_is_supplied():
    board = chess.Board()
    ctx = MoveContext(board=board, move=chess.Move.from_uci("e2e4"),
                      prev_move=chess.Move.from_uci("g1f3"))
    assert ctx.have("prev_move") is True


def test_a_row_that_needs_history_is_skipped_with_a_reason_without_it():
    register(DetectorSpec(
        detector_id="CG-TEST-PREV", name="history probe",
        quality_id="behaviour:test_prev",
        fn=lambda ctx: {"saw": ctx.prev_move.uci()},
        needs=frozenset({"prev_move"})))
    try:
        board = chess.Board(INTERMEZZO)
        move = chess.Move.from_uci(PLAYED)

        blind = run_move_detectors(
            MoveContext(board=board, move=move, row={}),
            only=["CG-TEST-PREV"])
        assert "CG-TEST-PREV" in blind["skipped"]
        assert "prev_move" in blind["skipped"]["CG-TEST-PREV"]
        assert not blind["fired"]

        seeing = run_move_detectors(
            MoveContext(board=board, move=move, row={},
                        prev_move=chess.Move.from_uci(PREV)),
            only=["CG-TEST-PREV"])
        assert seeing["fired"]["CG-TEST-PREV"]["saw"] == PREV
    finally:
        registry().pop("CG-TEST-PREV", None)


def test_the_in_between_detector_needs_the_previous_move_to_say_anything():
    """THE MEASUREMENT THAT MOTIVATED THE FIELD, as a regression."""
    board = chess.Board(INTERMEZZO)
    assert board.is_valid()
    with_prev = detect_in_between_move(board, chess.Move.from_uci(PREV))
    assert len(with_prev) == 2
    assert any(str(s.get("executing_move")) == PLAYED for s in with_prev)
    assert detect_in_between_move(board, None) == []


def test_the_shapes_list_is_deliberately_unchanged():
    """detect_all_shapes is still called with the board alone, so no
    existing consumer of the shapes list sees in_between_move appear.
    Feeding prev_move in here would ship a live change to the caption
    and decryption paths, which is a separate decision."""
    board = chess.Board(INTERMEZZO)
    shapes = detect_all_shapes(board)
    assert not [s for s in shapes
                if str(s.get("pattern_id")) == "in_between_move"]
