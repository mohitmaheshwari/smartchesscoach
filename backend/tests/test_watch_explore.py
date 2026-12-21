"""Watch phase 2, step 1: pause and try your own idea (docs/watch_explore_and_other_games_scope.md,
docs/intelligent_watch_scope.md). The page asks for it only when the session says explore; the
moves go through the review page's line board, recorded as coming from Watch."""
import asyncio
from pathlib import Path

from routes import coach_watch as r
from routes import line_board as lbr
from tests.test_watch_games import _db, _stop, _User, _view, _writing  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]


def test_explore_is_off_unless_the_switch_is_on(monkeypatch):
    monkeypatch.delenv(r.WATCH_EXPLORE_ENV, raising=False)
    assert r.watch_explore_on() is False
    monkeypatch.setenv(r.WATCH_EXPLORE_ENV, "1")
    assert r.watch_explore_on() is True
    monkeypatch.setenv(r.WATCH_EXPLORE_ENV, "true")       # only "1" turns it on
    assert r.watch_explore_on() is False


def test_a_ready_session_carries_the_switch(monkeypatch):
    monkeypatch.setattr(r, "db", _db())
    monkeypatch.setattr(r, "public_session", _view)
    r._speed_cache.update(at=0.0, speed=None)
    monkeypatch.delenv(r.WATCH_EXPLORE_ENV, raising=False)
    assert asyncio.run(r._state("ready"))["session"]["explore"] is False
    monkeypatch.setenv(r.WATCH_EXPLORE_ENV, "1")
    assert asyncio.run(r._state("ready"))["session"]["explore"] is True


def test_a_session_still_being_written_carries_it_too(monkeypatch):
    _writing(monkeypatch, [_stop(14)], 30)
    monkeypatch.setenv(r.WATCH_EXPLORE_ENV, "1")
    assert asyncio.run(r._state("new"))["session"]["explore"] is True


def test_both_compose_files_pass_the_switch_off_by_default():
    for name in ("docker-compose.yml", "docker-compose.prod.yml"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "- WATCH_EXPLORE=${WATCH_EXPLORE:-0}" in text, name


class _Events:
    def __init__(self): self.rows = []
    async def insert_one(self, doc): self.rows.append(doc)


class _DB:
    def __init__(self): self.line_board_events = _Events()


class _U:
    user_id = "u"


def _body(source):
    return lbr.LineMove(game_id="g", start_fen="8/8/8/8/8/8/8/K6k w - - 0 1", moves=[], move="Kb1", source=source)


def test_a_line_from_watch_is_recorded_as_watch_and_anything_else_as_review(monkeypatch):
    db = _DB()
    monkeypatch.setattr(lbr, "db", db)
    for source in ("watch", None, "review", "something-else"):
        asyncio.run(lbr._record(_U(), "g", _body(source), "move", {"student": {"san": "Kb1"}}))
    assert [row["source"] for row in db.line_board_events.rows] == ["watch", "review", "review", "review"]
