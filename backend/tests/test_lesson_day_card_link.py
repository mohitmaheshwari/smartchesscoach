"""The day card opens a lesson only when the student has positions for it;
otherwise it keeps the theme drill exactly as before. A lesson with no
positions sends the student to that same drill (coordinator, 17 Dec)."""
from __future__ import annotations

import os
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

os.environ.setdefault("JWT_SECRET", "test-only-secret")

from services import checks_first_lesson as cf  # noqa: E402
from services import daily_plan as dp  # noqa: E402
from services import defensive_move_lesson as dm  # noqa: E402

UID = "user_card_test"
NOW = datetime(2026, 12, 17, 10, tzinfo=timezone.utc)
PICK = {"id": "theme:defensive_move", "reason_text": "This idea has come up in your own games.",
        "reason_code": "in_games"}


class _Obs:
    def __init__(self, n):
        self.n, self.asked = n, []

    async def count_documents(self, flt, limit=0):
        self.asked.append((flt, limit))
        return min(self.n, limit) if limit else self.n


class _Cursor:
    def __init__(self, docs):
        self.docs = list(docs)

    def __aiter__(self):
        self._it = iter(self.docs)
        return self

    async def __anext__(self):
        try:
            return next(self._it)
        except StopIteration:
            raise StopAsyncIteration


class _Topics:
    def __init__(self, docs=()):
        self.docs = list(docs)

    async def find_one(self, flt, proj=None):
        return next((d for d in self.docs if d["user_id"] == flt["user_id"]
                     and d["topic_key"] == flt["topic_key"]), None)

    def find(self, flt, proj=None):
        keys = set(flt["topic_key"]["$in"])
        return _Cursor(d for d in self.docs if d["user_id"] == flt["user_id"] and d["topic_key"] in keys)


def _db(rows=0, topics=()):
    return SimpleNamespace(move_observations=_Obs(rows), coaching_topics=_Topics(topics))


@pytest.fixture
def supply(monkeypatch):
    monkeypatch.setattr(dp, "supply_in_window", lambda theme, low, high: 10_000)


# -- the card: lesson with positions, drill without ---------------------------

@pytest.mark.asyncio
async def test_with_own_game_rows_the_card_opens_the_lesson(supply):
    db = _db(rows=5)
    pick = await dp.lesson_link(db, UID, PICK)
    # One cheap count, capped at 3: no engine, no full read.
    assert db.move_observations.asked == [({"user_id": UID, "ignored_opponent_threat": True,
                                            "cp_loss": {"$gte": 150}}, 3)]
    task = dp.curriculum_theme_task(pick, 1895)
    assert task["url"] == "/lessons/defensive-move"
    assert task["action"] == "lesson" and task["topic"] == dm.TOPIC_KEY and task["count"] == 3
    assert task["ticks"] == "answers"          # opening it never ticks it (DayCard, tick())
    assert task["id"] == "theme:defensive_move"
    assert task["drill_url"] == "/training/theme/theme-defensive_move?count=6&from=today"


@pytest.mark.asyncio
async def test_without_enough_rows_the_card_keeps_the_drill_exactly(supply):
    before = dp.curriculum_theme_task(PICK, 1895)
    pick = await dp.lesson_link(_db(rows=2), UID, PICK)
    assert pick == PICK
    assert dp.curriculum_theme_task(pick, 1895) == before
    assert before["url"] == "/training/theme/theme-defensive_move?count=6&from=today"
    assert before["action"] == "puzzles"


@pytest.mark.asyncio
async def test_an_idea_with_no_lesson_is_untouched():
    pick = {"id": "theme:fork", "reason_text": "x"}
    db = _db(rows=50)
    assert await dp.lesson_link(db, UID, pick) is pick
    assert db.move_observations.asked == []
    assert await dp.lesson_link(db, UID, None) is None


@pytest.mark.asyncio
async def test_checks_first_links_while_a_position_is_unanswered(monkeypatch, supply):
    positions = [{"id": "cf01", "fen": "7k/4P3/8/8/8/8/8/K7 w - - 0 1"},
                 {"id": "cf02", "fen": "k7/8/8/8/N7/8/8/R3K3 w - - 0 1"}]
    monkeypatch.setattr(cf, "load_lesson", lambda: {"positions": positions})
    pick = {"id": cf.IDEA_ID, "reason_text": "A good next idea at your level."}
    linked = await dp.lesson_link(_db(), UID, pick)
    task = dp.curriculum_theme_task(linked, 1000)
    assert task["url"] == "/lessons/checks-first" and task["topic"] == cf.TOPIC_KEY
    assert task["drill_url"] == "/training/theme/theme-mate_in_one?count=6&from=today"

    seen = {"user_id": UID, "topic_key": cf.TOPIC_KEY,
            "events": [{"surface": cf.SURFACE, "ref": {"kind": "lesson", "id": cf.item_id(p)}} for p in positions]}
    assert await dp.lesson_link(_db(topics=[seen]), UID, pick) == pick


@pytest.mark.asyncio
async def test_checks_first_not_built_keeps_the_drill(monkeypatch):
    def missing():
        raise cf.LessonNotReady("no file")

    monkeypatch.setattr(cf, "load_lesson", missing)
    pick = {"id": cf.IDEA_ID, "reason_text": "x"}
    assert await dp.lesson_link(_db(), UID, pick) == pick


@pytest.mark.asyncio
async def test_a_failing_check_keeps_the_drill(monkeypatch):
    async def boom(db, user_id):
        raise RuntimeError("db down")

    monkeypatch.setattr(dm, "card_ready", boom)
    assert await dp.lesson_link(_db(rows=9), UID, PICK) == PICK


# -- the tick: answers kept today, the threat tap not counted -----------------

@pytest.mark.asyncio
async def test_a_lesson_task_is_done_after_three_answers_today():
    start, end = NOW.replace(hour=0), NOW.replace(hour=0) + timedelta(days=1)
    ev = lambda h, rid, answer="right_alone": {"at": NOW.replace(hour=h), "answer": answer,  # noqa: E731
                                               "surface": dm.SURFACE, "ref": {"kind": "lesson", "id": rid}}
    doc = {"user_id": UID, "topic_key": dm.TOPIC_KEY,
           "events": [ev(8, "defensive_move:aaa:threat", "right_with_help"), ev(8, "defensive_move:aaa"),
                      ev(9, "defensive_move:bbb", "wrong"),
                      {**ev(9, "defensive_move:old"), "at": NOW - timedelta(days=1)}]}
    got = await dp.lesson_answers_today(_db(topics=[doc]), UID, [dm.TOPIC_KEY], start, end)
    assert got == {dm.TOPIC_KEY: 2}

    task = {"id": "theme:defensive_move", "action": "lesson", "topic": dm.TOPIC_KEY, "count": 3}
    assert dp.apply_proofs([task], got, {}, {}, NOW) is False and not task.get("done_at")
    doc["events"].append(ev(10, "defensive_move:ccc"))
    got = await dp.lesson_answers_today(_db(topics=[doc]), UID, [dm.TOPIC_KEY], start, end)
    assert dp.apply_proofs([task], got, {}, {}, NOW) is True and task["done_at"] == NOW


# -- the page's way out when there are no positions ---------------------------

def test_the_lesson_names_the_drill_for_its_idea(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from routes import lessons
    from routes.auth import get_current_user

    async def counts(db, user_id):
        return {"games": 4, "n": 0}

    async def state(db, user_id, missed_in_games=False):
        return {"state": "no_evidence", "next": {"phase": "guided"}, "picker": None}

    monkeypatch.setattr(dm, "threat_counts", counts)
    monkeypatch.setattr(dm, "state_and_next", state)
    app = FastAPI()
    app.include_router(lessons.router, prefix="/api")
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(user_id=UID)
    r = TestClient(app).get("/api/lessons/defensive-move")
    assert r.status_code == 200
    assert r.json()["drill_url"] == "/training/theme/theme-defensive_move?count=6&from=today"
