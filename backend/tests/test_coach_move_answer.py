"""The coach answers "Why did you play that?" about every move it can make."""
from __future__ import annotations

import random
import sys
from pathlib import Path

import chess
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services.coach_move_answer import coach_move_answer, material_lost_on  # noqa: E402

START = "r2q1rk1/pp1n1ppp/2p1bn2/3p4/3P4/2N1P3/PP3PPP/R1BQ1RK1 w - - 0 12"


def _why(fen, san, previous=None):
    board = chess.Board(fen)
    return coach_move_answer(board, board.parse_san(san), previous)


@pytest.mark.parametrize("line,san,expected", [
    ([], "Qd3", "pointing at your pawn on h7"),
    (["Qd3", "Re8"], "Bd2", "bringing it into the game"),
    (["Qd3", "Re8", "Bd2", "Nb6", "Ne2", "Nc4"], "b3",
     "attacking your knight on c4"),
])
def test_the_moves_of_a_real_game(line, san, expected):
    board = chess.Board(START)
    for move in line:
        board.push_san(move)
    assert expected in _why(board.fen(), san)


def test_a_recapture_says_so():
    fen = "4k3/8/8/4n3/8/5N2/8/4K3 w - - 0 1"
    assert "so I took back" in _why(fen, "Nxe5", chess.E5)


def test_check_and_checkmate():
    assert "It gives check" in _why("4k3/8/8/8/8/8/8/R3K3 w - - 0 1", "Ra8+")
    assert "checkmate" in _why("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1", "Ra8#")


def test_castling():
    assert "I castled" in _why("4k3/8/8/8/8/8/8/4K2R w K - 0 1", "O-O")


def test_a_protected_piece_is_not_called_lost():
    board = chess.Board("4k3/8/2n5/4N3/3P4/8/8/4K3 b - - 0 1")
    assert material_lost_on(board, chess.E5, 320) == 0


def test_every_legal_move_gets_a_plain_true_answer():
    """No move of any game may raise, shrug, or name a move to play."""
    rng = random.Random(7)
    seen = 0
    for _ in range(12):
        board = chess.Board()
        for _ply in range(70):
            if board.is_game_over():
                break
            moves = list(board.legal_moves)
            for move in rng.sample(moves, min(4, len(moves))):
                text = coach_move_answer(board, move)
                seen += 1
                assert text.startswith("I "), text
                assert "guess" not in text and "better" not in text, text
                if "can't take back there" in text:
                    after = board.copy()
                    after.push(move)
                    assert not any(r.to_square == move.to_square
                                   for r in after.legal_moves)
            board.push(rng.choice(moves))
    assert seen > 1000


def test_a_threat_the_student_can_simply_take_is_not_pointed_at():
    from services.coach_move_answer import coach_threat
    # The bishop that now hits the rook has landed where a pawn takes it.
    board = chess.Board("r3k2r/p1n2pp1/b2qp3/2pp1np1/1p1P4/3QP1P1/PPP4P/R1B2RK1 b kq - 2 15")
    assert coach_threat(board, board.parse_san("Bxd3")) is None
    board = chess.Board("r1b1k2r/p1n2pp1/3qp3/2pp1np1/1p1P4/4P1P1/PPP4P/R1BQ1RK1 b kq - 0 14")
    assert coach_threat(board, board.parse_san("Ba6")) == "I'm attacking your rook on f1 now."


def test_why_never_hides_a_threat():
    # Quiet to look at, but it threatens checkmate.
    assert "threatening checkmate" in _why(
        "r1n2r1k/pp4pp/2pb1q2/P3p3/5p1R/2PP2P1/1P3PBP/2BQ1RK1 w - - 2 19", "Qh5")
    # A capture that threatens checkmate too.
    said = _why("3rr1k1/2q2ppp/5b2/p3p3/4Q3/2B4P/PPP2PP1/3R1RK1 w - - 2 21", "Rxd8")
    assert "I took your rook" in said and "threatening checkmate" in said
    # The knight steps aside and the bishop behind it attacks the rook.
    said = _why("3rr1k1/pp3pbp/1np2np1/8/2P5/BP1PN1P1/P4PBP/R2R2K1 b - - 2 16", "Nfd7")
    assert "quiet" not in said and "attacking your rook on a1" in said


def test_why_says_nothing_the_game_does_not_show():
    # This knight has been out and home again: nobody can say it never moved.
    said = _why("r1bqk2r/pppp1ppp/2n2n2/2b1p3/2B1P3/3P1N2/PPP2PPP/RNBQK2R w KQkq - 0 5", "Nc3")
    assert "hadn't moved" not in said and "bringing it into the game" in said
    # No pawns on the d-file, but the rook on d4 is in the way.
    said = _why("6k1/8/8/8/3r4/8/5PPP/R5K1 w - - 0 1", "Rd1")
    assert "all the way" not in said
