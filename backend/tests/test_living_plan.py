"""The living plan: steps not yet started are picked again on every open
(coordinator, 15 Dec). What the student touched never moves, two opens with
nothing in between give the same rows, a row that is gone answers cleanly,
and a tick from another tab is never lost.

The store is faked here, but its update applies the same guard Mongo does
(the whole stored `tasks` array and `session` must still match); the proof
script runs the same calls against a real mongod.
"""
import asyncio
import copy
import os
import sys
import types
from datetime import datetime, timezone

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from fastapi import HTTPException

from services import daily_plan as dp

BUILT = datetime(2026, 12, 15, 4, 0, tzinfo=timezone.utc)
NOW = datetime(2026, 12, 15, 9, 0, tzinfo=timezone.utc)
DAY = "2026-12-15"

FIX_DONE = {"id": "fix:find:g1:7", "slot": "fix", "kind": "fix", "action": "open", "plan_action": "find",
            "ref": "g1:7", "url": "/game/g1?move=7", "done_at": BUILT}
CAPTURES = {"id": "steps:captures", "slot": "new", "kind": "steps", "action": "class", "class_id": "captures",
            "title": "Captures", "url": "/learn-the-moves?class=captures"}
LOOK = {"id": "look:theme:fork:2026-12-15", "slot": "look_back", "kind": "theme", "action": "puzzles",
        "of": "theme:fork", "topic": "theme-fork", "count": 1}
PLAY = {"id": "play:coach", "slot": "play", "kind": "play", "action": "open", "url": "/play-with-coach"}
PIN = {"id": "theme:pin", "slot": "new", "kind": "theme", "action": "puzzles", "topic": "theme-pin", "count": 6}


def stored_day(tasks, **extra):
    return {"user_id": "u", "day": DAY, "size": "long", "tasks": copy.deepcopy(tasks),
            "created_at": BUILT, "plan_game": None, "look_backs_due": [], **extra}


class Coll:
    """One day document. update_one matches like Mongo: every key of the
    filter, with `tasks` and `session` compared whole."""

    def __init__(self, doc):
        self.doc = doc
        self.writes = []

    async def find_one(self, query, projection=None):
        return copy.deepcopy(self.doc)

    def _matches(self, query):
        for key, want in query.items():
            if key == "tasks" and isinstance(want, dict):        # tick's $elemMatch
                spec = want["$elemMatch"]
                if not any(t.get("id") == spec["id"] and t.get("done_at") is None for t in self.doc["tasks"]):
                    return False
            elif isinstance(want, dict) and "$exists" in want:
                if (key in self.doc) != want["$exists"]:
                    return False
            elif self.doc.get(key) != want:
                return False
        return True

    async def update_one(self, query, update, upsert=False):
        if not self._matches(query):
            return types.SimpleNamespace(matched_count=0)
        self.writes.append(update)
        for key, value in (update.get("$set") or {}).items():
            if key == "tasks.$.done_at":
                spec = query["tasks"]["$elemMatch"]
                row = next(t for t in self.doc["tasks"] if t["id"] == spec["id"] and t.get("done_at") is None)
                row["done_at"] = value
            elif key.startswith("session."):
                self.doc.setdefault("session", {})[key.split(".", 1)[1]] = value
            else:
                self.doc[key] = copy.deepcopy(value)
        for key, value in (update.get("$addToSet") or {}).items():
            bucket = self.doc.setdefault("session", {}).setdefault(key.split(".", 1)[1], [])
            if value not in bucket:
                bucket.append(value)
        return types.SimpleNamespace(matched_count=1)


def fake(monkeypatch, coll, fresh, plan=None, started=(), during=None):
    """_picks returns `fresh`; `during` runs inside it, between the read and the write."""
    seen = {}

    async def picks(db, user_id, file, week_done, day, now, game=dp._USE_PREP, write=False, shown=()):
        # `write`: the student's own visit may record a change of lead (9C phase 2).
        seen["write"] = write
        seen.setdefault("clocks", []).append(now)
        seen["game"] = game
        seen["shown"] = [t["id"] for t in shown]
        if during:
            await during()
        return [], None, ({"look_backs_due": []} if plan is None else plan), copy.deepcopy(fresh)

    async def started_apply(db, user_id, day, tasks):
        return set(started)

    monkeypatch.setattr(dp, "_picks", picks)
    monkeypatch.setattr(dp, "_started_apply", started_apply)
    return {dp.COLLECTION: coll}, seen


def repick(db, doc, store=True):
    return asyncio.run(dp._repicked(db, "u", doc, {}, {}, None, NOW, store))


# ---------------------------------------------------------------------------
# The proof case: a day built under the old rule (R133)
# ---------------------------------------------------------------------------
def test_a_captures_class_built_before_r133_goes_and_the_done_rows_stay(monkeypatch):
    coll = Coll(stored_day([FIX_DONE, CAPTURES, LOOK, PLAY]))
    db, _ = fake(monkeypatch, coll, [FIX_DONE, PIN, LOOK, PLAY])
    out = repick(db, copy.deepcopy(coll.doc))
    ids = [t["id"] for t in out["tasks"]]
    assert "steps:captures" not in ids
    assert ids == ["fix:find:g1:7", "theme:pin", LOOK["id"], "play:coach"]
    assert coll.doc["tasks"][0] == FIX_DONE                       # untouched, done_at the same
    assert [t["id"] for t in coll.doc["tasks"]] == ids             # and stored


def test_the_step_he_is_in_stays_even_when_the_pickers_change_their_mind(monkeypatch):
    doc = stored_day([FIX_DONE, CAPTURES, LOOK, PLAY], session={"activity": "steps:captures", "done": []})
    db, _ = fake(monkeypatch, Coll(doc), [FIX_DONE, PIN, LOOK, PLAY])
    assert [t["id"] for t in repick(db, copy.deepcopy(doc))["tasks"]][1] == "steps:captures"


def test_a_step_the_session_finished_stays(monkeypatch):
    doc = stored_day([FIX_DONE, CAPTURES, LOOK, PLAY], session={"activity": "talk", "done": ["steps:captures"]})
    db, _ = fake(monkeypatch, Coll(doc), [FIX_DONE, PIN, LOOK, PLAY])
    assert "steps:captures" in [t["id"] for t in repick(db, copy.deepcopy(doc))["tasks"]]


def test_an_apply_row_a_coach_game_was_started_from_stays(monkeypatch):
    clock = {"id": "play:clock:10+0", "slot": "play", "kind": "clock", "action": "games"}
    doc = stored_day([FIX_DONE, CAPTURES, PLAY])
    db, _ = fake(monkeypatch, Coll(doc), [FIX_DONE, CAPTURES, clock], started={"play:coach"})
    assert [t["id"] for t in repick(db, copy.deepcopy(doc))["tasks"]][-1] == "play:coach"


# ---------------------------------------------------------------------------
# No flicker
# ---------------------------------------------------------------------------
def test_two_opens_with_nothing_in_between_give_the_same_rows_and_write_nothing(monkeypatch):
    coll = Coll(stored_day([FIX_DONE, CAPTURES, LOOK, PLAY]))
    db, _ = fake(monkeypatch, coll, [FIX_DONE, PIN, LOOK, PLAY])
    first = repick(db, copy.deepcopy(coll.doc))
    writes = len(coll.writes)
    second = repick(db, copy.deepcopy(coll.doc))
    assert second["tasks"] == first["tasks"]
    assert [t["id"] for t in second["tasks"]] == [t["id"] for t in first["tasks"]]
    assert len(coll.writes) == writes                             # the second open wrote nothing


def test_a_step_picked_again_with_its_own_id_keeps_its_stored_copy(monkeypatch):
    # Same id, other words (a practice's positions after one was seen): the
    # stored row stays, so the link he may be in the middle of never moves.
    practice = {"id": "practice:steps:check", "slot": "new", "url": "/learn-the-moves?class=check&items=a,b,c"}
    coll = Coll(stored_day([FIX_DONE, practice, PLAY]))
    db, _ = fake(monkeypatch, coll, [FIX_DONE, {**practice, "url": "/learn-the-moves?class=check&items=d,e,f"}, PLAY])
    out = repick(db, copy.deepcopy(coll.doc))
    assert out["tasks"][1]["url"].endswith("items=a,b,c")
    assert coll.writes == []


def test_the_pickers_see_the_clock_of_the_build_not_the_time_of_the_open(monkeypatch):
    coll = Coll(stored_day([FIX_DONE, CAPTURES, PLAY], plan_game={"puzzle_id": "p1"}))
    db, seen = fake(monkeypatch, coll, [FIX_DONE, CAPTURES, PLAY])
    repick(db, copy.deepcopy(coll.doc))
    assert seen["clocks"] == [BUILT]
    assert seen["game"] == {"puzzle_id": "p1"}                     # the day's own game, not a newer prep


def test_a_day_stored_before_this_change_keeps_the_game_it_now_reads(monkeypatch):
    doc = stored_day([FIX_DONE, CAPTURES, PLAY])
    del doc["plan_game"]
    coll = Coll(doc)
    db, seen = fake(monkeypatch, coll, [FIX_DONE, CAPTURES, PLAY])
    repick(db, copy.deepcopy(coll.doc))
    assert seen["game"] is dp._USE_PREP
    assert "plan_game" in coll.doc                                 # stored once, so later opens agree


def test_when_the_curriculum_cannot_be_read_the_day_is_kept(monkeypatch):
    coll = Coll(stored_day([FIX_DONE, CAPTURES, PLAY]))

    async def picks(*a, **k):
        return [], None, None, [PIN]

    async def started_apply(*a):
        return set()

    monkeypatch.setattr(dp, "_picks", picks)
    monkeypatch.setattr(dp, "_started_apply", started_apply)
    out = repick({dp.COLLECTION: coll}, copy.deepcopy(coll.doc))
    assert [t["id"] for t in out["tasks"]] == ["fix:find:g1:7", "steps:captures", "play:coach"]
    assert coll.writes == []


def test_view_as_shows_the_new_picks_but_writes_nothing(monkeypatch):
    coll = Coll(stored_day([FIX_DONE, CAPTURES, PLAY]))
    db, seen = fake(monkeypatch, coll, [FIX_DONE, PIN, PLAY])
    out = repick(db, copy.deepcopy(coll.doc), store=False)
    assert out["tasks"][1]["id"] == "theme:pin"
    assert coll.writes == [] and coll.doc["tasks"][1]["id"] == "steps:captures"
    assert seen["write"] is False                    # view-as never records a change of lead


# ---------------------------------------------------------------------------
# Two tabs
# ---------------------------------------------------------------------------
def test_a_tick_from_another_tab_between_the_read_and_the_write_is_not_lost(monkeypatch):
    open_row = {"id": "fix:last:g9", "slot": "fix", "kind": "fix", "action": "open", "url": "/game/g9"}
    coll = Coll(stored_day([open_row, CAPTURES, PLAY]))

    async def other_tab():
        assert await dp.tick({dp.COLLECTION: coll}, "u", "fix:last:g9", "UTC", now=NOW) is True

    db, _ = fake(monkeypatch, coll, [{**open_row, "id": "fix:last:g10"}, PIN, PLAY], during=other_tab)
    out = repick(db, copy.deepcopy(coll.doc))
    assert coll.doc["tasks"][0]["id"] == "fix:last:g9"
    assert coll.doc["tasks"][0]["done_at"] == NOW                 # the tick survived
    assert out["tasks"][0]["done_at"] == NOW                      # and this open shows it


def test_a_session_call_between_the_read_and_the_write_is_not_lost(monkeypatch):
    coll = Coll(stored_day([FIX_DONE, CAPTURES, PLAY], session={"activity": "talk", "done": []}))

    async def other_tab():
        await dp.set_session({dp.COLLECTION: coll}, "u", "steps:captures", "UTC", now=NOW)

    db, _ = fake(monkeypatch, coll, [FIX_DONE, PIN, PLAY], during=other_tab)
    repick(db, copy.deepcopy(coll.doc))
    assert coll.doc["session"]["activity"] == "steps:captures"
    assert coll.doc["tasks"][1]["id"] == "steps:captures"         # the row he moved to is still there


# ---------------------------------------------------------------------------
# A row that is gone
# ---------------------------------------------------------------------------
def test_a_tick_on_a_row_that_is_gone_is_a_clean_no():
    coll = Coll(stored_day([FIX_DONE, PIN, PLAY]))
    assert asyncio.run(dp.tick({dp.COLLECTION: coll}, "u", "steps:captures", "UTC", now=NOW)) is False
    assert coll.writes == []


def test_a_session_call_on_a_row_that_is_gone_is_a_clean_no():
    coll = Coll(stored_day([FIX_DONE, PIN, PLAY]))
    db = {dp.COLLECTION: coll}
    assert asyncio.run(dp.set_session(db, "u", "steps:captures", "UTC", now=NOW)) is None
    assert asyncio.run(dp.set_session(db, "u", "talk", "UTC", done="steps:captures", now=NOW)) is None
    assert coll.writes == []


def test_the_routes_answer_a_gone_row_with_400_not_500(monkeypatch):
    from routes import home_three, my_coach

    coll = Coll(stored_day([FIX_DONE, PIN, PLAY]))
    monkeypatch.setattr(home_three, "db", {dp.COLLECTION: coll})
    monkeypatch.setattr(my_coach, "db", {dp.COLLECTION: coll})
    request = types.SimpleNamespace(state=types.SimpleNamespace(view_as=None))
    user = types.SimpleNamespace(user_id="u")
    with pytest.raises(HTTPException) as err:
        asyncio.run(home_three.post_tick(request, {"task_id": "steps:captures", "tz": "UTC"}, user=user))
    assert err.value.status_code == 400
    with pytest.raises(HTTPException) as err:
        asyncio.run(my_coach.post_session(request, {"activity": "steps:captures", "tz": "UTC"}, user=user))
    assert err.value.status_code == 400


# ---------------------------------------------------------------------------
# merge_tasks
# ---------------------------------------------------------------------------
def test_a_slot_the_pickers_leave_empty_now_is_dropped_when_untouched():
    out = dp.merge_tasks([FIX_DONE, CAPTURES, PLAY], [FIX_DONE, PLAY], {FIX_DONE["id"]}, "long")
    assert [t["id"] for t in out] == [FIX_DONE["id"], "play:coach"]


def test_a_look_back_that_comes_today_is_added_in_its_place():
    out = dp.merge_tasks([FIX_DONE, PIN, PLAY], [FIX_DONE, PIN, LOOK, PLAY], {FIX_DONE["id"]}, "long")
    assert [t["slot"] for t in out] == ["fix", "new", "look_back", "play"]


def test_an_added_row_never_pushes_a_touched_row_off_the_card():
    done_play = {**PLAY, "done_at": BUILT}
    keep = {FIX_DONE["id"], "play:coach"}
    out = dp.merge_tasks([FIX_DONE, PIN, done_play], [FIX_DONE, PIN, LOOK, PLAY], keep, "normal")
    assert [t["id"] for t in out] == [FIX_DONE["id"], "theme:pin", "play:coach"]
    # With room on the card, it is added.
    out = dp.merge_tasks([FIX_DONE, PIN, done_play], [FIX_DONE, PIN, LOOK, PLAY], keep, "long")
    assert [t["slot"] for t in out] == ["fix", "new", "look_back", "play"]


def test_touched_ids_are_done_rows_the_session_and_started_games():
    doc = {"tasks": [FIX_DONE, CAPTURES], "session": {"activity": "talk", "done": ["x"]}}
    assert dp.touched_ids(doc, {"play:coach"}) == {FIX_DONE["id"], "talk", "x", "play:coach"}


def test_the_pickers_are_told_which_rows_are_already_on_the_card(monkeypatch):
    """develop_closed needs them: a Develop row he is in the middle of stays."""
    row = {"id": "develop:probe:2026-12-14", "slot": "develop", "kind": "develop", "develop": "probe"}
    db, seen = fake(monkeypatch, Coll(stored_day([FIX_DONE, row])), [row])
    out = repick(db, stored_day([FIX_DONE, row]))
    assert seen["shown"] == [FIX_DONE["id"], row["id"]]
    assert row["id"] in [t["id"] for t in out["tasks"]]
