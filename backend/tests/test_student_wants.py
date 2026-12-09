"""What a student says they want, when they join, reaches the coach.

A question we ask and then ignore costs trust. And the answer is a wish, not a
finding, so the coach has to be told which of the two it is holding.

Run: python -m pytest backend/tests/test_student_wants.py
"""
import asyncio
import os
import re
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.coaching_conversation import (  # noqa: E402
    GameConversationState,
    StudentContext,
    describe_student,
)
from services.coaching_conversation_runtime import (  # noqa: E402
    WANTS_IN_HIS_WORDS,
    build_student_context,
)
from tests.test_student_game_read import FakeCollection, FakeDB  # noqa: E402

LABELS = os.path.join(os.path.dirname(__file__), "..", "..", "frontend", "src",
                      "lib", "coachingMotivations.js")


def student(**account):
    db = FakeDB(users=FakeCollection([{"user_id": "u1", **account}]))
    return asyncio.run(build_student_context(db, "u1"))


def test_the_coach_holds_the_same_words_the_student_tapped():
    """Two files, one list. The screen may not be reworded without the coach."""
    with open(LABELS, encoding="utf-8") as fh:
        shown = dict(re.findall(r'value: "(\w+)", label: "([^"]+)"', fh.read()))
    assert {k: v.replace("\u2019", "'") for k, v in shown.items()} == WANTS_IN_HIS_WORDS


@pytest.mark.parametrize("key", sorted(WANTS_IN_HIS_WORDS))
def test_every_answer_reaches_the_coach(key):
    told = describe_student(student(player_motivation=key), GameConversationState())
    assert WANTS_IN_HIS_WORDS[key] in told


def test_it_is_handed_over_as_a_wish_and_not_as_evidence():
    told = describe_student(student(player_motivation="lose_winning_games"),
                            GameConversationState())
    assert "not evidence about his chess" in told
    assert "never say his games show it" in told


@pytest.mark.parametrize("account", [
    {}, {"player_motivation": None}, {"player_motivation": "compete"},
    {"player_motivation": "nonsense"},
])
def test_nothing_is_put_in_the_mouth_of_a_student_who_did_not_say_it(account):
    found = student(**account)
    assert found.wants == ""
    assert "WHAT HE TOLD YOU" not in describe_student(found, GameConversationState())


def test_a_student_we_know_nothing_about_is_unchanged():
    assert "first time you are speaking" in describe_student(
        StudentContext(), GameConversationState())


def test_chat_is_told_even_when_it_is_all_we_know():
    """A student's first chat can come before any game has been read."""
    from services.coach_chat import student_briefing

    assert "stuck at the same rating" in student_briefing(student(player_motivation="stuck_rating"))
    assert student_briefing(student()) == ""
