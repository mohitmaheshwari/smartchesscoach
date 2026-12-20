"""The chat and the card must not grade one move two ways.

Ask your coach in Game Review, v1 (ASK_YOUR_COACH_GAME_REVIEW.md, 20 Dec).
The card is written from the analysis; the chat ran a fresh, shallower
search. Two searches of one position disagree, and the student reads a card
calling his move a blunder beside a coach calling it playable. services/
severity.py exists because that already happened once at scale (574 of
10,557 user cards contradicted their own caption), so the chat grades a
move out of his own game there too.

Also here: "Why is this bad?" gets an answer about that move. It used to get
"I've only seen a little of your chess so far... Here's how we find it.",
which answers nothing and leads nowhere.
"""
from dataclasses import replace

import chess
import pytest

from services import coach_chat as cc
from services.coach_chat import (
    ChatMove, Subject, plain_answer, position_from_game, stored_verdict,
    what_goes_wrong,
)
from services.coaching_conversation import StudentContext
from services.severity import SEVERITY_THRESHOLDS
from tests.test_coach_chat_game_position import GAME

# The position after 5. exd5 in the game above, taken from the walker itself
# so the fixture and the code can never be reading two different boards.
FEN = position_from_game({**GAME}, ply=9).fen


class _Opt:
    def __init__(self, san, line=(), best=False, played=False, cp=0):
        self.san = san
        self.line_san = tuple(line) or (san,)
        self.is_engine_best = best
        self.is_played = played
        self.eval_cp = cp


class _Facts:
    """Only what describe_move and plain_answer read."""

    def __init__(self, played, options, fen=FEN, white=False):
        self.played = played
        self.options = tuple(options)
        self.fen_before = fen
        self.mover_is_white = white


def _facts(line=("Nxd5", "Nxf7", "Kxf7"), played_cp=0, best_cp=0):
    played = _Opt("Nxd5", line, played=True, cp=played_cp)
    best = _Opt("Be7", ("Be7",), best=True, cp=best_cp)
    return _Facts(played, [played, best])


# ----------------------------------------------- the grade comes from the review

@pytest.mark.parametrize("cp,word", [
    (0, "near_best"),
    (SEVERITY_THRESHOLDS["inaccuracy"] - 1, "near_best"),
    (SEVERITY_THRESHOLDS["inaccuracy"], "a_bit_worse"),
    (SEVERITY_THRESHOLDS["mistake"], "much_worse"),
    (SEVERITY_THRESHOLDS["serious"], "much_worse"),
    (SEVERITY_THRESHOLDS["blunder"], "much_worse"),
    (4000, "much_worse"),
])
def test_every_card_tier_lands_on_a_chat_word_that_agrees(cp, word):
    assert stored_verdict(cp) == word


def test_a_move_nobody_graded_is_not_quietly_called_good():
    # cost_cp falls back to 0, and 0 is "good". If an ungraded move read as a
    # stored 0, a move the review never looked at would be handed to him as
    # a fine move.
    assert stored_verdict(None) is None


def test_a_move_the_review_called_a_blunder_is_never_called_playable():
    # The fresh search here says the two moves are level, which on its own
    # would read "as good as anything else on the board".
    facts = _facts(played_cp=10, best_cp=20)
    assert cc.move_verdict(facts) == "near_best"
    said = cc.describe_move(facts, Subject("played", FEN, "Nxd5"),
                            StudentContext(), stored_verdict(450))
    assert "as good as anything else" not in said
    assert "clearly better" in said


def test_without_a_stored_grade_the_engine_still_decides():
    facts = _facts(played_cp=10, best_cp=20)
    said = cc.describe_move(facts, Subject("played", FEN, "Nxd5"),
                            StudentContext(), stored_verdict(None))
    assert "as good as anything else" in said


# ------------------------------------- the stored grade is found for THIS move

def test_the_stored_grade_is_matched_on_the_position_not_the_move_name():
    built = position_from_game({**GAME}, ply=10)
    his = built.moves[-1]
    pos = replace(built, moves=tuple(
        replace(m, stored_cp=450) if m is his else m for m in built.moves))
    # Same move name, a position it was not played in.
    assert cc._stored_cost(pos, Subject("played", "8/8/8/8/8/8/8/K6k w - - 0 1",
                                        "Nxd5")) is None
    assert cc._stored_cost(pos, Subject("played", his.fen_before, "Nxd5")) == 450


def test_a_check_sign_does_not_lose_the_grade():
    pos = position_from_game({**GAME}, ply=10)
    move = ChatMove(True, "Qf3+", FEN, 200, 200)
    pos = replace(pos, moves=(move,))
    assert cc._stored_cost(pos, Subject("played", FEN, "Qf3")) == 200


def test_the_opponents_move_carries_no_grade_of_his():
    pos = position_from_game({**GAME}, ply=9)
    theirs = pos.moves[-1]
    assert theirs.by_student is False
    assert cc._stored_cost(pos, Subject("played", theirs.fen_before,
                                        theirs.san)) is None


# ------------------------------------------- a move question gets a move answer

def test_why_is_this_bad_is_answered_about_the_move():
    said = plain_answer(student=StudentContext(), subject=Subject("played", FEN, "Nxd5"),
                        facts=_facts(), read=None, question="Why is this move bad?",
                        graded="much_worse")
    assert said.startswith("Nxd5 was a mistake.")
    assert "only seen a little of your chess" not in said
    assert "Here's how we find it" not in said


def test_the_answer_gives_the_reason_the_line_proves():
    said = plain_answer(student=StudentContext(), subject=Subject("played", FEN, "Nxd5"),
                        facts=_facts(), read=None, question="Why is this move bad?",
                        graded="much_worse")
    assert "Then Nxf7 takes your pawn on f7." in said


def test_with_no_line_it_says_so_instead_of_sounding_like_a_reason():
    said = plain_answer(student=StudentContext(), subject=Subject("played", FEN, "Nxd5"),
                        facts=_facts(line=("Nxd5",)), read=None,
                        question="Why is this move bad?", graded="much_worse")
    assert "I can't show you from here what goes wrong after it." in said


def test_a_good_move_is_not_given_a_what_goes_wrong_sentence():
    said = plain_answer(student=StudentContext(), subject=Subject("played", FEN, "Nxd5"),
                        facts=_facts(), read=None, question="Was that all right?",
                        graded="near_best")
    assert "goes wrong" not in said
    assert "Then Nxf7" not in said


def test_the_reason_names_the_piece_the_board_says_is_taken():
    # Nxf7 takes a pawn here. If this ever says knight or bishop, the
    # sentence is being written from the move name and not from the board.
    assert what_goes_wrong(_facts()) == "Then Nxf7 takes your pawn on f7."
    board = chess.Board(FEN)
    board.push_san("Nxd5")
    assert board.piece_at(chess.F7).piece_type == chess.PAWN


def test_a_quiet_reply_is_reported_as_a_move_not_as_a_capture():
    said = what_goes_wrong(_facts(line=("Nxd5", "O-O")))
    assert said == "Then they play O-O."


def test_an_unplayable_line_is_no_reason_at_all():
    assert what_goes_wrong(_facts(line=("Nxd5", "Qh8"))) is None
