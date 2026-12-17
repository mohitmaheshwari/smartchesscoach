"""The AI lesson slot (Milestone 1, Step 3, part D): a lesson the AI built for
the student takes the NEW slot ahead of the curriculum map; with none, the day
is what it was. Read through services.ai_lessons.lesson_for_today (part L,
smartchesscoach-86); stubbed here."""
import asyncio
import copy
import os
import sys
import types
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import daily_plan as dp
from tests.test_living_plan import NOW, Coll, stored_day

WED = date(2026, 12, 16)
LESSON = {"lesson_id": "L7", "title": "Turn a won game into a win.",
          "text": "You were winning in three games this week and let it go.",
          "url": "/lesson/L7", "topic_key": "converting_advantage", "finished_at": None}
CLASS = {"id": "steps:captures", "family": "basics", "title": "Look for captures", "reason_text": "",
         "kind": "habit", "state": "new", "reason_code": "level"}


def stub(monkeypatch, lesson):
    """services.ai_lessons as part L will ship it, returning `lesson`."""
    calls = []

    async def lesson_for_today(db, user_id, day, tz=None):
        calls.append((user_id, day, tz))
        return copy.deepcopy(lesson)

    monkeypatch.setitem(sys.modules, "services.ai_lessons", types.SimpleNamespace(lesson_for_today=lesson_for_today))
    return calls


def test_the_ai_lesson_takes_new_ahead_of_the_curriculum():
    row = dp.pick_new(1300, {}, set(), list(dp.NEW_KINDS), plan={"ai_lesson": LESSON, "basics": CLASS})
    assert row["id"] == "ai_lesson:L7" and row["kind"] == "ai_lesson"
    assert row["url"] == "/lesson/L7" and row["title"] == LESSON["title"] and row["text"] == LESSON["text"]
    assert row["ticks"] == dp.AI_LESSON_TICKS and row["topic_key"] == "converting_advantage"


def test_with_no_lesson_the_day_is_what_it_was():
    with_none = dp.pick_new(1300, {}, set(), list(dp.NEW_KINDS), plan={"ai_lesson": None, "basics": CLASS})
    without = dp.pick_new(1300, {}, set(), list(dp.NEW_KINDS), plan={"basics": CLASS})
    assert with_none == without and with_none["id"] != "ai_lesson:L7"


def test_a_lesson_missing_its_page_or_title_is_not_shown():
    for broken in ({**LESSON, "url": ""}, {**LESSON, "title": None}, {**LESSON, "lesson_id": ""}):
        assert dp.ai_lesson_task(broken) is None


def test_a_lesson_already_done_on_an_earlier_day_is_not_offered_again():
    row = dp.pick_new(1300, {}, {"ai_lesson:L7"}, list(dp.NEW_KINDS), plan={"ai_lesson": LESSON, "basics": CLASS})
    assert row["id"] != "ai_lesson:L7"


def test_no_builder_deployed_means_no_lesson(monkeypatch):
    monkeypatch.setitem(sys.modules, "services.ai_lessons", None)       # import fails
    assert asyncio.run(dp.ai_lesson(None, "u", "2026-12-16")) is None


def test_a_builder_that_fails_does_not_break_the_day(monkeypatch):
    async def broken(db, user_id, day):
        raise RuntimeError("down")

    monkeypatch.setitem(sys.modules, "services.ai_lessons", types.SimpleNamespace(lesson_for_today=broken))
    assert asyncio.run(dp.ai_lesson(None, "u", "2026-12-16")) is None


def test_it_is_done_when_the_builder_marks_it_finished_never_by_opening(monkeypatch):
    row = {**dp.ai_lesson_task(LESSON), "slot": "new"}
    calls = stub(monkeypatch, LESSON)
    tasks = [copy.deepcopy(row)]
    assert asyncio.run(dp.lessons_finished(None, "u", tasks, "2026-12-16")) == set()
    stub(monkeypatch, {**LESSON, "finished_at": NOW})
    finished = asyncio.run(dp.lessons_finished(None, "u", tasks, "2026-12-16"))
    assert finished == {"L7"}
    assert dp.apply_proofs(tasks, {}, {}, {}, NOW, lessons_finished=finished) and tasks[0]["done_at"] == NOW
    # Another lesson finished is not this one.
    stub(monkeypatch, {**LESSON, "lesson_id": "L8", "finished_at": NOW})
    assert asyncio.run(dp.lessons_finished(None, "u", [copy.deepcopy(row)], "2026-12-16")) == set()
    # No read at all once the row is done.
    calls = stub(monkeypatch, LESSON)
    assert asyncio.run(dp.lessons_finished(None, "u", tasks, "2026-12-16")) == set() and calls == []
    # Opening the lesson is not finishing it.
    coll = Coll(stored_day([copy.deepcopy(row)]))
    assert asyncio.run(dp.tick({dp.COLLECTION: coll}, "u", row["id"], "UTC", now=NOW)) is False
    assert coll.writes == []


def test_the_lesson_reaches_the_day_through_build_tasks():
    tasks = dp.build_tasks({"rating": 1300}, {}, [], WED, plan={"level": 1300, "ai_lesson": LESSON}, due={})
    new = next(t for t in tasks if t["slot"] == "new")
    assert new["id"] == "ai_lesson:L7"


def test_his_time_zone_reaches_the_builder_when_the_day_card_has_it(monkeypatch):
    calls = stub(monkeypatch, {**LESSON, "finished_at": NOW})
    row = {**dp.ai_lesson_task(LESSON), "slot": "new"}
    assert asyncio.run(dp.lessons_finished(None, "u", [row], "2026-12-16", "America/New_York")) == {"L7"}
    assert calls[-1] == ("u", "2026-12-16", "America/New_York")
    asyncio.run(dp.ai_lesson(None, "u", "2026-12-16"))
    assert calls[-1] == ("u", "2026-12-16", None)


def test_a_builder_without_the_tz_argument_still_answers(monkeypatch):
    async def old(db, user_id, day):
        return copy.deepcopy(LESSON)

    monkeypatch.setitem(sys.modules, "services.ai_lessons", types.SimpleNamespace(lesson_for_today=old))
    assert asyncio.run(dp.ai_lesson(None, "u", "2026-12-16"))["lesson_id"] == "L7"
