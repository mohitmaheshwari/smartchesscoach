"""CG-08-09 reads the prover, not the position census.

Two skewer implementations exist in this repository and the row was
wired to the weaker one. Measured on 400 puzzles Lichess labels
`skewer`, which nobody here wrote:

    shape_detectors.detect_skewer              7.5%
      ...and it named the played move on        0.0%
    aligned_tactic_puzzle_proof
      .verify_created_alignment                64.8%

opportunity_gate.shape_of_best_move says why in its own docstring: a
created alignment is "invisible to the shape detectors". detect_skewer
reads a skewer STANDING on the board, so it cannot see one the move is
about to make, and it never names the move that made it -- which is why
the 0.0% column matters more than the 7.5%.

The same measurement run on `pin` goes the other way: 51.0% for the
static detector against 24.8% for the prover, because a pin puzzle is
usually about exploiting a pin that already stands. So CG-08-07 stays
where it is. One measurement, two rows, opposite answers.

Both positives below are real labelled puzzles.
"""

import os
import sys

import chess

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import detector_catalogue                        # noqa: E402,F401
from services.detector_bus import (MoveContext,                # noqa: E402
                                   registry, run_move_detectors)


def _verdict(fen, uci):
    board = chess.Board(fen)
    assert board.is_valid(), fen
    move = chess.Move.from_uci(uci)
    assert move in board.legal_moves, "%s is not legal in %s" % (uci, fen)
    out = run_move_detectors(MoveContext(board=board, move=move, row={}),
                             only=["CG-08-09"])
    assert not out["errors"], out["errors"]
    return (out["fired"] or {}).get("CG-08-09")


def test_the_row_is_served_by_the_prover_and_not_the_shape_census():
    spec = registry()["CG-08-09"]
    assert spec.quality_id == "alignment:skewer"


def test_a_rook_check_that_skewers_the_king_onto_a_rook():
    """Labelled skewer, rating 1794. Rd1+ puts the rook on d1 behind the
    king on d4 with the rook on d7 beyond it."""
    got = _verdict("8/3r3p/Pb6/1P3p2/1n1k4/4p1P1/4K2P/2R5 w - - 0 45",
                   "c1d1")
    assert got and got["kind"] == "skewer"
    assert got["on_played_move"] is True
    assert got["proof"]["attacker_square"] == "d1"
    assert got["proof"]["front_square"] == "d4"
    assert got["proof"]["rear_square"] == "d7"


def test_a_rook_check_that_skewers_the_king_onto_a_bishop():
    """Labelled skewer, rating 956. Rg7+ along the seventh rank: king on
    e7 in front, bishop on b7 behind."""
    got = _verdict("r5R1/pb2k3/1p2p3/5p2/1PP3p1/3B2P1/2P4P/6K1 w - - 2 32",
                   "g8g7")
    assert got and got["proof"]["front_square"] == "e7"
    assert got["proof"]["rear_square"] == "b7"


def test_the_row_is_attributed_by_construction():
    """The prover takes the move as an ARGUMENT, which is the whole
    reason it can be attributed: there is no step that infers afterwards
    which move a standing shape belongs to. detect_skewer named the
    played move on 0 of 400 labelled positions."""
    got = _verdict("8/3r3p/Pb6/1P3p2/1n1k4/4p1P1/4K2P/2R5 w - - 0 45",
                   "c1d1")
    assert got["executing_move"] == "c1d1"


def test_an_ordinary_developing_move_creates_no_skewer():
    assert _verdict(
        "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w - - 0 1",
        "g1f3") is None


def test_a_skewer_that_was_already_there_is_not_one_this_move_made():
    """The row claims the MOVE created the alignment.

    Rh1 already looks through the queen on h5 to the rook on h8. White
    plays a3, which has nothing to do with it, and the row stays silent
    -- a standing shape is not an event, which is the whole reason the
    row moved off the census.

    The first attempt at this control put the rook back on d1 in the
    fixture's own position, which is illegal: that rook checks the black
    king, so white cannot be to move."""
    got = _verdict("4k2r/8/8/7q/8/8/P7/4K2R w - - 0 1", "a2a3")
    assert got is None
