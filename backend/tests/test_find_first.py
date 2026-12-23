""""Find the better move in one of your games" is done by a guess, never by
opening the game (USER_TEST/report_2026-12-14.md, retest at release 119,
item 1; option A, decided by the coordinator 14 Dec).

My Coach showed "Done today" on this step with no answer given: the row was
ticked when the review opened. Now the row opens the review with `find=1`
(the page asks for the move before showing it) and only a puzzle_attempts row
today for "<game>_m<move>" ticks it, right or wrong. A plain /game/<id> link
is not changed.
"""
import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import daily_plan as dp  # noqa: E402
from services import home_three as h3  # noqa: E402

NOW = datetime(2026, 12, 14, 9, 0, tzinfo=timezone.utc)
FIND = {"id": "fix:find:g1:12", "slot": "fix", "kind": "fix", "action": "open",
        "title": "Find the better move in one of your games.", "url": "/game/g1?move=12",
        "step_key": "habit:piece_safety:x", "plan_action": "find", "ref": "g1:12"}
LAST = {"id": "fix:last:g9", "slot": "fix", "kind": "fix", "action": "open", "url": "/game/g9?move=30"}


class _Rows:
    def __init__(self, rows):
        self.rows = rows

    async def to_list(self, _n):
        return self.rows


class _Coll:
    def __init__(self, rows=(), doc=None):
        self.rows, self.doc, self.queries, self.sets = list(rows), doc, [], []

    def find(self, query, _proj=None):
        self.queries.append(query)
        want = set(query.get("puzzle_id", {}).get("$in", []))
        lo, hi = query["at"]["$gte"], query["at"]["$lt"]
        return _Rows([r for r in self.rows if r["user_id"] == query["user_id"]
                      and r["puzzle_id"] in want and lo <= r["at"] < hi])

    async def find_one(self, *_a, **_k):
        return self.doc

    async def update_one(self, *a, **_k):
        self.sets.append(a)


class _Db:
    def __init__(self, attempts=(), plan=None):
        self.puzzle_attempts = _Coll(attempts)
        self.daily_plans = _Coll(doc=plan)

    def __getitem__(self, name):
        return getattr(self, name)


def test_the_row_opens_the_review_find_first_and_says_it_ticks_from_the_guess():
    got = dp.served(FIND)
    assert got["url"] == "/game/g1?move=12&find=1" and got["ticks"] == dp.FIND_FIRST
    assert dp.served(got)["url"] == "/game/g1?move=12&find=1"        # never twice
    assert FIND["url"] == "/game/g1?move=12"                          # the stored row is untouched


def test_other_rows_and_a_find_without_a_move_are_left_as_they_were():
    assert dp.served(LAST) is LAST
    no_move = {**FIND, "url": "/game/g1"}
    assert dp.served(no_move) is no_move and dp.find_puzzle_id(no_move) is None


def test_the_page_payload_carries_the_find_first_link():
    out = dp.payload({"day": "2026-12-14", "size": "short", "tasks": [dict(FIND), dict(LAST)]}, [], NOW.date())
    assert out["tasks"][0]["url"].endswith("&find=1") and out["tasks"][0]["ticks"] == "attempt"
    assert "ticks" not in out["tasks"][1]


def test_opening_is_not_proof_and_a_guess_today_is():
    week = {"done": {"habit:piece_safety:x": {"find": ["g1:12"]}}}   # opened, or the plan card clicked
    tasks = [dict(FIND)]
    assert dp.apply_proofs(tasks, {}, {}, week, NOW) is False and not tasks[0].get("done_at")
    assert dp.apply_proofs(tasks, {}, {}, {}, NOW, found_today={"g2_m12"}) is False
    assert dp.apply_proofs(tasks, {}, {}, {}, NOW, found_today={"g1_m12"}) is True
    assert tasks[0]["done_at"] == NOW


def test_the_last_game_row_is_not_ticked_by_an_empty_guess_list():
    tasks = [dict(LAST)]
    assert dp.apply_proofs(tasks, {}, {}, {}, NOW, found_today=set()) is False


def test_only_todays_guess_on_this_move_counts():
    attempts = [
        {"user_id": "u1", "puzzle_id": "g1_m12", "at": NOW - timedelta(days=1)},   # yesterday
        {"user_id": "u2", "puzzle_id": "g1_m12", "at": NOW},                       # someone else
        {"user_id": "u1", "puzzle_id": "g1_m13", "at": NOW},                       # another move
    ]
    db = _Db(attempts)
    tz = dp.zone("UTC")
    assert asyncio.run(dp.find_attempts(db, "u1", [dict(FIND)], NOW.date(), tz)) == set()
    db = _Db(attempts + [{"user_id": "u1", "puzzle_id": "g1_m12", "at": NOW}])
    assert asyncio.run(dp.find_attempts(db, "u1", [dict(FIND)], NOW.date(), tz)) == {"g1_m12"}
    # No read at all when no find row waits.
    db = _Db(attempts)
    assert asyncio.run(dp.find_attempts(db, "u1", [dict(LAST), {**FIND, "done_at": NOW}], NOW.date(), tz)) == set()
    assert db.puzzle_attempts.queries == []


def test_tick_refuses_the_find_row():
    db = _Db(plan={"tasks": [dict(FIND)]})
    assert asyncio.run(dp.tick(db, "u1", FIND["id"], "UTC", now=NOW)) is False
    assert db.daily_plans.sets == []


def test_my_coach_and_home_three_get_the_find_first_row():
    from unittest import mock

    async def today(*_a, **_k):
        # home_three.day takes the day's rows from today(rows=True).
        return {"state": "ready", "day": "2026-12-14", "size": "short", "rows": [dict(FIND)]}

    plan = {"tasks": [dict(FIND)], "size": "short"}

    class _Hist:
        def sort(self, *_a):
            return self

        def limit(self, *_a):
            return self

        async def to_list(self, _n):
            return []

    class _Plans:
        async def find_one(self, *_a, **_k):
            return plan

        def find(self, *_a, **_k):
            return _Hist()

    class _D:
        def __getitem__(self, _name):
            return _Plans()

    with mock.patch.object(dp, "today", today):
        out = asyncio.run(h3.day(_D(), "u1", "UTC", {}, has_talk=False))
    row = out["activities"][0]
    assert row["url"] == "/game/g1?move=12&find=1" and row["ticks"] == "attempt"
