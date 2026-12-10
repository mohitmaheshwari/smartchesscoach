"""A finished coach game: kept by the website, gone through by a worker."""

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

import config
from routes import coach_play
from services import analysis_completion_evidence, coach_game_queue as queue
from tests.test_pwc_analysis_completion import _Db, _evaluations, _session


class _Notes:
    """Just enough of one collection to claim from."""

    def __init__(self, *rows):
        self.rows = {row["_id"]: row for row in rows}

    async def update_one(self, query, update, upsert=False):
        self.rows.setdefault(query["_id"], {"_id": query["_id"]}).update(update["$set"])

    def find_one_and_update(self, query, update, **_kwargs):
        for row in self.rows.values():
            if (row["ready_at"] <= query["ready_at"]["$lte"]
                    and row["tries"] < query["tries"]["$lt"]):
                row.update(update["$set"])
                row["tries"] += 1
                return dict(row)
        return None

    def delete_one(self, query):
        row = self.rows.get(query["_id"])
        if row and row["ready_at"] == query["ready_at"]:
            del self.rows[query["_id"]]


class _NotesDb:
    def __init__(self, *rows):
        self.coach_game_queue = _Notes(*rows)


def test_the_website_keeps_the_game_and_leaves_the_reading(monkeypatch):
    monkeypatch.setattr(config, "PWC_GAP_ENRICHMENT", True)
    monkeypatch.setattr(coach_play, "_build_enriched_coach_move_evaluations", _evaluations)

    async def never(*_args, **_kwargs):
        raise AssertionError("the website went through the whole game itself")
    monkeypatch.setattr(analysis_completion_evidence, "complete_analyzed_game_evidence", never)
    db = _Db(_session())
    asyncio.run(coach_play._promote_session_to_game(db, "session-1234567890", "user-1"))
    assert len(db.games.rows) == len(db.game_analyses.rows) == 1
    assert [row["_id"] for row in db.coach_game_queue.rows] == ["session-1234567890"]


def _left(db, **kwargs):
    asyncio.run(queue.leave_for_worker(db, "s1", "u1", **kwargs))


@pytest.fixture
def work(monkeypatch):
    done = []

    async def go(session_id, user_id):
        done.append((session_id, user_id))
    monkeypatch.setattr(queue, "_go_through", go)
    return done


def test_a_worker_takes_it_once(work):
    db = _NotesDb()
    _left(db)
    assert queue.go_through_one(db) is True and work == [("s1", "u1")]
    assert queue.go_through_one(db) is False and not db.coach_game_queue.rows


def test_the_net_waits_for_the_website_to_finish(work):
    db = _NotesDb()
    _left(db, in_seconds=60)
    assert queue.go_through_one(db) is False
    _left(db)
    assert queue.go_through_one(db) is True


def test_a_worker_that_dies_leaves_it_for_another(work):
    db = _NotesDb()
    _left(db)
    assert queue._claim(db)["tries"] == 1        # and the worker is gone
    assert queue.go_through_one(db) is False     # still its own
    db.coach_game_queue.rows["s1"]["ready_at"] = datetime.now(timezone.utc) - timedelta(seconds=1)
    assert queue.go_through_one(db) is True and not db.coach_game_queue.rows


def test_a_game_that_cannot_be_read_stops_being_tried(monkeypatch):
    async def broken(*_args):
        raise RuntimeError("no")
    monkeypatch.setattr(queue, "_go_through", broken)
    db = _NotesDb()
    _left(db)
    tries = 0
    while queue.go_through_one(db):
        tries += 1
        db.coach_game_queue.rows["s1"]["ready_at"] = datetime.now(timezone.utc)
    assert tries == queue.MAX_TRIES and "s1" in db.coach_game_queue.rows


def test_asking_again_while_it_is_being_read_is_not_lost(monkeypatch):
    db = _NotesDb()
    _left(db)

    async def again(session_id, user_id):
        await queue.leave_for_worker(db, session_id, user_id)
    monkeypatch.setattr(queue, "_go_through", again)
    queue.go_through_one(db)
    assert "s1" in db.coach_game_queue.rows
