"""The day card shows the rows today() re-picked, not the stored row read again.

R173 live check (coordinator, 23 Dec): today's row was stored before the
focus-title fix, with the lead's step in its old cut words. daily_plan.today
re-picked that step with the new words, but home_three.day then read the
stored row again, so a view-as (store=False, nothing written) showed the old
words. These run the real today() and _repicked; only the store and the
pickers are faked.
"""
import asyncio
import copy
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import daily_plan as dp  # noqa: E402
from services import home_three as h3  # noqa: E402

NOW = datetime(2026, 12, 23, 9, 0, tzinfo=timezone.utc)
DAY = "2026-12-23"
OLD = ("Before launching an attack, look for the opponent\u2019s forcing checks and captures. "
       "In this position, the king is vulnerable and a clear defensive move is\u2026")
NEW = "Before launching an attack, look for the opponent\u2019s forcing checks and captures"
STEP_ID = "objective:need:before_launching_an_attack:g8:m22w"


def step(title):
    return {"id": STEP_ID, "slot": "fix", "kind": "check", "action": "open", "reason_code": "objective",
            "title": title, "text": "Position 1 of 1. This is part of what we are working on: "
                                    + title[0].lower() + title[1:] + ".",
            "url": "/home-dashboard?reading=1", "lead": True}


class Plans:
    """daily_plans with one stored day; counts writes."""

    def __init__(self, doc):
        self.doc = doc
        self.writes = []

    async def find_one(self, query, projection=None):
        return copy.deepcopy(self.doc) if query.get("day", DAY) == DAY else None

    def find(self, *_a, **_k):
        return Cursor([])

    async def update_one(self, query, update, upsert=False):
        self.writes.append(update)
        for key, value in (update.get("$set") or {}).items():
            self.doc[key] = copy.deepcopy(value)

        class R:
            matched_count = 1
        return R()


class Cursor:
    def __init__(self, rows):
        self.rows = rows

    def sort(self, *_a):
        return self

    def limit(self, *_a):
        return self

    async def to_list(self, _n=None):
        return list(self.rows)


class DB:
    def __init__(self, plans):
        self.plans = plans

    def __getitem__(self, name):
        assert name == dp.COLLECTION, name
        return self.plans


def wire(monkeypatch, fresh_title):
    async def coach_file_for(_uid):
        return {"state": "ready"}

    async def week_activity(*_a, **_k):
        return {}

    async def picks(db, user_id, file, week_done, day, now, game=dp._USE_PREP, write=False, shown=()):
        return [], None, {"look_backs_due": []}, [step(fresh_title)]

    async def nothing(*_a, **_k):
        return set()

    async def proofs(*_a, **_k):
        return {}, {}

    async def same_doc(db, user_id, doc, *_a, **_k):
        return doc

    import routes.home as home_route
    from services import player_coach_file as pcf
    monkeypatch.setattr(home_route, "coach_file_for", coach_file_for)
    monkeypatch.setattr(pcf, "week_activity", week_activity)
    monkeypatch.setattr(dp, "_picks", picks)
    monkeypatch.setattr(dp, "_started_apply", nothing)
    monkeypatch.setattr(dp, "_without_variant_tasks", same_doc)
    monkeypatch.setattr(dp, "_proofs", proofs)
    for name in ("_class_proofs", "applied_games_ended", "find_attempts", "develop_answers",
                 "lessons_finished"):
        monkeypatch.setattr(dp, name, nothing)
    monkeypatch.setattr(dp, "local_day", lambda *_a, **_k: datetime(2026, 12, 23).date())


def stored_day():
    return {"user_id": "u", "day": DAY, "size": "long", "tasks": [step(OLD)],
            "created_at": NOW, "plan_game": None, "look_backs_due": []}


def fix_row(out):
    return next(a for a in out["activities"] if a.get("slot") == "fix")


def test_a_view_as_shows_the_re_picked_words_and_writes_nothing(monkeypatch):
    plans = Plans(stored_day())
    wire(monkeypatch, NEW)
    out = asyncio.run(h3.day(DB(plans), "u", "Asia/Kolkata", {}, has_talk=False, store=False))
    row = fix_row(out)
    assert row["title"] == NEW and "\u2026" not in row["text"] and "In this position" not in row["text"]
    assert plans.writes == [] and plans.doc["tasks"][0]["title"] == OLD


def test_his_own_open_shows_and_saves_the_re_picked_words(monkeypatch):
    plans = Plans(stored_day())
    wire(monkeypatch, NEW)
    out = asyncio.run(h3.day(DB(plans), "u", "Asia/Kolkata", {}, has_talk=False, store=True))
    assert fix_row(out)["title"] == NEW
    assert plans.doc["tasks"][0]["title"] == NEW


def test_today_adds_rows_only_when_asked(monkeypatch):
    wire(monkeypatch, NEW)
    plain = asyncio.run(dp.today(DB(Plans(stored_day())), "u", "Asia/Kolkata", now=NOW, store=False))
    asked = asyncio.run(dp.today(DB(Plans(stored_day())), "u", "Asia/Kolkata", now=NOW, store=False,
                                 rows=True))
    assert "rows" not in plain                     # the /api/today answer is unchanged
    assert [t["title"] for t in asked["rows"]] == [NEW]
    assert asked["rows"][0]["reason_code"] == "objective"   # whole rows, not payload's cut
