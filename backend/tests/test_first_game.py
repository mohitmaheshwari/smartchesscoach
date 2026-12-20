"""A new student's first game: the right one, first in the queue, queued once."""
import asyncio

import httpx
import pytest
from fastapi import BackgroundTasks

import analysis_worker
import journey_service as js
import routes.analysis as ra
import routes.journey as rj
from services import first_game as fg

FULL = "[Event \"x\"]\n\n" + " ".join(f"{n}. Nf3 Nf6" for n in range(1, 15))
WALKOUT = "[Date \"2026.10.10\"]\n\n1. e4 e5 2. Nf3 0-1"


def game(gid, day, result="1-0", colour="white", pgn=FULL):
    return {"game_id": gid, "date_played": day, "result": result, "user_color": colour, "pgn": pgn}


def matches(doc, query):
    for field, want in query.items():
        have = doc.get(field)
        if isinstance(want, dict):
            if "$in" in want and have not in want["$in"]:
                return False
        elif field != "$or" and have != want:
            return False
    return True


class Cursor(list):
    async def to_list(self, _n):
        return list(self)


class Coll:
    def __init__(self, docs=()):
        self.docs = list(docs)

    def find(self, q, *_a):
        return Cursor(d for d in self.docs if matches(d, q))

    async def find_one(self, q, *_a):
        if "$or" in q:
            return None
        return next((d for d in self.docs if matches(d, q)), None)

    async def insert_one(self, doc):
        self.docs.append(doc)

    async def update_one(self, q, u):
        hit = next((d for d in self.docs if matches(d, q)), None)
        if hit:
            hit.update(u["$set"])
        return type("R", (), {"matched_count": int(bool(hit))})


class DB:
    def __init__(self, **colls):
        for name in ("games", "users", "analysis_queue", "game_analyses"):
            setattr(self, name, Coll(colls.get(name, ())))


class U:
    user_id = "u1"


# ── which game ──────────────────────────────────────────────────────────

def test_the_newest_loss_is_first():
    won, old_loss, loss = game("won", "2026.12.09"), game("old", "2026.10.01", "0-1"), game("loss", "2026-12-01", "0-1")
    assert fg.pick_first_game([old_loss, won, loss])["game_id"] == "loss"


def test_a_black_players_win_is_not_a_loss():
    assert fg.pick_first_game([game("win", "2026.12.09", "0-1", "black"),
                               game("loss", "2026.12.01", "1-0", "black")])["game_id"] == "loss"


def test_a_walkout_is_passed_over_unless_it_is_all_there_is():
    walkout = game("w", "2026.12.09", "0-1", pgn=WALKOUT)
    assert fg.pick_first_game([walkout, game("full", "2026.12.01", "0-1")])["game_id"] == "full"
    assert fg.pick_first_game([walkout])["game_id"] == "w"
    assert fg.pick_first_game([]) is None


def test_windows_line_endings_do_not_hide_the_moves():
    assert fg.is_real_game(FULL.replace("\n", "\r\n"))
    assert not fg.is_real_game(WALKOUT.replace("\n", "\r\n"))


# ── the queue ───────────────────────────────────────────────────────────

def test_a_waiting_row_is_raised_not_repeated():
    db = DB(analysis_queue=[{"game_id": "a", "status": "pending", "priority": 10}])
    asyncio.run(fg.put_at_front(db, game("a", "2026.12.09"), "u1"))
    assert [r["priority"] for r in db.analysis_queue.docs] == [100]


@pytest.mark.parametrize("db", [
    DB(analysis_queue=[{"game_id": "a", "status": "processing", "priority": 100}]),
    DB(game_analyses=[{"game_id": "a"}]),
], ids=["a worker has it", "already analysed"])
def test_a_game_in_hand_is_not_queued_again(db):
    before = len(db.analysis_queue.docs)
    asyncio.run(fg.put_at_front(db, game("a", "2026.12.09"), "u1"))
    assert len(db.analysis_queue.docs) == before


def test_a_game_with_no_row_gets_a_whole_one():
    db = DB()
    asyncio.run(fg.put_at_front(db, game("a", "2026.12.09"), "u1"))
    row, = db.analysis_queue.docs
    assert (row["status"], row["priority"], row["pgn"], row["user_color"]) == ("pending", 100, FULL, "white")


# ── first-aha ───────────────────────────────────────────────────────────

def first_aha(monkeypatch, db, on_sync=lambda: None):
    calls = []

    async def sync(_db, _uid, _doc):
        calls.append(1)
        on_sync()

    monkeypatch.setattr(js, "sync_user_games", sync)
    monkeypatch.setattr(rj, "db", db)
    tasks = BackgroundTasks()
    out = asyncio.run(rj.first_aha(tasks, U()))
    return out, calls, tasks


def test_first_aha_answers_before_the_sync(monkeypatch):
    db = DB(users=[{"user_id": "u1"}], games=[{**game("loss", "2026.12.01", "0-1"), "user_id": "u1"}])
    out, calls, tasks = first_aha(monkeypatch, db)
    assert out == {"game_id": "loss", "was_loss": True}
    assert calls == [] and len(tasks.tasks) == 1
    asyncio.run(tasks())
    assert calls == [1]


def test_first_aha_waits_for_the_sync_when_there_is_nothing_to_show(monkeypatch):
    db = DB(users=[{"user_id": "u1"}])
    out, calls, tasks = first_aha(
        monkeypatch, db, lambda: db.games.docs.append({**game("new", "2026.12.01"), "user_id": "u1"}))
    assert out == {"game_id": "new", "was_loss": False}
    assert calls == [1] and tasks.tasks == []


def test_first_aha_with_no_games_anywhere(monkeypatch):
    out, _, _ = first_aha(monkeypatch, DB())
    assert out == {"game_id": None, "reason": "no_games"}


# ── the import ──────────────────────────────────────────────────────────

def month(month_no, count):
    """One archive as Chess.com sends it, newest game first. Game `1` of the
    month is the player's only loss."""
    return "\n\n".join(
        f'[Event "Live Chess"]\n[Site "Chess.com"]\n[Date "2026.{month_no}.{day:02d}"]\n[White "me"]\n[Black "opp"]\n'
        f'[Result "{"0-1" if day == 1 else "1-0"}"]\n[Link "https://www.chess.com/game/live/{month_no}{day:02d}"]\n\n'
        + FULL.split("\n\n")[1] for day in range(count, 0, -1))


def run_import(monkeypatch, db, months):
    asked = []

    def answer(request):
        path = request.url.path
        asked.append(path)
        if path.endswith("/archives"):
            return httpx.Response(200, json={"archives": [
                f"https://api.chess.com/pub/player/me/games/2026/{m}" for m in months]})
        return httpx.Response(200, text=month(int(path.split("/")[-2]), months[int(path.split("/")[-2])]))

    real = httpx.AsyncClient
    monkeypatch.setattr(ra.httpx, "AsyncClient",
                        lambda **k: real(transport=httpx.MockTransport(answer)))
    monkeypatch.setattr(ra, "db", db)
    out = asyncio.run(ra.import_games(ra.ImportGamesRequest(platform="chess.com", username="me"), U()))
    return out, asked


def test_import_keeps_the_newest_games(monkeypatch):
    db = DB(users=[{"user_id": "u1"}])
    out, asked = run_import(monkeypatch, db, {10: 28, 11: 28, 12: 28})
    assert out["imported"] == 30
    days = [g["date_played"] for g in db.games.docs]
    assert sum(d.startswith("2026.12") for d in days) == 28
    assert not any(d.startswith("2026.10") for d in days)
    assert not any("2026/10" in path for path in asked), "a month nobody needs was fetched"


def test_import_queues_the_first_game_first(monkeypatch):
    db = DB(users=[{"user_id": "u1"}])
    run_import(monkeypatch, db, {12: 9})
    rows = db.analysis_queue.docs
    assert len(rows) == len({r["game_id"] for r in rows}) == 9
    assert [r["priority"] for r in rows] == [100] + [10] * 8
    lost = next(g for g in db.games.docs if g["result"] == "0-1")
    assert rows[0]["game_id"] == lost["game_id"]


def test_the_import_and_first_aha_choose_the_same_game(monkeypatch):
    db = DB(users=[{"user_id": "u1"}])
    run_import(monkeypatch, db, {12: 9})
    out, _, _ = first_aha(monkeypatch, db)
    assert out["game_id"] == db.analysis_queue.docs[0]["game_id"]
    assert len(db.analysis_queue.docs) == 9


def test_a_later_import_does_not_jump_the_queue(monkeypatch):
    db = DB(users=[{"user_id": "u1"}], games=[{"user_id": "u1", "game_id": "seen", "is_analyzed": True}])
    run_import(monkeypatch, db, {12: 4})
    assert {r["priority"] for r in db.analysis_queue.docs} == {10}


# ── the worker, and the rating on connect ───────────────────────────────

@pytest.mark.parametrize("floor, query", [(0, None), (100, {"$gte": 100})])
def test_a_reserved_worker_takes_only_urgent_games(monkeypatch, floor, query):
    seen = {}
    queue = type("Q", (), {"find_one_and_update": staticmethod(lambda q, *a, **k: seen.update(q))})
    monkeypatch.setattr(analysis_worker, "MIN_PRIORITY", floor)
    analysis_worker.claim_next_job(type("D", (), {"analysis_queue": queue}))
    assert seen["status"] == "pending" and seen.get("priority") == query


def _claim_query(monkeypatch, floor):
    seen = {}
    queue = type("Q", (), {"find_one_and_update": staticmethod(lambda q, *a, **k: seen.update(q))})
    monkeypatch.setattr(analysis_worker, "MIN_PRIORITY", floor)
    analysis_worker.claim_next_job(type("D", (), {"analysis_queue": queue}))
    return seen


def test_an_ordinary_worker_leaves_a_held_first_game_alone(monkeypatch):
    from datetime import datetime, timedelta, timezone
    before = datetime.now(timezone.utc)
    q = _claim_query(monkeypatch, 0)
    (held,) = q["$nor"]
    cut = held[fg.EXPRESS_HOLD_FIELD]["$gt"]
    assert before <= cut <= datetime.now(timezone.utc) + timedelta(seconds=1)


def test_the_express_worker_takes_a_held_first_game_at_once(monkeypatch):
    assert "$nor" not in _claim_query(monkeypatch, fg.FIRST_GAME_PRIORITY)


def test_a_first_game_row_is_held_for_the_express_worker():
    from datetime import datetime, timedelta, timezone
    row = fg.queue_row(game("a", "2026.12.09"), "u1", fg.FIRST_GAME_PRIORITY)
    left = row[fg.EXPRESS_HOLD_FIELD] - datetime.now(timezone.utc)
    assert timedelta(seconds=fg.EXPRESS_HOLD_SECONDS - 2) < left <= timedelta(seconds=fg.EXPRESS_HOLD_SECONDS)


def test_an_ordinary_row_is_not_held():
    assert fg.EXPRESS_HOLD_FIELD not in fg.queue_row(game("a", "2026.12.09"), "u1", 10)


def test_a_raised_row_is_held_too():
    db = DB(analysis_queue=[{"game_id": "a", "status": "pending", "priority": 10}])
    asyncio.run(fg.put_at_front(db, game("a", "2026.12.09"), "u1"))
    (row,) = db.analysis_queue.docs
    assert row["priority"] == 100 and fg.EXPRESS_HOLD_FIELD in row


def test_a_whole_new_first_game_row_is_held():
    db = DB()
    asyncio.run(fg.put_at_front(db, game("a", "2026.12.09"), "u1"))
    (row,) = db.analysis_queue.docs
    assert fg.EXPRESS_HOLD_FIELD in row


def test_the_import_holds_only_the_first_game(monkeypatch):
    db = DB(users=[{"user_id": "u1"}])
    run_import(monkeypatch, db, {12: 4})
    held = [r["priority"] for r in db.analysis_queue.docs if fg.EXPRESS_HOLD_FIELD in r]
    assert held == [fg.FIRST_GAME_PRIORITY]


def test_newest_games_stop_at_the_first_month_that_has_enough(monkeypatch):
    asked = []

    def answer(request):
        asked.append(request.url.path)
        return httpx.Response(200, json={"games": [{"end_time": n} for n in range(25)]})

    real = httpx.AsyncClient
    monkeypatch.setattr(js.httpx, "AsyncClient",
                        lambda **k: real(transport=httpx.MockTransport(answer)))
    games = asyncio.run(js.fetch_newest_games("me", "chess.com", 20))
    assert [g["end_time"] for g in games] == list(range(24, 4, -1))
    assert len(asked) == 1
