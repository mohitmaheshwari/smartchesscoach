"""Apply opens the new Play with Coach with today's lesson, and is ticked
when the game started from that row ends (HOME_AND_MY_COACH scope, piece 6)."""
import asyncio
import dataclasses
import io
import os
import sys
from datetime import datetime, timezone
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import daily_plan as dp  # noqa: E402
from services import home_three as h3  # noqa: E402

DAY = "2026-12-14"
COACH = {"id": "play:coach", "slot": "play", "kind": "play", "action": "open",
         "url": "/play-with-coach", "title": "Play a game against your coach."}
POSITION = {"id": "play:coach", "slot": "play", "action": "play_position",
            "position": {"fen": "8/8/8/8/8/8/8/K6k w - - 0 1", "user_color": "white"}}
TRAP = {"id": "play:trap:legal", "slot": "play", "action": "open", "url": "/play-with-coach?trap=legal"}


def _query(url):
    parsed = urlparse(url)
    return parsed.path, {k: v[0] for k, v in parse_qs(parsed.query).items()}


# ---------------------------------------------------------------- the row
def test_the_coach_game_opens_the_new_page_with_the_days_lesson_and_its_row():
    row = h3.apply_row(dict(COACH), DAY, "piece_safety", None)
    path, q = _query(row["url"])
    assert path == "/play-with-coach-2"
    assert q["apply"] == "play:coach" and q["day"] == DAY
    from services.home_two_student import lesson_for
    assert lesson_for(q["lesson"])                         # a key on Home 2's own list
    assert row["ticks"] == "game_end"


def test_no_lesson_known_still_opens_the_new_page():
    row = h3.apply_row(dict(COACH), DAY, None, {"plan": {"steps": []}})
    path, q = _query(row["url"])
    assert path == "/play-with-coach-2" and "lesson" not in q and q["apply"] == "play:coach"


def test_this_weeks_step_gives_the_lesson_when_there_is_no_talk():
    file = {"plan": {"steps": [{"this_week": True, "key": "habit:gap:piece_safety:x"}]}}
    assert h3.lesson_of_day(None, file) == h3.lesson_of_day("piece_safety", None) is not None


def test_a_position_from_his_games_plays_on_the_new_page():
    row = h3.apply_row(dict(POSITION), DAY, "piece_safety", None)
    path, q = _query(row["practice_url"])
    assert path == "/play-with-coach-2" and q == {"mode": "practice", "apply": "play:coach", "day": DAY}
    assert row["ticks"] == "game_end" and "url" not in row


def test_other_rows_are_left_as_they_are():
    assert h3.apply_row(dict(TRAP), DAY, None, None) == TRAP
    fix = {"id": "fix:find:g1:2", "slot": "fix", "action": "open", "url": "/game/g1"}
    assert h3.apply_row(dict(fix), DAY, None, None) == fix


# ------------------------------------------------------ the tick on game end
def test_an_ended_game_ticks_its_apply_row_and_nothing_else():
    now = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)
    tasks = [dict(COACH), {"id": "fix:x", "slot": "fix", "action": "open"}]
    assert dp.apply_proofs(tasks, {}, {}, {}, now, {}, {"play:coach", "fix:x"}) is True
    assert tasks[0]["done_at"] == now and "done_at" not in tasks[1]


def test_ticking_twice_does_nothing():
    first = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)
    tasks = [{**COACH, "done_at": first}]
    assert dp.apply_proofs(tasks, {}, {}, {}, datetime.now(timezone.utc), {}, {"play:coach"}) is False
    assert tasks[0]["done_at"] == first


def test_no_ended_game_no_tick():
    tasks = [dict(COACH)]
    assert dp.apply_proofs(tasks, {}, {}, {}, datetime.now(timezone.utc), {}, set()) is False


class _Cursor:
    def __init__(self, rows):
        self.rows = rows

    async def to_list(self, _n):
        return self.rows


class _Plans:
    def __init__(self, doc):
        self.doc = doc

    async def find_one(self, query, *_a, **_k):
        d = self.doc
        ok = d and d["user_id"] == query["user_id"] and d["day"] == query["day"] \
            and any(t.get("id") == query["tasks.id"] for t in d["tasks"])
        return d if ok else None


class _Sessions:
    def __init__(self, rows):
        self.rows, self.queries = rows, []

    def find(self, query, *_a, **_k):
        self.queries.append(query)
        out = [r for r in self.rows if r["user_id"] == query["user_id"]
               and r["day_task"]["day"] == query["day_task.day"]
               and r["day_task"]["id"] in query["day_task.id"]["$in"]
               and r["status"] in query["status"]["$in"]]
        return _Cursor(out)


class _Db(dict):
    def __getattr__(self, name):
        return self[name]


def _db(plan=None, sessions=()):
    return _Db({dp.COLLECTION: _Plans(plan), "coach_sessions": _Sessions(list(sessions))})


def test_the_row_a_game_names_must_be_his_own_apply_row():
    db = _db({"user_id": "u1", "day": DAY, "tasks": [dict(COACH), {"id": "new:x", "slot": "new", "action": "open"}]})
    run = asyncio.run
    assert run(dp.day_task_of(db, "u1", {"id": "play:coach", "day": DAY})) == {"id": "play:coach", "day": DAY}
    assert run(dp.day_task_of(db, "u2", {"id": "play:coach", "day": DAY})) is None      # someone else's
    assert run(dp.day_task_of(db, "u1", {"id": "new:x", "day": DAY})) is None           # not Apply
    assert run(dp.day_task_of(db, "u1", {"id": "play:coach", "day": "2026-12-13"})) is None
    for bad in (None, "play:coach", {"id": 3, "day": DAY}, {"id": "play:coach"}):
        assert run(dp.day_task_of(db, "u1", bad)) is None


def test_only_won_lost_drawn_or_resigned_games_count():
    rows = [{"user_id": "u1", "day_task": {"id": "play:coach", "day": DAY}, "status": s}
            for s in ("active", "abandoned")]
    db = _db(sessions=rows)
    assert asyncio.run(dp.applied_games_ended(db, "u1", DAY, [dict(COACH)])) == set()
    db = _db(sessions=rows + [{"user_id": "u1", "day_task": {"id": "play:coach", "day": DAY}, "status": "resigned"}])
    assert asyncio.run(dp.applied_games_ended(db, "u1", DAY, [dict(COACH)])) == {"play:coach"}
    assert set(dp.APPLY_ENDED) == {"completed", "resigned"}


def test_a_done_row_is_not_looked_up_again():
    db = _db(sessions=[])
    assert asyncio.run(dp.applied_games_ended(db, "u1", DAY, [{**COACH, "done_at": 1}])) == set()
    assert db.coach_sessions.queries == []


# ------------------------------------------- the mark survives the game
def test_the_session_keeps_its_row_through_a_full_save():
    from coach_play.coach_game_session import CoachGameSession

    assert "day_task" in {f.name for f in dataclasses.fields(CoachGameSession)}


def test_start_stores_the_checked_row_on_the_session():
    src = io.open(os.path.join(os.path.dirname(__file__), "..", "routes", "coach_play.py"), encoding="utf-8").read()
    start = src.index("async def start_play_with_coach(")
    body = src[start:src.index("\nasync def ", start + 10)]
    assert 'day_task_of(db, user.user_id, request.get("day_task"))' in body
    assert "session.day_task = day_task" in body
