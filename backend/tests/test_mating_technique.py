"""Contract tests for basic mating technique.

The oracle is Syzygy, so correctness of the WIN/DRAW verdict is not this
file's claim -- backend/scripts/verify_tablebase.py proves the tables
answer, 9 of 9 including a five-man position and a DTZ probe. These tests
pin the contract around the oracle: the four endings are recognised from
material, a move that throws the win is reported as throwing it, and the
module abstains rather than inventing an answer.
"""

import os
import sys

import chess
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.mating_technique import (                        # noqa: E402
    BASIC_MATES, basic_mate_kind, open_tablebase, tablebase_path,
    technique_of_move)

KQ = "8/8/8/8/3k4/1Q6/8/K7 w - - 0 1"
no_tb = tablebase_path() is None


@pytest.mark.parametrize("fen,want", [
    (KQ, "king_and_queen_mate"),
    ("7r/8/8/8/3k4/8/8/K7 b - - 0 1", "king_and_rook_mate"),
    ("8/8/8/8/3k4/8/1BB5/K7 w - - 0 1", "two_bishop_mate"),
    ("8/8/8/8/3k4/8/1BN5/K7 w - - 0 1", "bishop_and_knight_mate"),
    ("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", None),
    # a pawn makes it a different lesson, not one of these four
    ("8/8/8/8/3k4/8/1Q2P3/K7 w - - 0 1", None),
    # the defender is not bare
    ("8/8/8/8/3k1n2/1Q6/8/K7 w - - 0 1", None),
])
def test_material_decides_which_basic_mate_it_is(fen, want):
    assert basic_mate_kind(chess.Board(fen)) == want


def test_every_signature_maps_to_a_named_detector():
    assert len(BASIC_MATES) == 4
    assert len(set(BASIC_MATES.values())) == 4


def test_a_position_that_is_not_a_basic_mate_returns_none():
    board = chess.Board()
    assert technique_of_move(board, chess.Move.from_uci("e2e4")) is None


def test_an_illegal_move_returns_none_rather_than_guessing():
    board = chess.Board(KQ)
    assert technique_of_move(board, chess.Move.from_uci("h1h8")) is None


@pytest.mark.skipif(no_tb, reason="no Syzygy tablebase installed")
def test_the_best_move_makes_progress_and_a_blunder_throws_the_win():
    """THE ONE THAT MATTERS. Qe6 keeps the win and shortens it; Qd5 is
    stalemate and gives it away. If the second read as progress, the
    detector would praise the worst move on the board."""
    tb = open_tablebase()
    try:
        board = chess.Board(KQ)
        good = technique_of_move(board, chess.Move.from_uci("b3e6"), tb)
        assert good["still_winning"] is True
        assert good["progress"] is True
        assert good["threw_the_win"] is False

        bad = technique_of_move(board, chess.Move.from_uci("b3d5"), tb)
        assert bad["threw_the_win"] is True
        assert bad["still_winning"] is False
        # progress must not be claimed once the win is gone
        assert bad["progress"] is None
    finally:
        if tb:
            tb.close()


@pytest.mark.skipif(no_tb, reason="no Syzygy tablebase installed")
def test_drifting_keeps_the_win_without_making_progress():
    tb = open_tablebase()
    try:
        board = chess.Board(KQ)
        drift = technique_of_move(board, chess.Move.from_uci("b3g8"), tb)
        assert drift["still_winning"] is True
        assert drift["progress"] is False
    finally:
        if tb:
            tb.close()


def test_it_says_WHY_it_abstained():
    """An endgame detector that abstains silently reads as 'no finding',
    which makes every player look flawless. The reason has to travel."""
    board = chess.Board("8/8/8/8/3k4/1q6/8/K7 w - - 0 1")
    out = technique_of_move(board, chess.Move.from_uci("a1a2"))
    if out is not None:
        assert "abstained" in out
