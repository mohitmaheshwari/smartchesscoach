"""The day card's FIX answer reaches the coach's memory (WELCOME, journey-9g, 17 Dec).

"Find the better move in one of your games" is the student's main daily
answer. It was graded and stored in puzzle_attempts, but find_topics could
return no topic for its move (no missed tactic, no verified pattern), so no
coaching_topics event was written and the coach never learned from it. A FIX
answer is now kept under its plan step's topic, once, through the same
find_answered -> record_answer path; FindFirst's first guess is alone.
"""
from datetime import timedelta

import pytest

from services import answer_memory as am
from services import coaching_relationship as cr
from tests.test_answer_memory import FEN, _topic
from tests.test_coaching_relationship_read import T0, UID, _DB

STEP = "habit:gap:piece_safety:destination_safety_exact"
TOPIC = cr.counted_topic("piece_safety")


def _db(step_key=STEP, introduced=True, missed="fork"):
    db = _DB()
    db.daily_plans.docs.append({"user_id": UID, "day": "2026-12-16", "tasks": []})
    db.daily_plans.docs.append({"user_id": UID, "day": "2026-12-17", "tasks": [
        {"id": "fix:find:g0:10", "slot": "fix", "kind": "fix", "plan_action": "find", "ref": "g0:10",
         "step_key": step_key, "url": "/game/g0?move=10"},
        {"id": "new:theme:fork", "slot": "new"}]})
    # The move does carry a missed idea: without the FIX row it is filed there.
    db.move_observations.docs.append({"user_id": UID, "game_id": "g0", "move_number": 10, "fen_before": FEN,
                                      "tactic_tags": [{"kind": "missed", "motif": missed}] if missed else []})
    if introduced:
        db.coaching_topics.docs.append({"user_id": UID, "topic_key": TOPIC, "events": [
            {"type": "introduced", "surface": "theme_drill", "at": T0 - timedelta(days=3)}]})
    return db


async def _fix_answer(db, correct, pid="g0_m10", asked_first=True):
    db.puzzle_attempts.docs.append({"user_id": UID, "puzzle_id": pid})
    attempt = {"puzzle_id": pid, "correct": correct, "at": T0, "measurement": {"assistance": "not_measured"}}
    return await am.find_answered(db, UID, attempt, {"fen": FEN, "pattern_type": "calculation_depth"},
                                  asked_first=asked_first)


def _new_events(db, key=TOPIC):
    doc = _topic(db, key) or {}
    return [e for e in doc.get("events") or [] if e.get("surface") == am.FIND_SURFACE]


def test_the_step_topic_is_the_habit_topic():
    assert am.plan_step_topic(STEP) == TOPIC
    assert am.plan_step_topic("opening:white:e4 e5:Nf3") == ""
    # The coach chose it: counted, unlike a puzzle's fallback label (find_topics).
    assert am.plan_step_topic("habit:gap:calculation_depth:x") == "calculation_depth"
    assert am.plan_step_topic(None) == ""


@pytest.mark.asyncio
@pytest.mark.parametrize("correct, code", [(True, am.RIGHT_ALONE), (False, am.WRONG)])
async def test_a_fix_answer_writes_exactly_one_event_under_its_step(correct, code):
    db = _db()
    out = await _fix_answer(db, correct)
    assert list(out) == [TOPIC] and len(out[TOPIC]) == 1
    events = _new_events(db)
    assert len(events) == 1
    ev = events[0]
    assert ev["answer"] == code and ev["ref"] == {"kind": "solve_attempt", "id": "g0_m10"}
    assert ev["help"] == am.HELP_NONE                            # FindFirst asks first: alone
    # Kept once: not also under the missed idea the move carries.
    assert _topic(db, "lesson:theme:fork") is None


@pytest.mark.asyncio
async def test_a_first_answer_on_a_new_topic_also_introduces_it():
    db = _db(introduced=False)
    out = await _fix_answer(db, True)
    assert out[TOPIC][0] == "introduced" and len(out[TOPIC]) == 2
    assert {e["answer"] for e in _new_events(db)} == {am.RIGHT_ALONE}


@pytest.mark.asyncio
async def test_a_find_that_is_not_a_fix_row_keeps_its_old_topic():
    db = _db()
    db.move_observations.docs.append({"user_id": UID, "game_id": "g9", "move_number": 12, "fen_before": FEN + "#9",
                                      "tactic_tags": [{"kind": "missed", "motif": "fork"}]})
    db.puzzle_attempts.docs.append({"user_id": UID, "puzzle_id": "g9_m12"})
    out = await am.find_answered(db, UID, {"puzzle_id": "g9_m12", "correct": True, "at": T0},
                                 {"fen": FEN + "#9", "pattern_type": "missed_tactic"}, asked_first=True)
    assert list(out) == ["lesson:theme:fork"]
    assert _new_events(db) == []


@pytest.mark.asyncio
async def test_an_opening_step_row_keeps_the_old_topic():
    db = _db(step_key="opening:white:e4 e5:Nf3")
    out = await _fix_answer(db, True)
    assert list(out) == ["lesson:theme:fork"]


@pytest.mark.asyncio
async def test_welcomes_case_a_move_with_no_concept_is_now_kept():
    """No missed tactic and only the unverified calculation_depth pattern:
    find_topics gives nothing, so before this the answer reached no topic."""
    db = _db(missed=None)
    assert await am.find_topics(db, UID, "g0_m10", FEN, "calculation_depth") == []
    out = await _fix_answer(db, False)
    assert out == {TOPIC: out[TOPIC]} and len(out[TOPIC]) == 1
    assert [e["answer"] for e in _new_events(db)] == [am.WRONG]


@pytest.mark.asyncio
async def test_an_unreadable_day_plan_never_loses_the_answer():
    db = _db()

    class _Broken:
        def find(self, *a, **k):
            raise RuntimeError("daily_plans down")
    db["daily_plans"] = _Broken()
    out = await _fix_answer(db, True)
    assert list(out) == ["lesson:theme:fork"]


@pytest.mark.asyncio
async def test_a_retry_row_counts_as_with_help_even_on_the_first_try():
    """The day card set the position as a labelled retry of one he has seen
    (daily_plan._fresh_or_retry): the answer-revealed rule, help "answer"."""
    db = _db()
    db.daily_plans.docs[1]["tasks"][0]["retry"] = True
    await _fix_answer(db, True)
    [ev] = [e for e in _new_events(db) if e.get("answer")]
    assert ev["answer"] == am.RIGHT_WITH_HELP
