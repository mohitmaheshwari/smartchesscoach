"""A move the student writes in words is read as a move.

Mohit, 2026-12-24, screenshot of the My Coach talk: the student played a4 and wrote "I
wanted to attack the queen with bishop c1 to a3". The coach answered "Your pawn on a4 does
not reach c1 from there": the reader took c1, the first square, as the target of the pawn
just moved. "c1 to a3" is a move (Ba3), and the queen is the target.

Positions are hand-built; no student's game is used.
Run: python -m pytest backend/tests/test_said_move_in_words.py
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.said_on_board import claim, words  # noqa: E402

# White: Ra1, Bc1, Kh1, pawn a3. Black: Ke8, queen b4. He plays a3-a4, which frees a3.
FEN = "4k3/8/8/8/1q6/P7/8/R1B4K w - - 0 1"
SAID = "I wanted to attack the queen with bishop c1 to a3"


def test_square_to_square_is_a_move_and_its_squares_are_not_targets():
    w = words(SAID)
    assert w["moves"] == ["c1a3"] and w["squares"] == []


def test_the_screenshot_sentence_is_read_as_ba3_attacking_the_queen():
    c = claim(FEN, "a3a4", SAID)
    assert c["code"] == "aim_move" and c["said_move"] == "Ba3"
    assert c["words"] == "Ba3 would attack their queen on b4."


def test_a_named_target_the_move_does_not_hit_is_said_plainly():
    c = claim(FEN, "a3a4", "I wanted to attack the rook with bishop c1 to a3")
    assert c["words"] == "Ba3 is possible there, but it would not attack their rook."


def test_other_ways_of_writing_the_same_move():
    for said in ("bishop to a3", "c1-a3", "c1 - a3", "my plan was c1 to a3"):
        c = claim(FEN, "a3a4", said)
        assert c["code"] == "aim_move" and c["said_move"] == "Ba3", said


def test_a_move_in_words_that_is_not_possible_is_said_so():
    c = claim(FEN, "a3a4", "c1 to c5")
    assert c["code"] == "aim_move_not"


def test_a_plain_square_is_still_a_square():
    c = claim(FEN, "a3a4", "attacking b5")
    assert c["code"] == "aim_attack" and c["square"] == "b5"
