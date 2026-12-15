"""Watch builds a game only when its student asks for it (Mohit 2026-12-14).

"no, not all games should go in watch, games should be moved in watch only when
user asks for it". Before, the worker queued every active student's latest games
by itself (source "latest"); those rows are never built now. Opening the page is
not asking: only the press counts. The waiting card counts only the games the
worker will really take before this one.
"""
import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import routes.coach_watch as cw
from tests.test_watch_open_to_all import _match

NOW = datetime.now(timezone.utc)
SOON = (NOW + timedelta(minutes=30)).isoformat()
PAST = (NOW - timedelta(minutes=30)).isoformat()
USER = SimpleNamespace(user_id="u1")


class _AsyncColl:
    def __init__(self, rows=()):
        self.rows = [dict(r) for r in rows]

    async def find_one(self, q, proj=None):
        for r in self.rows:
            if _match(r, q):
                return {k: v for k, v in r.items() if k != "_id"}
        return None

    async def update_one(self, q, upd, upsert=False):
        for r in self.rows:
            if _match(r, q):
                r.update(upd.get("$set", {}))
                return SimpleNamespace(modified_count=1)
        if upsert:
            self.rows.append({**{k: v for k, v in q.items() if not isinstance(v, dict)},
                              **upd.get("$setOnInsert", {}), **upd.get("$set", {})})
        return SimpleNamespace(modified_count=0)

    async def count_documents(self, q):
        return sum(1 for r in self.rows if _match(r, q))


def _queue():
    rows = [{"game_id": f"auto{i}", "status": "queued", "source": "latest",
             "created_at": f"2026-12-14T0{i}:00:00+00:00"} for i in range(1, 6)]
    rows += [{"game_id": "mine", "user_id": "u1", "status": "queued", "source": "latest",
              "created_at": "2026-12-14T09:00:00+00:00"},
             {"game_id": "pressed_earlier", "status": "queued", "source": "pressed",
              "created_at": "2026-12-14T08:00:00+00:00", "pressed_at": "2026-12-14T08:00:00+00:00"},
             # pressed later, though the old automatic queue made its row first
             {"game_id": "pressed_later", "status": "queued", "source": "pressed",
              "created_at": "2026-12-13T08:00:00+00:00", "pressed_at": "2026-12-14T08:30:00+00:00"},
             {"game_id": "busy", "status": "running", "source": "latest", "lease_until": SOON,
              "created_at": "2026-12-13T00:00:00+00:00"},
             {"game_id": "dead", "status": "running", "source": "latest", "lease_until": PAST,
              "created_at": "2026-12-12T00:00:00+00:00"}]
    return rows


def _db(monkeypatch, rows):
    db = SimpleNamespace(watch_queue=_AsyncColl(rows), watch_sessions=_AsyncColl(),
                         watch_worker=_AsyncColl([{"_id": "pc", "last_pass_at": None}]),
                         games=_AsyncColl([{"game_id": g, "user_id": "u1"} for g in ("mine", "dead", "busy")]))
    monkeypatch.setattr(cw, "db", db)
    monkeypatch.setattr(cw, "user_scope_filter", lambda user: {"user_id": user.user_id})

    async def speed():
        return {"position": 4.0, "stop": 60.0}
    monkeypatch.setattr(cw, "_speed", speed)
    return db


def _row(db, gid):
    return next(r for r in db.watch_queue.rows if r["game_id"] == gid)


def test_the_count_ahead_matches_the_worker_order():
    """scripts/watch_session_worker.py: pressed rows only, earliest press first."""
    rows = _queue()
    pressed = sorted((r for r in rows if r["source"] == "pressed" and r["status"] == "queued"),
                     key=lambda r: r["pressed_at"])
    running_now = 1                          # "busy"; "dead" will never finish
    for i, r in enumerate(pressed):
        counted = sum(1 for x in rows if _match(x, cw._ahead_query(r)))
        assert counted == running_now + i, r["game_id"]


def test_an_automatic_row_is_not_preparing_it_shows_the_button(monkeypatch):
    db = _db(monkeypatch, _queue())
    out = asyncio.run(cw.get_watch("mine", user=USER))
    assert out["state"] == "not_started"
    assert _row(db, "mine")["source"] == "latest"     # opening the page is not asking


def test_pressing_makes_the_game_the_students_and_counts_only_real_work(monkeypatch):
    db = _db(monkeypatch, _queue())
    out = asyncio.run(cw.request_watch("mine", user=USER))
    assert out["state"] == "preparing"
    mine = _row(db, "mine")
    assert mine["source"] == "pressed" and mine["status"] == "queued" and mine["pressed_at"]
    # the build running now and the two games pressed before; no automatic rows
    assert sum(1 for r in db.watch_queue.rows if _match(r, cw._ahead_query(mine))) == 3


def test_an_automatic_build_running_now_is_shown_and_left_alone(monkeypatch):
    db = _db(monkeypatch, _queue())
    assert asyncio.run(cw.get_watch("busy", user=USER))["state"] == "preparing"
    asyncio.run(cw.request_watch("busy", user=USER))
    assert _row(db, "busy")["source"] == "latest" and _row(db, "busy")["status"] == "running"


def test_an_automatic_build_that_died_can_be_pressed(monkeypatch):
    db = _db(monkeypatch, _queue())
    assert asyncio.run(cw.get_watch("dead", user=USER))["state"] == "not_started"
    assert asyncio.run(cw.request_watch("dead", user=USER))["state"] == "preparing"
    assert _row(db, "dead")["source"] == "pressed" and _row(db, "dead")["status"] == "queued"


def test_the_games_list_waits_only_behind_real_work(monkeypatch):
    _db(monkeypatch, _queue())
    assert asyncio.run(cw._busy()) == 3      # two pressed rows and the build running now
