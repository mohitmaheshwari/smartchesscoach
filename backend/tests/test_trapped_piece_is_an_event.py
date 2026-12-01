"""CG-08-24 asks what the move did, because the census was blind.

`shape_detectors.detect_no_safe_square` reads a stuck piece off the
board. Measured on 400 puzzles Lichess labels `trappedPiece`, it raised
a shape on 0.5% of them and named the played move on 0.0% — the same
defect that took CG-08-09 off its census.

Four readings of "trapped" were measured on the same labelled sets
BEFORE one was chosen, because the obvious definition is badly
confounded. In a mating attack every enemy piece move loses material,
so "every move of this piece loses" reads the position collapsing
rather than the piece being caught:

    reading                                 trapped  mateIn2  all play
    every move of the piece loses             83.2%    31.6%    30.26%
    + not a mate, loses >= MIN_TACTIC_GAIN    72.4%     0.0%    11.87%
    + the piece is under attack               41.2%     0.0%     2.60%

The third is what shipped. Requiring the attack costs recall and buys
discrimination, and a piece is often trapped first and attacked after,
so the row under-claims — the right direction for something that has to
earn a grade.

MEASURED THROUGH THE BUS after the re-point, on contexts built from a
FEN the way production builds them:

    lichess:trappedPiece                n=250    57.2%
    lichess:mateIn2, not trapped        n=250     0.0%
    lichess:hangingPiece, not trapped   n=250     5.6%
    all 13,058 real decisions                     3.38%

16.9x enrichment over its own base rate. Still far from the caption bar
(0.95 recall), so the row stays shadow.

All three positives below are real labelled puzzles, and all three are
queen traps, which is the motif's classic form.
"""

import os
import sys

import chess

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import detector_catalogue                        # noqa: E402,F401
from services.detector_bus import (MoveContext,                # noqa: E402
                                   registry, run_move_detectors)
from services.tactic_event_facts import trapped_after_move     # noqa: E402


def _verdict(fen, uci):
    board = chess.Board(fen)
    assert board.is_valid(), fen
    assert not board.move_stack, "production builds from a FEN"
    move = chess.Move.from_uci(uci)
    assert move in board.legal_moves, "%s is not legal in %s" % (uci, fen)
    out = run_move_detectors(MoveContext(board=board, move=move, row={}),
                             only=["CG-08-24"])
    assert not out["errors"], out["errors"]
    return (out["fired"] or {}).get("CG-08-24")


def test_the_row_reads_the_event_and_not_the_census():
    spec = registry()["CG-08-24"]
    assert spec.quality_id == "motif:trapped_piece"
    assert "after_board" in spec.needs


def test_a_rook_lift_that_traps_the_queen_on_f2():
    """Labelled trappedPiece. Re1-e2 attacks the black queen on f2,
    which has no square that does not cost at least a rook."""
    got = _verdict("r4rk1/1pp3p1/1pn1p2p/3pp3/1P2P3/P2P1N1n/2PQ1qPB/"
                   "R3R2K w - - 0 20", "e1e2")
    assert got and got["mechanism"] == "trapped_piece"
    assert got["squares"] == ["f2"]
    assert got["trapped"][0]["loses_cp"] >= 300
    assert got["on_played_move"] is True


def test_a_pawn_push_that_traps_the_queen_on_c5():
    """Labelled trappedPiece. b7-b6 hits the white queen on c5."""
    got = _verdict("r3r1k1/pp3ppp/2p4q/2Qn4/2BPp3/P3P3/1P3PPP/"
                   "2R2RK1 b - - 7 18", "b7b6")
    assert got and got["squares"] == ["c5"]


def test_a_bishop_move_that_traps_the_queen_on_h4():
    """Labelled trappedPiece. Be3-g5 hits the black queen on h4."""
    got = _verdict("r4r2/1p2ppbk/p2p2p1/2pPn2n/2P1P2q/PP2BP2/2B1N1Q1/"
                   "R4RK1 w - - 3 22", "e3g5")
    assert got and got["squares"] == ["h4"]


def test_a_piece_that_is_not_attacked_is_not_trapped():
    """The condition that bought the discrimination. Requiring the
    attack is what took the reading from 11.87% of all real decisions
    to 2.60%, and it is why a collapsing position no longer reads as a
    trapped piece."""
    board = chess.Board("r4rk1/1pp3p1/1pn1p2p/3pp3/1P2P3/P2P1N1n/"
                        "2PQ1qPB/R3R2K w - - 0 20")
    caught = trapped_after_move(board, chess.Move.from_uci("e1e2"))
    for square, _ in caught:
        after = board.copy(stack=False)
        after.push(chess.Move.from_uci("e1e2"))
        assert after.attackers(chess.WHITE, square), \
            "%s was reported trapped without being attacked" % \
            chess.square_name(square)


def test_a_mate_score_is_not_a_trapped_piece():
    """THE CONFOUND, as a control. Scholar's mate: every black piece is
    about to be mated, not trapped, and the row must stay silent. The
    reading without this exclusion fired on 31.6% of mateIn2 puzzles."""
    got = _verdict("r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5Q2/PPPP1PPP/"
                   "RNB1K1NR w kq - 4 4", "f3f7")
    assert got is None


def test_an_opening_move_traps_nothing():
    assert _verdict("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w - - 0 1",
                    "g1f3") is None


def test_a_pawn_is_never_reported_as_trapped():
    """Pawns are excluded by name: a pawn with no move is blocked, which
    is CG-12's territory, not a trapped piece."""
    board = chess.Board("4k3/8/8/8/8/8/4P3/4K3 w - - 0 1")
    assert trapped_after_move(board, chess.Move.from_uci("e2e4")) == ()
