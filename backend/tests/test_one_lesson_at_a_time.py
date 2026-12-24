"""One lesson at a time: every lesson writer reads the current lesson first
(docs/coach_keeps_its_lesson_scope.md, signed by Mohit 23 Dec; coordinator
condition 3).

From Mohit's account on 23 Dec: the letter's lesson led Home at 02:16, and at
02:44 objective_reading wrote a suspected piece_safety concern in the same
strand. That concern is the coach's memory of a possible new problem; it has
no lead flag, so it never led and never reached him. What could replace the
lesson was a NEW LETTER: its lesson is a proposer's lead too, and the newest
one is the lead's target. Here a new letter cannot replace the lesson being
taught, the reading's concern is kept but logged as behind the lesson, and
neither takes the lead.
"""
import os
import sys
from datetime import timedelta

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import coach_reading as cr_read  # noqa: E402
from services import coaching_objective as co  # noqa: E402
from services import coaching_relationship as cr  # noqa: E402
from services import objective_reading as orx  # noqa: E402
from tests.test_coaching_relationship_read import T0, UID  # noqa: E402
from tests.test_home_dashboard_reading import STORED  # noqa: E402
from tests.test_objectives_picker import _DB  # noqa: E402

LATER = T0 + timedelta(minutes=28)
WEEK_LATER = T0 + timedelta(days=8)
EVIDENCE = [{"kind": "game_move", "id": "G2:m14w"}, {"kind": "game_move", "id": "G3:m20w"}]
TODAY = {"topic_key": "piece_safety", "title": "Keeping your pieces safe", "chosen_from": "focus"}
OTHER_LETTER = {**STORED, "teach_first": {**STORED["teach_first"], "idea": "trade when you are ahead"},
                "moment": {**STORED["moment"], "move_number": 9}}


async def _letter_lesson(db, led=True):
    """The letter's lesson, as Home leads with it (the objective_lead event a
    student's visit records)."""
    topic = await cr_read.lead_from_reading(db, UID, STORED, now=T0)
    assert topic
    if led:
        await cr.record(db, UID, topic, "objective_lead", "objectives", now=T0 + timedelta(minutes=5),
                        strand="repair")
    return topic


async def _reading_proposes(db, topic="piece_safety", strand="repair"):
    log = orx._empty_log()
    await orx._propose(db, UID, topic, strand=strand, kind="does_not_notice", title="Keeping your pieces safe",
                       what_to_do="", evidence=EVIDENCE, now=LATER, log=log)
    return log


async def _objective(db, topic):
    doc = next((d for d in await cr.read_topics(db, UID) if d.get("topic_key") == topic), None)
    return co.objective_of(doc or {})


# ------------------------------------------------------- a new letter
@pytest.mark.asyncio
async def test_a_new_letter_does_not_replace_the_lesson_being_taught():
    db = _DB()
    letter = await _letter_lesson(db)
    assert await cr_read.lead_from_reading(db, UID, OTHER_LETTER, now=LATER) is None
    assert await _objective(db, cr_read.need_topic("trade when you are ahead")) is None
    assert co.current_lesson(await cr.read_topics(db, UID))["topic_key"] == letter


@pytest.mark.asyncio
async def test_a_week_later_the_lead_is_still_the_first_letters_lesson():
    """On the old code the second letter's lesson was written as a proposer's
    lead; once the week's hold ran out, it took the lead."""
    db = _DB()
    letter = await _letter_lesson(db)
    await cr_read.lead_from_reading(db, UID, OTHER_LETTER, now=LATER)
    lead, _ = co.choose_lead(TODAY, await cr.read_topics(db, UID), WEEK_LATER)
    assert lead["topic_key"] == letter


@pytest.mark.asyncio
async def test_a_lesson_not_yet_led_on_home_is_still_the_current_lesson():
    """Before his first visit records the lead, the proposer's lead is the lesson."""
    db = _DB()
    letter = await _letter_lesson(db, led=False)
    assert await cr_read.lead_from_reading(db, UID, OTHER_LETTER, now=LATER) is None
    assert co.current_lesson(await cr.read_topics(db, UID))["topic_key"] == letter


@pytest.mark.asyncio
async def test_once_the_lesson_is_dropped_a_new_letter_proposes_again():
    db = _DB()
    letter = await _letter_lesson(db)
    await cr.record(db, UID, letter, "objective_dropped", "objectives", now=T0 + timedelta(minutes=10),
                    strand="repair")
    assert await cr_read.lead_from_reading(db, UID, OTHER_LETTER, now=LATER) == \
        cr_read.need_topic("trade when you are ahead")


# ------------------------------------------------------- the reading of new games
@pytest.mark.asyncio
async def test_the_readings_concern_is_kept_behind_the_lesson_and_never_leads():
    db = _DB()
    letter = await _letter_lesson(db)
    log = await _reading_proposes(db)
    assert log["proposed"] == ["piece_safety"]
    assert log["behind_lesson"] == [{"topic_key": "piece_safety", "lesson": letter}]
    concern = await _objective(db, "piece_safety")
    assert concern["status"] == "suspected" and not concern["coach_lead"]
    topics = await cr.read_topics(db, UID)
    assert co.current_lesson(topics)["topic_key"] == letter
    for now in (LATER, WEEK_LATER):
        lead, change = co.choose_lead(TODAY, topics, now)
        assert lead["topic_key"] == letter and change is None


@pytest.mark.asyncio
async def test_another_strand_is_not_behind_the_lesson():
    db = _DB()
    await _letter_lesson(db)
    log = await _reading_proposes(db, topic="lesson:theme:fork", strand="learn")
    assert log["proposed"] == ["lesson:theme:fork"] and log["behind_lesson"] == []


@pytest.mark.asyncio
async def test_without_a_lesson_nothing_changes():
    db = _DB()
    log = await _reading_proposes(db)
    assert log["proposed"] == ["piece_safety"] and log["behind_lesson"] == []


# ------------------------------------------------------- the helper
def test_current_lesson_and_held_by_lesson():
    item = {"ref": {"kind": "game_move", "id": "G1:m3w"}, "url": "/home-dashboard?reading=1"}
    topics = [{"topic_key": "piece_safety", "events": [{"type": "objective_suspected", "at": T0}],
               "objective_plan": {"strand": "repair", "coach_lead": True, "proposed_by": "coach_pass",
                                  "investigate": [item]}}]
    assert co.current_lesson(topics)["topic_key"] == "piece_safety"
    assert co.held_by_lesson(topics, "piece_safety", "repair") is None
    assert co.held_by_lesson(topics, "king_safety", "repair")["topic_key"] == "piece_safety"
    assert co.held_by_lesson(topics, "king_safety", "learn") is None
    assert co.held_by_lesson([], "king_safety", "repair") is None
    dropped = [{**topics[0], "events": topics[0]["events"] + [{"type": "objective_dropped",
                                                               "at": T0 + timedelta(hours=1)}]}]
    assert co.current_lesson(dropped) is None
    answered = [{**topics[0], "objective_plan": {**topics[0]["objective_plan"],
                                                 "votes": [{"item": "G1:m3w", "vote": "confirm", "at": T0}]}}]
    assert co.current_lesson(answered) is None          # no exercise left


# ------------------------------------------------------- a lesson nobody is shown
@pytest.mark.asyncio
async def test_a_lesson_with_no_exercise_left_does_not_block_the_next_letter():
    """Coordinator, 23 Dec: after one wrong answer the letter's lesson is
    confirmed but has no exercise, so choose_lead lets it go and Home shows
    the code picker. It must not freeze the next letter. In V1 running out of
    exercises ends the lesson, until the fallback exercise (Q3) exists."""
    db = _DB()
    letter = await _letter_lesson(db)
    await co.answer_voted(db, UID, "G1:m3w", False, "none", now=T0 + timedelta(days=1))
    topics = await cr.read_topics(db, UID)
    assert (await _objective(db, letter))["status"] == "seen"
    lead, _ = co.choose_lead(TODAY, topics, T0 + timedelta(days=1))
    assert lead["topic_key"] == "piece_safety"             # Home shows the code picker's lesson
    assert co.current_lesson(topics) is None
    assert await cr_read.lead_from_reading(db, UID, OTHER_LETTER, now=T0 + timedelta(days=2)) == \
        cr_read.need_topic("trade when you are ahead")
