"""My Coach piece 4: resume, and nothing counted twice.

The store does the de-duplication ($addToSet, a filter that matches only a
task not yet done), so these tests check the exact queries sent; the proof
script runs the same calls against a real mongod.
"""
import asyncio
import os
import sys
import types
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import daily_plan as dp
from services import player_coach_file as pcf

NOW = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)
DAY = "2026-12-14"


class Coll:
    def __init__(self, doc=None, rows=()):
        self.doc = doc
        self.rows = list(rows)
        self.updates = []

    async def find_one(self, query, projection=None):
        return self.doc

    async def update_one(self, query, update, upsert=False):
        self.updates.append((query, update))
        return types.SimpleNamespace(matched_count=1)

    def find(self, query, projection=None):
        rows = self.rows

        class Cursor:
            def __aiter__(self):
                self._it = iter(rows)
                return self

            async def __anext__(self):
                try:
                    return next(self._it)
                except StopIteration:
                    raise StopAsyncIteration

        return Cursor()


class Db(dict):
    def __getitem__(self, name):
        return dict.__getitem__(self, name)


def run(coro):
    return asyncio.run(coro)


def plan(tasks, session=None):
    doc = {"user_id": "u", "day": DAY, "tasks": tasks}
    if session is not None:
        doc["session"] = session
    return doc


def test_a_task_already_done_is_not_written_again():
    coll = Coll(plan([{"id": "n1", "action": "open", "done_at": NOW}]))
    assert run(dp.tick(Db({dp.COLLECTION: coll}), "u", "n1", "UTC", now=NOW)) is True
    assert coll.updates == []


def test_the_first_tick_only_matches_a_task_not_yet_done():
    coll = Coll(plan([{"id": "n1", "action": "open"}]))
    assert run(dp.tick(Db({dp.COLLECTION: coll}), "u", "n1", "UTC", now=NOW)) is True
    query, update = coll.updates[0]
    assert query["tasks"] == {"$elemMatch": {"id": "n1", "done_at": None}}
    assert update == {"$set": {"tasks.$.done_at": NOW}}


def test_the_session_keeps_done_as_a_set():
    coll = Coll(plan([{"id": "n1", "action": "open"}, {"id": "p1"}], {"activity": "p1", "done": ["talk", "n1"]}))
    out = run(dp.set_session(Db({dp.COLLECTION: coll}), "u", "p1", "UTC", done="n1", now=NOW))
    query, update = coll.updates[0]
    assert query == {"user_id": "u", "day": DAY}
    assert update["$addToSet"] == {"session.done": "n1"}
    assert update["$set"] == {"session.activity": "p1", "session.at": NOW}
    assert out == {"activity": "p1", "step": None, "done": ["talk", "n1"]}


def test_the_talk_is_a_step_and_its_turn_is_kept():
    coll = Coll(plan([{"id": "n1"}]))
    run(dp.set_session(Db({dp.COLLECTION: coll}), "u", "talk", "UTC", step="s1q2", now=NOW))
    assert coll.updates[0][1]["$set"]["session.step"] == "s1q2"


def test_an_id_not_in_today_is_refused():
    coll = Coll(plan([{"id": "n1"}]))
    db = Db({dp.COLLECTION: coll})
    assert run(dp.set_session(db, "u", "someone-else", "UTC", now=NOW)) is None
    assert run(dp.set_session(db, "u", "n1", "UTC", done="nope", now=NOW)) is None
    assert coll.updates == []


def test_apply_is_not_done_by_saying_so():
    tasks = [{"id": "play:coach", "slot": "play", "action": "open"},
             {"id": "pp", "slot": "play", "action": "play_position", "position": {"fen": "x"}},
             {"id": "trap", "slot": "play", "action": "open"}]
    coll = Coll(plan(tasks))
    db = Db({dp.COLLECTION: coll})
    assert run(dp.set_session(db, "u", "play:coach", "UTC", done="play:coach", now=NOW)) is None
    assert run(dp.set_session(db, "u", "pp", "UTC", done="pp", now=NOW)) is None
    assert coll.updates == []
    # Being on it is fine, and a row that ticks on opening still can be done.
    assert run(dp.set_session(db, "u", "play:coach", "UTC", now=NOW)) is not None
    assert run(dp.set_session(db, "u", "trap", "UTC", done="trap", now=NOW)) is not None


def test_a_class_is_not_done_by_opening_it():
    coll = Coll(plan([{"id": "steps:captures", "slot": "new", "action": "class"},
                      {"id": "pz", "slot": "fix", "action": "puzzles"}]))
    db = Db({dp.COLLECTION: coll})
    assert run(dp.set_session(db, "u", "steps:captures", "UTC", done="steps:captures", now=NOW)) is None
    assert run(dp.set_session(db, "u", "pz", "UTC", done="pz", now=NOW)) is None
    assert run(dp.set_session(db, "u", "steps:captures", "UTC", now=NOW)) is not None


def test_find_the_better_move_is_done_by_the_guess_not_by_saying_so():
    find = {"id": "fix:find:g1:12", "slot": "fix", "action": "open", "plan_action": "find",
            "ref": "g1:12", "url": "/game/g1?move=12"}
    coll = Coll(plan([find]))
    db = Db({dp.COLLECTION: coll})
    assert dp.find_puzzle_id(find)
    assert run(dp.set_session(db, "u", find["id"], "UTC", done=find["id"], now=NOW)) is None
    assert run(dp.set_session(db, "u", find["id"], "UTC", now=NOW)) is not None


def test_no_plan_today_means_no_session():
    assert run(dp.set_session(Db({dp.COLLECTION: Coll(None)}), "u", "talk", "UTC", now=NOW)) is None


def test_two_rows_for_one_position_count_once():
    rows = [{"step_key": "k", "action": "find", "ref": "g1:7"},
            {"step_key": "k", "action": "find", "ref": "g1:7"},
            {"step_key": "k", "action": "play", "ref": "p1"},
            {"step_key": "k", "action": "learn", "ref": ""}]
    out = run(pcf.week_activity(Db({pcf.ACTIVITY: Coll(rows=rows)}), "u", now=NOW))
    assert out["done"]["k"] == {"learn": True, "find": ["g1:7"], "play": ["p1"]}


def test_the_route_saves_and_reads_the_session(monkeypatch):
    from routes import my_coach

    calls = {}

    async def set_session(db, uid, activity, tz, step=None, done=None):
        calls.update(uid=uid, activity=activity, step=step, done=done)
        return {"activity": activity, "step": step, "done": [done]}

    async def page(db, user, tz, store=True, surface="home_3"):
        return {"today": {"day": DAY, "activities": []}}

    async def session_of(db, uid, day):
        return {"activity": "n1", "step": None, "done": [], "day": day}

    monkeypatch.setattr(dp, "set_session", set_session)
    monkeypatch.setattr(dp, "session_of", session_of)
    monkeypatch.setattr(my_coach.home_three, "page", page)
    req = types.SimpleNamespace(state=types.SimpleNamespace(view_as=None))
    user = types.SimpleNamespace(user_id="u1")
    out = run(my_coach.post_session(req, {"activity": "n1", "done": "talk", "tz": "UTC"}, user=user))
    assert calls == {"uid": "u1", "activity": "n1", "step": None, "done": "talk"}
    assert out["session"]["done"] == ["talk"]
    got = run(my_coach.get_page(req, tz="UTC", user=user))
    assert got["session"]["activity"] == "n1" and got["session"]["day"] == DAY


def test_view_as_cannot_move_the_session():
    import pytest
    from fastapi import HTTPException
    from routes import my_coach

    req = types.SimpleNamespace(state=types.SimpleNamespace(view_as="u2"))
    with pytest.raises(HTTPException) as err:
        run(my_coach.post_session(req, {"activity": "n1"}, user=types.SimpleNamespace(user_id="u1")))
    assert err.value.status_code == 403


def test_a_plan_made_before_sessions_reads_as_an_empty_session():
    # Every plan stored before piece 4 has no `session` field.
    old = Coll(plan([{"id": "n1"}]))
    assert "session" not in old.doc
    out = run(dp.session_of(Db({dp.COLLECTION: old}), "u", DAY))
    assert out == {"activity": None, "step": None, "done": []}
