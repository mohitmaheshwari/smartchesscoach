"""9H wiring: a clock lead is led once clock practice holds positions for him.

The 9C guard (coordinator, 18 Dec): point {"habit": "clock"} at clock
practice when it is ready, and the day card renders it. Until then the
clock lead is named, not led (tests/test_objectives_lead.py).
"""
import asyncio
from datetime import date, datetime, timedelta, timezone

import pytest

from services import clock_practice as clk
from services import coaching_objective as co
from services import coaching_relationship as cr
from services import daily_plan as dp
from tests.test_coaching_relationship_read import T0, UID
from tests.test_objectives_lead import TODAY, _topics, _write
from tests.test_objectives_picker import _DB

NUMBER_WORDS = ("one", "two", "three", "four", "five", "twice", "minute", "second")


def _with_positions(topics, n):
    """His topics as the reader returns them, with n kept clock positions on
    the time_management document (services/clock_practice.keep writes them)."""
    out = [dict(d) for d in topics]
    doc = next((d for d in out if d.get("topic_key") == clk.TOPIC), None)
    if doc is None:
        doc = {"user_id": UID, "topic_key": clk.TOPIC, "events": []}
        out.append(doc)
    doc["clock_positions"] = [{"game_id": f"G{i}", "position_id": f"game_G{i}_m40"} for i in range(n)]
    return out


async def _clock_objective(topic, teach):
    db = _DB()
    await _write(db, topic, "repair", "seen", kind="does_not_apply", lead=True,
                 title="Reach the endgame with time left", teach=teach)
    return await _topics(db)


def test_ready_is_the_length_of_one_run():
    assert co.clock_practice_ready([]) == 0
    assert co.clock_practice_ready(_with_positions([], 3)) == 3
    assert co.clock_practice_ready(_with_positions([], clk.DRILL_SIZE + 4)) == clk.DRILL_SIZE
    assert co.clock_practice_ready([{"topic_key": "piece_safety", "clock_positions": [{}]}]) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("topic,teach", [("need:endgame_clock", {"habit": "clock"}), ("time_management", None)])
async def test_a_clock_lead_is_led_by_clock_practice_once_it_has_positions(topic, teach):
    topics = await _clock_objective(topic, teach)
    assert co.choose_lead(TODAY, topics, T0) == (TODAY, None)            # not built yet: named, not led
    lead, change = co.choose_lead(TODAY, _with_positions(topics, 4), T0)
    assert lead["chosen_from"] == "coach_lead" and lead["topic_key"] == topic
    assert lead["activity"] == {"slot": "develop", "kind": "clock_practice", "url": clk.ENTRY_URL, "count": 4}
    assert change == {"topic_key": topic, "strand": "repair"}


@pytest.mark.asyncio
async def test_the_day_card_opens_clock_practice_and_ticks_only_by_tries():
    topics = _with_positions(await _clock_objective("need:endgame_clock", {"habit": "clock"}), 5)
    lead, _ = co.choose_lead(TODAY, topics, T0)
    day = date(2026, 12, 17)
    task = dp.objective_task(lead, 1200, (), day, [])
    assert task["slot"] == "develop" and task["url"] == clk.ENTRY_URL and task["objective"] == "need:endgame_clock"
    assert task["id"] == f"clock_practice:{day.isoformat()}"
    assert task["develop"] == dp.CLOCK_DEVELOP and task["ticks"] == dp.DEVELOP_TICKS and task["count"] == 5
    assert task["text"].startswith("This is part of what we are working on: reach the endgame with time left.")
    text = f"{task['title']} {task['text']}".lower()
    assert not any(ch.isdigit() for ch in text)
    assert not any(f" {w} " in f" {text} " for w in NUMBER_WORDS)
    # It takes the develop slot of the day; the regular Develop row waits.
    built = dp.build_tasks({"rating": 1200}, {}, [], day, lead_task=task)
    assert [t["id"] for t in built if t.get("slot") == "develop"] == [task["id"]]
    # Ticked by his tries, never by opening: four of five is not done.
    rows = [dict(task)]
    assert not dp.apply_proofs(rows, {}, {}, {}, T0, develop_today={dp.CLOCK_DEVELOP: 4})
    assert dp.apply_proofs(rows, {}, {}, {}, T0, develop_today={dp.CLOCK_DEVELOP: 5}) and rows[0]["done_at"] == T0


def test_a_clock_run_done_is_not_the_weeks_develop():
    day = date(2026, 12, 17)
    clock_done = [{"day": day.isoformat(), "tasks": [{"slot": "develop", "develop": dp.CLOCK_DEVELOP, "done_at": T0}]}]
    assert not dp.develop_done_this_week(clock_done, day)
    probe_done = [{"day": day.isoformat(), "tasks": [{"slot": "develop", "develop": "probe", "done_at": T0}]}]
    assert dp.develop_done_this_week(probe_done, day)


def test_todays_clock_tries_are_counted_from_coach_memory():
    db = _DB()
    tz = timezone(timedelta(hours=5, minutes=30))
    day = date(2026, 12, 17)
    noon = datetime(2026, 12, 17, 6, 30, tzinfo=timezone.utc)            # 12:00 his time
    events = [{"type": "practice_completed", "surface": clk.SOURCE, "at": noon},
              {"type": "practice_completed", "surface": clk.SOURCE, "at": noon.replace(tzinfo=None)},
              {"type": "practice_started", "surface": clk.SOURCE, "at": noon},
              {"type": "practice_completed", "surface": "objective_practice", "at": noon},
              {"type": "practice_completed", "surface": clk.SOURCE, "at": noon - timedelta(days=1)}]
    asyncio.run(db.coaching_topics.update_one({"user_id": UID, "topic_key": clk.TOPIC},
                                              {"$set": {"events": events}}, upsert=True))
    rows = [{"slot": "develop", "develop": dp.CLOCK_DEVELOP}]
    assert asyncio.run(dp.develop_answers(db, UID, rows, day, tz)) == {dp.CLOCK_DEVELOP: 2}


@pytest.mark.asyncio
async def test_saying_the_clock_was_the_problem_moves_to_clock_practice_once_ready():
    """A seen objective he explained with "the clock": the old "not ready
    yet" reason until clock practice has positions, then clock practice with
    its own reason."""
    obj = {"strand": "repair", "status": "seen", "topic_key": "lesson:steps:threats",
           "teach": {"idea": "steps:threats"}, "method": {"why": "clock", "at": T0}}
    assert co.activity_of(obj)["method"] == "clock" and co.activity_of(obj)["kind"] == "lesson"
    act = co.activity_of(obj, 3)
    assert act == {"slot": "develop", "kind": "clock_practice", "url": clk.ENTRY_URL, "count": 3, "method": "clock",
                   "said_at": T0}
    lead = {"chosen_from": "coach_lead", "topic_key": "lesson:steps:threats", "title": "Answer the threat first",
            "activity": act}
    task = dp.objective_task(lead, 1200, (), date(2026, 12, 17), [])
    assert co.METHOD_REASONS_READY["clock"] in task["text"]
    assert "not ready yet" not in task["text"]
    assert not any(ch.isdigit() for ch in task["text"])


# --------------------------------------------------------------------------
# Game Review: the clock line (scope item 5), from the watch's own verdict
# --------------------------------------------------------------------------
from tests.test_clock_note import game as clock_game  # noqa: E402

ADVICE_AT = datetime(2026, 11, 20, tzinfo=timezone.utc)


def _watched(habit="twice_your_time", since=ADVICE_AT, events=None):
    return {"topic_key": clk.TOPIC, "watch": {"since": since},
            "events": events if events is not None else [{"type": "advice_given", "habit": habit, "at": since}]}


def _flagged(me_white=True):
    return clock_game(gid="a", me_white=me_white, me=lambda n: 600 - 14 * n, them=lambda n: 600 - 4 * n,
                      termination="timeout", result="0-1" if me_white else "1-0")


def test_the_review_line_is_the_watch_verdict_at_the_habits_move():
    line = clk.review_line(_watched(), _flagged())
    assert line == {"move_number": 35, "ply": 69, "colour": "white", "outcome": "missed",
                    "text": clk.REVIEW_LINES[("twice_your_time", "missed")]}
    black = clk.review_line(_watched(), _flagged(me_white=False))
    assert black["move_number"] == 35 and black["ply"] == 70 and black["colour"] == "black"
    kept = clock_game(gid="b", me=lambda n: 600 - 14 * n, them=lambda n: 600 - 4 * n, result="1-0")
    assert clk.review_line(_watched(), kept)["outcome"] == "handled"
    # The same verdict the watch counts for this game.
    watch = cr.chances(clk.TOPIC, [_flagged()], [], "twice_your_time")
    assert [c["outcome"] for c in watch] == ["missed"]


def test_no_line_where_the_watch_would_not_judge_the_game():
    g = _flagged()
    assert clk.review_line(None, g) is None
    assert clk.review_line({"topic_key": clk.TOPIC, "events": []}, g) is None                  # not watched
    assert clk.review_line(_watched(events=[{"type": "advice_given", "at": ADVICE_AT}]), g) is None   # no habit
    assert clk.review_line(_watched(since=datetime(2026, 12, 5, tzinfo=timezone.utc)), g) is None   # before advice
    assert clk.review_line(_watched(), {**g, "platform": "chessguru"}) is None                 # not independent
    calm = clock_game(gid="c", me=lambda n: 600 - 6 * n, them=lambda n: 600 - 5 * n)
    assert clk.review_line(_watched(), calm) is None                                           # no chance


def test_review_lines_carry_no_number_and_claim_only_what_was_checked():
    import re
    number = re.compile(r"\d|\b(one|two|three|four|five|six|seven|eight|nine|ten|twice|half|third|dozen)\b", re.I)
    for text in clk.REVIEW_LINES.values():
        assert not number.search(text), text
        assert "safe" not in text.lower()        # the judge checks the clock, never the moves


def test_review_line_for_reads_his_game_and_topic():
    db = _DB()
    asyncio.run(db.games.update_one({"game_id": "a"}, {"$set": {**_flagged(), "user_id": UID}}, upsert=True))
    asyncio.run(db.coaching_topics.update_one({"user_id": UID, "topic_key": clk.TOPIC},
                                              {"$set": _watched()}, upsert=True))
    assert asyncio.run(clk.review_line_for(db, UID, "a"))["outcome"] == "missed"
    assert asyncio.run(clk.review_line_for(db, "someone_else", "a")) is None
