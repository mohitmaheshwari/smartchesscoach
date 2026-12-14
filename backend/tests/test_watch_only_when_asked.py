"""A game its owner is waiting on goes ahead of the automatic backlog (Mohit 2026-12-14).

His own coach game read "About 187 minutes left. In the queue." The worker queues
every active student's latest games as source "latest" and builds them oldest
first; a press on a game already queued that way returned early, so it stayed
behind the whole backlog.
"""
import asyncio
from types import SimpleNamespace

import routes.coach_watch as cw
from tests.test_watch_open_to_all import _match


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
             {"game_id": "busy", "status": "running", "source": "latest",
              "created_at": "2026-12-13T00:00:00+00:00"}]
    return rows


def _worker_order(rows):
    """The worker's own claim order (scripts/watch_session_worker.py)."""
    queued = [r for r in rows if r["status"] == "queued"]
    return [r["game_id"] for r in sorted(queued, key=lambda r: (r.get("source") != "pressed",
                                                                 r.get("created_at") or ""))]


def test_the_count_ahead_matches_the_worker_order():
    rows = _queue()
    order = _worker_order(rows)
    running = sum(1 for r in rows if r["status"] == "running")
    for r in rows:
        if r["status"] != "queued":
            continue
        counted = sum(1 for x in rows if _match(x, cw._ahead_query(r)))
        assert counted == running + order.index(r["game_id"]), r["game_id"]


def _db(monkeypatch, rows):
    db = SimpleNamespace(watch_queue=_AsyncColl(rows), watch_sessions=_AsyncColl(),
                         watch_worker=_AsyncColl([{"_id": "pc", "last_pass_at": None}]),
                         games=_AsyncColl([{"game_id": "mine", "user_id": "u1"}]))
    monkeypatch.setattr(cw, "db", db)
    monkeypatch.setattr(cw, "user_scope_filter", lambda user: {"user_id": user.user_id})

    async def speed():
        return {"position": 4.0, "stop": 60.0}
    monkeypatch.setattr(cw, "_speed", speed)
    return db


def _ahead_of_mine(db):
    mine = next(r for r in db.watch_queue.rows if r["game_id"] == "mine")
    return sum(1 for r in db.watch_queue.rows if _match(r, cw._ahead_query(mine)))


def test_opening_the_page_puts_an_automatic_game_first(monkeypatch):
    db = _db(monkeypatch, _queue())
    assert _ahead_of_mine(db) == 7          # the running one, the pressed one, five automatic
    asyncio.run(cw.get_watch("mine", user=SimpleNamespace(user_id="u1")))
    mine = next(r for r in db.watch_queue.rows if r["game_id"] == "mine")
    assert mine["source"] == "pressed"
    assert _ahead_of_mine(db) == 2          # the build running now and the game pressed earlier


def test_pressing_a_game_already_queued_puts_it_first(monkeypatch):
    db = _db(monkeypatch, _queue())
    out = asyncio.run(cw.request_watch("mine", user=SimpleNamespace(user_id="u1")))
    assert out["state"] == "preparing"
    assert next(r for r in db.watch_queue.rows if r["game_id"] == "mine")["source"] == "pressed"


def test_a_running_build_is_left_alone(monkeypatch):
    rows = _queue()
    for r in rows:
        if r["game_id"] == "mine":
            r["status"] = "running"
    db = _db(monkeypatch, rows)
    asyncio.run(cw.get_watch("mine", user=SimpleNamespace(user_id="u1")))
    mine = next(r for r in db.watch_queue.rows if r["game_id"] == "mine")
    assert mine["source"] == "latest" and mine["status"] == "running"
