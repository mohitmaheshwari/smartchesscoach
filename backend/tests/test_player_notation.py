"""The move on the student's card is written the way a player writes it.

A coach session stores the move in engine notation and python-chess reads
that back without complaint, so "YOUR MOVE d2d4" reached live screens next
to "Best: d4". Every case below is one a player would notice.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.shared_coaching_v5 import player_notation

START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


def test_a_pawn_move_loses_its_starting_square():
    assert player_notation(START, "d2d4") == "d4"


def test_a_knight_move_gains_its_piece_letter():
    assert player_notation(START, "g1f3") == "Nf3"


def test_castling_is_castling():
    fen = "rnbqk2r/pppp1ppp/5n2/2b1p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4"
    assert player_notation(fen, "e1g1") == "O-O"


def test_a_capture_says_it_is_a_capture():
    fen = "rnbqkbnr/ppp1pppp/8/3p4/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
    assert player_notation(fen, "e4d5") == "exd5"


def test_a_promotion_names_the_new_piece():
    fen = "8/4P3/8/8/8/8/8/K6k w - - 0 1"
    assert player_notation(fen, "e7e8q") == "e8=Q"


def test_a_check_is_marked():
    fen = "rnbqkbnr/pppp1ppp/8/4p3/2B1P3/8/PPPP1PPP/RNBQK1NR w KQkq - 0 1"
    assert player_notation(fen, "c4f7") == "Bxf7+"


def test_two_knights_reaching_one_square_are_told_apart():
    fen = "4k3/8/8/8/8/8/8/1N1NK3 w - - 0 1"
    assert player_notation(fen, "b1c3") == "Nbc3"
    assert player_notation(fen, "d1c3") == "Ndc3"


def test_a_move_already_written_as_a_player_writes_it_is_left_alone():
    assert player_notation(START, "Nf3") == "Nf3"
    assert player_notation(START, "e4") == "e4"


def test_an_unreadable_position_keeps_the_caption_rather_than_losing_it():
    assert player_notation("not a position", "d2d4") == "d2d4"


def test_a_move_that_is_not_legal_here_is_handed_back_unchanged():
    assert player_notation(START, "e4e5") == "e4e5"
