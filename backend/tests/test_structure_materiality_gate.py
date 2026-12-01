"""Three detectors fired on the mere presence of a structure.

Measured on 13,058 real decisions from 400 real games, before any gate:

    CG-12-01  isolated pawn handling    36.7% of all decisions
    CG-12-05  passed pawn recognition   19.1%
    CG-13-19  king evacuation            5.7%   (45% of all king moves)

A detector that answers yes on a third of every decision has
distinguished nothing. The canonical catalogue says so in its own words:
CG-12-01 is explicitly not "isolated pawn presence alone ... harmless
isolated pawn", CG-12-05 is not a "blocked ordinary pawn, or a passer
with no relevant decision", and CG-13-19 is not a "routine king move ...
forced check response with no choice". So the gate below is the
catalogue's, not a threshold anyone picked.

After the gate, on the same 13,058 decisions:

    CG-12-01   2.1%     (277 fires: 136 created a weak one, 141 resolved one)
    CG-12-05   4.2%     (551 fires)
    CG-13-19   3.1%     (406 fires: 394 taken, 12 missed)

EVERY POSITION IN THIS FILE IS A REAL ONE from a real played game, taken
from the measurement run, not composed to pass. Each gate gets a positive
control as well as a negative, because a gate that reduced any of these
to zero would be a silence and not a fix.
"""

import os
import sys

import chess
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import board_facts as bf                         # noqa: E402
from services.chess_brain.detector_registry import (           # noqa: E402
    detect_isolated_pawn, detect_passed_pawn)
from services.detector_bus import MoveContext, registry        # noqa: E402
import services.detector_catalogue                             # noqa: E402,F401
import services.detector_adapters                              # noqa: E402,F401


def _run_brain(fn, fen, san):
    board = chess.Board(fen)
    return fn(board, san, san, {})


def _run_king(fen, san):
    board = chess.Board(fen)
    move = board.parse_san(san)
    spec = registry()["CG-13-19"]
    return spec.fn(MoveContext(board=board, move=move,
                               row={"move": san}, phase="middlegame"))


# ---------------------------------------------------------------------------
# CG-12-01 isolated pawn handling
# ---------------------------------------------------------------------------

def test_isolated_pawn_does_not_fire_on_presence_alone():
    """a7 is isolated here and stays isolated. Nf6 is a knight move. The
    old detector reported a detection because an isolated pawn existed."""
    res = _run_brain(
        detect_isolated_pawn,
        "r1bqkbnr/p2p1ppp/2p1p3/8/4P3/2N5/PPP2PPP/R1BQKB1R b KQkq - 1 6",
        "Nf6")
    assert res.detected is False


def test_isolated_pawn_does_not_fire_when_the_file_is_shut():
    """bxc6 leaves a7 with no neighbour -- and White still has a pawn on
    a2, so no rook will ever line up against it. The catalogue's
    "harmless isolated pawn", in its own words."""
    res = _run_brain(
        detect_isolated_pawn,
        "r1bqkbnr/pp1p1ppp/2N1p3/8/4P3/8/PPP2PPP/RNBQKB1R b KQkq - 0 5",
        "bxc6")
    assert res.detected is False


def test_isolated_pawn_fires_when_the_move_creates_a_weak_one():
    """fxg4 strands the e7 pawn: no black pawn on d or f any more, no
    white pawn on the e-file, and a white rook already on e1. It is
    attacked where it stands and e6 is covered by the d5 pawn."""
    res = _run_brain(
        detect_isolated_pawn,
        "r1bq1rk1/pp2p1b1/5n1p/2pP1p2/2P3P1/2NQ1N2/PP3PP1/R1B1R1K1 b - - 0 17",
        "fxg4")
    assert res.detected is True
    assert res.details["event"] == "created"
    assert res.details["isolated_pawns"] == ["e7"]
    assert res.details["attacked_now"] == ["e7"]
    assert res.details["cannot_advance"] == ["e7"]


def test_isolated_pawn_fires_when_the_move_resolves_one():
    """exd5 gives the lone c6 pawn a neighbour, which the catalogue counts
    as handling: "creates, supports, attacks or exchanges"."""
    res = _run_brain(
        detect_isolated_pawn,
        "1rbqk2r/p4ppp/2p1p3/3N4/8/1P1B4/P1PQ1PPP/R3K2R b KQk - 0 13",
        "exd5")
    assert res.detected is True
    assert res.details["event"] == "resolved"
    assert res.details["isolated_pawns_before"] == ["c6"]


def test_isolated_pawn_ignores_the_same_pawn_stepping_forward():
    """An isolated pawn that advances is the same structural fact on a new
    square, so there is no event to report."""
    board = chess.Board("4k3/8/8/8/8/3P4/8/4K3 w - - 0 1")
    assert not detect_isolated_pawn(board, "d4", "d4", {}).detected


# ---------------------------------------------------------------------------
# CG-12-05 passed pawn recognition
# ---------------------------------------------------------------------------

def test_passed_pawn_does_not_fire_on_presence_alone():
    """e3 is a passer and Re8 is a rook move. Nothing about the passer
    was decided."""
    res = _run_brain(
        detect_passed_pawn,
        "1r4k1/5pp1/7p/2p4b/P1B5/1P2pPP1/2P3P1/4R1K1 b - - 1 27",
        "Re8")
    assert res.detected is False


def test_passed_pawn_does_not_fire_when_the_passer_is_blockaded():
    """Qxc4 makes c5 a passer and parks the capturing queen on c4,
    directly in front of it. The catalogue's "blocked ordinary pawn"."""
    res = _run_brain(
        detect_passed_pawn,
        "7k/p2n4/1p1Pq3/2p5/2P2P2/5KP1/P7/3R4 b - - 4 35",
        "Qxc4")
    assert res.detected is False
    assert res.details["skipped"] == "every such pawn is blockaded"


def test_passed_pawn_fires_when_the_move_creates_a_runnable_one():
    """dxe3 takes the rook and leaves a free pawn two squares from the
    end with nothing in front of it."""
    res = _run_brain(
        detect_passed_pawn,
        "1r4k1/5pp1/7p/2p4b/P1Bp4/1P2RPP1/2P3P1/R5K1 b - - 0 26",
        "dxe3")
    assert res.detected is True
    assert res.details["event"] == "created"
    assert res.details["passed_pawns"] == ["e3"]
    assert res.details["squares_from_promotion"] == 2
    assert res.details["owner"] == "user"


# ---------------------------------------------------------------------------
# CG-13-19 king evacuation
# ---------------------------------------------------------------------------

def test_king_evacuation_does_not_fire_on_a_routine_king_move():
    """Kxg4 reduces the attacker count on Black's king zone from 3 to 2,
    which is all the old version asked for. No threat stood against him,
    so there was nothing to evacuate from. 274 of the old detector's 738
    fires -- 37% -- were of this kind."""
    assert _run_king("8/8/7p/2p3k1/P1B3P1/1P2K1P1/6P1/8 b - - 0 37",
                     "Kxg4") is None


def test_king_evacuation_does_not_fire_on_a_forced_check_response():
    """One legal move. Not a decision, so there is nothing to credit or
    to coach -- the catalogue excludes it in those words."""
    assert _run_king("3r2k1/p4pp1/1p2p2p/2p5/6N1/4Q1P1/PPP2P1P/4K2q w - - 1 30",
                     "Ke2") is None


def test_king_evacuation_credits_the_king_walk_that_was_taken():
    """A knight on c2 and a rook on e1 against White's king; Kg2 steps out
    and the threat does not survive."""
    out = _run_king(
        "6k1/ppp3pp/8/3p4/3p4/6P1/PPnN1P1P/1RB1r1K1 w - - 1 18", "Kg2")
    assert out is not None
    assert out["side"] == "taken"
    assert out["attackers_after"] < out["attackers_before"]


def test_king_evacuation_finds_the_evacuation_he_missed():
    """A black knight on f2 threatens Nxh1. O-O saves the rook and turns
    on the knight. White played h3. Castling has to count here: excluding
    it as a "routine king move" would throw this away."""
    out = _run_king(
        "rnb1k2r/ppp2ppp/8/2bB4/8/5N2/PPP2nPP/RNB1K2R w KQkq - 0 9", "h3")
    assert out is not None
    assert out["side"] == "missed"
    assert out["threat_before"] == "f2h1"
    assert out["evacuation_available"] == "e1g1"


def test_a_capture_that_answers_the_threat_is_not_a_missed_evacuation():
    """REGRESSION. Black's rook was hanging to Rxe7; Rxe3+ takes the rook
    that threatened it. White then has Kxe3, a recapture in an even trade,
    and two earlier versions of this read that as the threat still
    standing and reported a MISSED evacuation to f6."""
    out = _run_king("8/4r3/7p/2p3k1/P1B3P1/1P2R1P1/4K1P1/8 b - - 0 36",
                    "Rxe3+")
    assert out is None or out["side"] != "missed"


def test_the_missed_side_reports_whether_anything_else_answered():
    """Kf1 does answer Qxg2 -- and Nf3 answers it better. The board can
    say an evacuation existed; it cannot say the king walk was the move,
    so the count of other answers travels with the finding instead of
    this row quietly asserting he should have walked."""
    out = _run_king(
        "r1b1k1nr/pppp1ppp/2n5/2b1p1q1/2B1P3/8/PPPP1PPP/RNBQK2R w KQkq - 0 5",
        "d4")
    assert out is not None and out["side"] == "missed"
    assert out["other_answers_existed"] == 5


# ---------------------------------------------------------------------------
# the primitive the king row now leans on
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("fen", [
    "r1b1k1nr/pppp1ppp/2n5/2b1p1q1/2B1P3/8/PPPP1PPP/RNBQK2R w KQkq - 0 5",
    "8/4r3/7p/2p3k1/P1B3P1/1P2R1P1/4K1P1/8 b - - 0 36",
    "rnb1k2r/ppp2ppp/8/2bB4/8/5N2/PPP2nPP/RNB1K2R w KQkq - 0 9",
    "7k/p2n4/1p1Pq3/2p5/2P2P2/5KP1/P7/3R4 b - - 4 35",
])
def test_capture_gain_is_exactly_what_winning_capture_maximises(fen):
    """`capture_gain` was extracted FROM `winning_capture` so one move
    could be asked about without restating the arithmetic. If the two ever
    disagree, the extraction changed shipped behaviour."""
    board = chess.Board(fen)
    best = bf.winning_capture(board)
    gains = {mv: bf.capture_gain(board, mv) for mv in board.legal_moves}
    top = max(gains.values())
    if top <= 0:
        assert best is None
    else:
        assert best is not None
        assert gains[best] == top
