"""CG-08-21 had never been able to fire in production.

`shape_detectors.detect_clearance_for_attack` opens with
`board.copy(); board.pop()`, because it reconstructs the position before
the move to see which line opened, and returns [] when the pop raises.
Production builds the MoveContext from `chess.Board(fen_before)`, whose
move stack is empty, and the shared `shapes` list is
`detect_all_shapes(ctx.board)` — so the pop always raised and the row
answered nothing on every decision it has ever seen.

Proved on three puzzles Lichess labels `clearance`: the same position
yields one shape with a one-move stack and zero without it. Two of them
are the fixtures below.

`ctx.after_board` is `board.copy(stack=False)` then `push(move)`, so it
carries exactly the one move the detector needs to pop. The row reads
that instead of the shared list.

MEASURED THROUGH THE BUS, on contexts built from a FEN the way
production builds them:

    clearance                        19.0% of 400   (was 1.5%)
    all 13,058 real decisions         1.26%
    sacrifice, not labelled clearance 14.0% of 400

The last number is a real limitation and is recorded rather than
hidden: 19.0% against 14.0% means the row cannot separate a clearance
from a sacrifice in general. That is the detector's definition, which
this change does not touch — it only stops the row being silent.
"""

import os
import sys

import chess

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import detector_catalogue                        # noqa: E402,F401
from services.detector_bus import (MoveContext,                # noqa: E402
                                   registry, run_move_detectors)
from services.shape_detectors import (detect_clearance_for_attack,  # noqa: E402
                                      detect_all_shapes)

# Labelled `clearance`, solver plays Nf6xd5, opening the f7 queen's file.
FIRST = ("3rkb1r/pQp2qp1/3p1n1p/3Np2P/2PnP1P1/3B4/PP3P2/R1B1K2R b KQk - 1 16",
         "f6d5")
# Labelled `clearance`, solver plays Nd5xf6, opening the b3 queen's line.
SECOND = ("rn1qkb1r/1p2p1pp/p4p2/1bpNN3/8/1Q6/PPPP1PPP/R1B1K2R w KQkq - 0 10",
          "d5f6")


def _fires(fen, uci):
    """Through the bus, on a context built the way production builds it:
    from a FEN, with no move stack."""
    board = chess.Board(fen)
    assert board.is_valid(), fen
    assert not board.move_stack, "the fixture must have no stack"
    move = chess.Move.from_uci(uci)
    assert move in board.legal_moves, "%s is not legal in %s" % (uci, fen)
    out = run_move_detectors(MoveContext(board=board, move=move, row={}),
                             only=["CG-08-21"])
    assert not out["errors"], out["errors"]
    return (out["fired"] or {}).get("CG-08-21")


def test_the_row_needs_the_after_board_and_says_so():
    spec = registry()["CG-08-21"]
    assert "after_board" in spec.needs


def test_it_fires_on_a_labelled_clearance_from_a_bare_fen():
    got = _fires(*FIRST)
    assert got and got["pattern_id"] == "clearance_for_attack"
    assert got["on_played_move"] is True
    assert got["executing_move"] == "f6d5"
    assert got["cleared_for"] == "queen"


def test_it_fires_on_a_second_labelled_clearance():
    got = _fires(*SECOND)
    assert got and got["cleared_for"] == "queen"


def test_the_detector_itself_is_blind_without_the_move_on_the_stack():
    """THE REGRESSION. This is what made the row silent, and it is a
    property of the detector, not of the adapter: strip the stack from
    the identical position and it sees nothing."""
    board = chess.Board(FIRST[0])
    with_stack = board.copy(stack=False)
    with_stack.push(chess.Move.from_uci(FIRST[1]))
    assert len(with_stack.move_stack) == 1
    hits = [h for h in detect_clearance_for_attack(with_stack)
            if str(h.get("pattern_id")) == "clearance_for_attack"]
    assert len(hits) == 1

    stripped = chess.Board(with_stack.fen())
    assert not stripped.move_stack
    assert [h for h in detect_clearance_for_attack(stripped)
            if str(h.get("pattern_id")) == "clearance_for_attack"] == []


def test_the_shared_shapes_list_still_cannot_see_it():
    """Why the row needed its own adapter rather than a change to the
    shared list: `detect_all_shapes(ctx.board)` is what every other
    shape row reads, and ctx.board has no stack by construction."""
    board = chess.Board(FIRST[0])
    assert not [s for s in detect_all_shapes(board)
                if str(s.get("pattern_id")) == "clearance_for_attack"]


def test_an_ordinary_opening_move_clears_nothing():
    assert _fires("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w - - 0 1",
                  "g1f3") is None
