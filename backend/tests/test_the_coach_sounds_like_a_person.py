"""Three things the 110-answer run of 21 Dec showed the student, by name.

  * "This is the spotting what you can win we are working on." Every
    objective name is a doing-phrase, so the sentence was broken for all four
    of them. It reached students 5 times in 110 answers.

  * A card praising him, argued with. "Nice move. You bring your knight out
    with Nc3" was answered "Nf3 was a little better", at move 3. 9 answers of
    110 did this. The cause was the floor in `stored_verdict`: a card whose
    engine best differs from the played move was forced to at least "a bit
    worse", whatever the card said about it.

  * Our own workings, spoken out loud: "your opponent's position after Be4
    hasn't been checked", "I can't show you from here what goes wrong after
    it".

The floor itself is kept. It was put in on 20 Dec for the opposite fault --
G-S01-26 m5, an 85cp d3 whose card reads "You played d3; Nd3 was stronger"
and whose severity still says "good", where the chat called it a good move
and stopped. That card names a better move in its own text, and is still
floored here.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.coach_chat import (  # noqa: E402
    StudentContext, _objective_tail, stored_verdict, voice_violations)
from services.student_briefing import _SPOKEN  # noqa: E402


# ------------------------------------------- the objective sentence is English

def test_every_objective_name_makes_a_readable_sentence():
    asked = "What are we working on?"
    for topic in _SPOKEN:
        student = StudentContext(current_objective={"topic_key": topic})
        said = _objective_tail(student, None, asked)
        assert said, topic
        assert "This is the " not in said, (topic, said)
        assert said.startswith("This is part of what we are working on: "), (topic, said)
        assert said.endswith("."), (topic, said)
        # the phrase itself still reaches him, unchanged
        assert _SPOKEN[topic][0] in said, (topic, said)


def test_a_titled_objective_with_no_phrase_still_reads():
    student = StudentContext(current_objective={"title": "Counting the defenders"})
    said = _objective_tail(student, None, "What are we working on?")
    assert said == "This is part of what we are working on: counting the defenders."


# ------------------------------------------- a praising card is not argued with

def test_a_praising_card_is_not_talked_down_when_nothing_else_says_worse():
    # Card #43 of the run: move 3, graded good, text praises Nc3 and names no
    # better move. The engine's pick is Nf3. Nothing here is a correction.
    assert stored_verdict(
        12, "good", card_best="Nf3", played_san="Nc3",
        card_text="Nice move. You bring your knight out with Nc3, and now it "
                  "can help your other pieces.") == "near_best"


def test_a_card_that_names_a_better_move_is_still_floored():
    # G-S01-26 m5, the 20 Dec case the floor was built for.
    assert stored_verdict(
        85, "good", card_best="Nd3", played_san="d3",
        card_text="You played d3; Nd3 was stronger.") == "a_bit_worse"


def test_a_cost_that_is_not_quiet_still_floors_a_praising_card():
    assert stored_verdict(
        260, "good", card_best="Nf3", played_san="Nc3",
        card_text="Nice move, you bring the knight out.") == "a_bit_worse"


def test_a_grade_below_good_is_untouched():
    assert stored_verdict(
        40, "inaccuracy", card_best="Nf3", played_san="Nc3",
        card_text="Nice move.") == "a_bit_worse"
    assert stored_verdict(
        900, "blunder", card_best="Nf3", played_san="Nc3",
        card_text="Nice move.") == "much_worse"


def test_the_move_the_card_itself_puts_forward_is_still_never_called_worse():
    # G-S11-27 m4: fxe5 IS the engine's best move and its card calls it a
    # small mistake. A move that is the best move is never called worse.
    assert stored_verdict(31, "inaccuracy", card_best="fxe5",
                          played_san="fxe5") == "near_best"


# ------------------------------------------------- our workings stay inside

def _voice(said):
    return [v["check"] for v in voice_violations(
        said, student=StudentContext(), question="Why was this a mistake?")]


def test_the_passive_about_our_checking_is_refused():
    for said in ("Your opponent's position after Be4 hasn't been checked.",
                 "That has not been verified.",
                 "Nobody has checked what follows.",
                 "I can't show you from here what goes wrong after it."):
        assert "inside_words_not_his_chess" in _voice(said), said


def test_a_coach_saying_so_in_his_own_voice_is_fine():
    for said in ("I have not worked out what goes wrong after it yet.",
                 "I haven't checked that line.",
                 "I don't know yet what follows.",
                 "From here the knight can do more later."):
        assert "inside_words_not_his_chess" not in _voice(said), said
