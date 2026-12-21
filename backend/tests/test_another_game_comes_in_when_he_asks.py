"""A move from another game is brought up when he asks for it, not otherwise.

From the 110-answer run of 21 Dec: about 9 answers glued an example from a
different game onto a question about the card in front of him.

  Q    : Why does this move work?
  CARD : dxe5 wins the pawn for nothing -- nothing of theirs guards it.
  A    : dxe5 works because you take the pawn on e5 ... in one of your games,
         your rook on b3 could be taken, so before moving, look at whether the
         piece can simply be taken on its new square.

`for_this_question` already required him to ask, but only while he was IN a
game: `not in_a_game or HIS_WORK_RX.search(question) or ...`. On a review
card `in_a_game` is False, so the first half was true and the example went in
whatever he had asked. The topic does match his objective -- that is how it
was picked -- but matching the topic is not the same as being asked.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.coach_chat import StudentContext  # noqa: E402
from services.student_briefing import HIS_WORK_RX, for_this_question  # noqa: E402


def test_asking_whether_a_move_works_is_not_asking_about_his_training():
    """The root cause, guarded at the gate itself.

    HIS_WORK_RX is read at seven places in coach_chat, and `work\\w*` matched
    the word "work" in "Why does this move work?", so every one of them treated
    a question about the move as a question about his plan.
    """
    for question in ("Why does this move work?", "Does this move work?",
                     "Why did that work out?", "Would Nf3 have worked?"):
        assert not HIS_WORK_RX.search(question), question
    for question in ("What are we working on?", "What should I work on?",
                     "What's my focus?", "What is my weakness?",
                     "What should I practice?", "How do I improve?"):
        assert HIS_WORK_RX.search(question), question

A_GAME_OF_HIS = {"game_id": "g1", "move_number": 14, "san": "Rb3",
                 "label": "the piece could be taken there"}


def _student():
    return StudentContext(
        current_objective={"topic_key": "piece_safety"},
        game_read={"own_games": {"piece_safety": A_GAME_OF_HIS}})


def _has_the_other_game(question, in_a_game=False):
    read = for_this_question(_student(), question, in_a_game=in_a_game).game_read or {}
    return "own_game" in read


def test_a_question_about_this_move_does_not_drag_in_another_game():
    for question in ("Why does this move work?",
                     "What should I have been looking at?",
                     "Was there anything better here?",
                     "What should I remember from this one?",
                     "Why is that move better than mine?"):
        assert not _has_the_other_game(question), question


def test_asking_for_a_game_still_brings_one():
    assert _has_the_other_game("Can you show me one game where that happened?")


def test_asking_what_he_is_working_on_still_brings_one():
    assert _has_the_other_game("What are we working on?")


def test_asking_why_he_loses_still_brings_one():
    assert _has_the_other_game("Why do I keep losing games like this?")


def test_a_review_card_and_a_live_game_now_ask_the_same_question():
    # The whole fix: the two surfaces behaved differently for no reason.
    for question in ("Why does this move work?",
                     "Can you show me one game where that happened?"):
        assert (_has_the_other_game(question, in_a_game=False)
                == _has_the_other_game(question, in_a_game=True)), question
