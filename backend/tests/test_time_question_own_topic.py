"""A question about time may be answered about time.

The one-subject check (student_briefing.second_objective) refuses an answer
that brings up a second thing to work on, unless the student asked about it.
It told "asked about it" from the topic's own words, and the time topic's
words (clock, time trouble, rush ...) are not how a student asks: "Why did I
lose on time?" matched none of them. So in the R148 gate run 4 (local S11
journey, D4) a true, on-topic first answer was refused for saying "clock",
and the rewrite left the question and talked about a missed mate instead.

No network, no engine, no database.

Run: python -m pytest backend/tests/test_time_question_own_topic.py
"""
import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import coach_chat as cc  # noqa: E402
from services import student_briefing as sb  # noqa: E402
from services.coaching_conversation import StudentContext  # noqa: E402

MATE = "Before every move, look at the checks you can give."
# Working on spotting what he can win (the run 4 student's objective).
WIN_STUDENT = StudentContext(
    rating=840,
    current_objective={"topic_key": "missed_tactic", "what_to_do": MATE},
    game_read={"habit": {"label": "Missing checkmates", "rule": MATE, "times": 6,
                         "in_games": 2, "of_games": 30,
                         "practice_key": "missed_tactic"}, "games_read": 41})

# The first answer the model gave in run 4 (net_log row 7), refused there.
RUN4_DRAFT = ("I don't know what happened in that game yet, so I can't say why you "
              "lost on time. You do spend longer than usual on your moves, but that "
              "alone doesn't tell me what happened to your clock.")
CLOCK = "Keep an eye on your clock when the position gets hard."


def second(text, question):
    return [v["check"] for v in sb.second_objective(
        text, student=WIN_STUDENT, question=question)]


def voice(text, question):
    return [v["check"] for v in cc.voice_violations(
        text, student=cc.for_this_question(WIN_STUDENT, question), question=question)]


def test_run4_answer_to_why_did_i_lose_on_time_is_not_refused():
    assert "second_objective" not in voice(RUN4_DRAFT, "Why did I lose on time?")


@pytest.mark.parametrize("question", [
    "Why did I lose on time?",
    "Why do I keep losing on time?",
    "I ran out of time again. Why?",
    "Am I too slow?",
    "Do I play too fast?",
    "Why do I always get flagged?",
    "How do I stop timing out?",
    "Do I use my time well?",
    "Why do I take so long on my moves?",
])
def test_a_time_question_may_be_answered_about_the_clock(question):
    assert second(CLOCK, question) == []


@pytest.mark.parametrize("question", [
    "What should I work on?",
    "What did you tell me last time?",
    "Why did I lose my last game?",
    "What should I do next time?",
])
def test_any_other_question_still_keeps_to_his_one_thing(question):
    assert second(CLOCK, question) == ["second_objective"]


def test_asking_about_time_opens_time_only():
    # The question lets the clock in, not a third subject.
    assert second("Watch your king when they bring the queen over.",
                  "Why did I lose on time?") == ["second_objective"]


def test_a_review_asked_about_time_may_mention_the_clock():
    # On a board only what is said about HIM is checked, so a habit sentence.
    payload = {"text": "You often let your clock run low here.",
               "options": ["Show me the moment"]}
    assert sb.mixed_subjects(payload, WIN_STUDENT, asked="Why did I lose on time?") == []
    assert sb.mixed_subjects(payload, WIN_STUDENT, asked="") != []


def test_the_coach_sends_the_answer_it_wrote_first():
    calls = []

    async def llm(system, user, *, model, max_tokens):
        calls.append(user)
        return RUN4_DRAFT

    out = asyncio.run(cc.answer_student(
        None, user_id="u", question="Why did I lose on time?", student=WIN_STUDENT,
        session=None, llm=llm, history=()))
    said = out.get("text") or out.get("answer") or ""
    assert "clock" in said and "Qd5" not in said
    assert len(calls) == 1, "refused and asked again"
