"""CG-13-16 "threat answered": still_there is about the SAME capture.

The row used to set still_there whenever ANY winning capture existed after
the student's move. A bishop that ran from a pawn to a square a rook takes
then read as "the pawn's threat is still there", with a threat move that was
no longer legal. On the cohort copy that was 76 costly moves (27 Dec). The
second capture is a different event, so it gets its own key, new_capture,
and stays out of `answered`.

Every position is hand-built (student positions stay local). The first one
has the same shape as most of the 76: the attacked bishop runs to a square
where another piece takes it.
"""
import chess

import services.detector_catalogue as dc
from services.detector_bus import MoveContext

# White bishop g5 attacked by the h6 pawn; a black rook watches the d-file.
BISHOP_UNDER_PAWN = "3r2k1/8/7p/6B1/8/8/8/7K w - - 0 1"


def _payload(fen, uci):
    board = chess.Board(fen)
    move = chess.Move.from_uci(uci)
    assert move in board.legal_moves
    return dc._threat_recognition(MoveContext(board=board, move=move))


def test_the_fixture_has_the_threat_it_claims():
    p = _payload(BISHOP_UNDER_PAWN, "h1g1")
    assert p["threat_before"] == "h6g5"


def test_running_into_another_capture_is_a_new_capture_not_the_old_threat():
    # Bd2: the pawn can no longer take on g5, but the rook takes on d2.
    p = _payload(BISHOP_UNDER_PAWN, "g5d2")
    assert p["threat_before"] == "h6g5"
    assert p["still_there"] is False
    assert p["answered"] is True
    assert p["new_capture"] == "d8d2"


def test_a_threat_left_standing_is_still_there():
    p = _payload(BISHOP_UNDER_PAWN, "h1g1")
    assert p["still_there"] is True
    assert p["answered"] is False
    assert p["new_capture"] is None


def test_a_clean_answer_has_no_new_capture():
    # Be3: out of the pawn's reach and off the rook's file.
    p = _payload(BISHOP_UNDER_PAWN, "g5e3")
    assert p["still_there"] is False
    assert p["answered"] is True
    assert p["new_capture"] is None


def test_still_there_needs_the_same_capture_to_still_win():
    # Defending the bishop does not help against a pawn: pawn takes bishop
    # and loses only the pawn, so the same capture still wins.
    fen = "3r2k1/8/7p/6B1/8/7K/8/8 w - - 0 1"
    board = chess.Board(fen)
    board.push(chess.Move.from_uci("h3h4"))
    assert board.is_attacked_by(chess.WHITE, chess.G5)      # Kh4 defends g5
    p = _payload(fen, "h3h4")
    assert p["threat_before"] == "h6g5"
    assert p["still_there"] is True
    assert p["answered"] is False
