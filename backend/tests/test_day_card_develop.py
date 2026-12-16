"""The Develop row (Milestone 1, Step 3, part D): once a week, a line worked
out without moving the pieces (/calculation-test) or the opponent's next move
(/probe). Done by his answers on the page, never by opening it."""
import asyncio
import copy
import os
import sys
from datetime import date, datetime, timezone

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import daily_plan as dp
from services import home_three
from tests.test_living_plan import NOW, Coll, stored_day

WED = date(2026, 12, 16)            # a Wednesday; its week starts Monday 14 Dec


def done(day, kind):
    return {"day": day, "tasks": [{"id": f"develop:{kind}:x", "slot": "develop", "develop": kind,
                                   "done_at": NOW}]}


def test_a_student_with_no_develop_this_week_gets_the_row():
    row = dp.pick_develop([], WED, 1300)
    assert row["develop"] == "calculation" and row["url"] == "/calculation-test"
    assert row["id"] == "develop:calculation:2026-12-14"          # the same id all week
    assert row["ticks"] == dp.DEVELOP_TICKS and row["count"] == 3


def test_below_1000_the_first_week_looks_one_move_ahead_first():
    row = dp.pick_develop([], WED, 640)
    assert row["develop"] == "probe" and row["url"] == "/probe"


def test_one_done_this_week_means_no_row_until_next_monday():
    assert dp.pick_develop([done("2026-12-14", "calculation")], WED, 1300) is None
    nxt = dp.pick_develop([done("2026-12-14", "calculation")], date(2026, 12, 21), 1300)
    assert nxt["develop"] == "probe"                               # the two take turns


def test_a_row_shown_but_not_done_last_week_does_not_count():
    shown = {"day": "2026-12-09", "tasks": [{"id": "develop:probe:2026-12-07", "slot": "develop",
                                             "develop": "probe"}]}
    assert dp.pick_develop([shown], WED, 640)["develop"] == "probe"


def test_a_student_still_learning_the_rules_gets_no_develop():
    assert dp.pick_develop([], WED, 400, stage="rules") is None
    assert dp.pick_develop([], WED, 400, stage="first_game") is None


def test_the_row_sits_after_the_look_back_and_before_play():
    file = {"rating": 1300}
    tasks = dp.build_tasks(file, {}, [], WED, plan={"level": 1300, "stage": None}, due={})
    slots = [t["slot"] for t in tasks]
    assert "develop" in slots and slots.index("develop") == slots.index("play") - 1
    assert list(dp.SLOT_ORDER) == ["fix", "new", "look_back", "develop", "play"]


def test_it_is_done_by_answers_never_by_opening():
    row = {**dp.pick_develop([], WED, 1300), "slot": "develop"}
    tasks = [copy.deepcopy(row)]
    assert dp.apply_proofs(tasks, {}, {}, {}, NOW, develop_today={"calculation": 2}) is False
    assert dp.apply_proofs(tasks, {}, {}, {}, NOW, develop_today={"calculation": 3}) is True
    assert tasks[0]["done_at"] == NOW
    # The probe's answers do not tick the calculation row.
    other = [copy.deepcopy(row)]
    assert dp.apply_proofs(other, {}, {}, {}, NOW, develop_today={"probe": 9}) is False
    # Opening the page is not doing it.
    coll = Coll(stored_day([copy.deepcopy(row)]))
    assert asyncio.run(dp.tick({dp.COLLECTION: coll}, "u", row["id"], "UTC", now=NOW)) is False
    assert coll.writes == []


class _Count:
    def __init__(self, rows):
        self.rows = rows
        self.queries = []

    async def count_documents(self, query):
        self.queries.append(query)
        lo, hi = query["created_at"]["$gte"], query["created_at"]["$lt"]
        return sum(1 for r in self.rows if r["user_id"] == query["user_id"] and lo <= r["created_at"] < hi
                   and not (query.get("skipped") and r.get("skipped")))


class _DB(dict):
    def __getattr__(self, name):
        return self[name]


def test_answers_are_counted_for_his_own_day_in_each_page_s_own_time_form():
    day = date(2026, 12, 15)
    calc = _Count([{"user_id": "u", "created_at": datetime(2026, 12, 15, 10, tzinfo=timezone.utc)},
                   {"user_id": "u", "created_at": datetime(2026, 12, 14, 10, tzinfo=timezone.utc)},
                   {"user_id": "v", "created_at": datetime(2026, 12, 15, 10, tzinfo=timezone.utc)}])
    probe = _Count([{"user_id": "u", "created_at": datetime(2026, 12, 15, 11, tzinfo=timezone.utc).isoformat()},
                    {"user_id": "u", "skipped": True,
                     "created_at": datetime(2026, 12, 15, 12, tzinfo=timezone.utc).isoformat()}])
    db = _DB(calculation_test_attempts=calc, diagnostic_probe_attempts=probe)
    tasks = [{"slot": "develop", "develop": "calculation"}, {"slot": "develop", "develop": "probe"}]
    out = asyncio.run(dp.develop_answers(db, "u", tasks, day, dp.zone("UTC")))
    assert out == {"calculation": 1, "probe": 1}                  # a skipped probe is not an answer
    # Nothing to read when the row is done or absent.
    assert asyncio.run(dp.develop_answers(db, "u", [{"slot": "develop", "develop": "probe", "done_at": NOW}],
                                          day, dp.zone("UTC"))) == {}


def test_my_coach_shows_develop_on_normal_when_no_look_back_is_due():
    new = {"id": "theme:pin", "slot": "new"}
    develop = {"id": "develop:probe:2026-12-14", "slot": "develop"}
    play = {"id": "play:coach", "slot": "play"}
    look = {"id": "look:theme:fork:2026-12-16", "slot": "look_back"}
    out = home_three.activities([new, develop, play], "normal", [], has_talk=False)
    assert [a["id"] for a in out] == ["theme:pin", "develop:probe:2026-12-14"]
    assert out[1]["label"] == "Develop"
    # A look back due today goes first: it loses value if it waits.
    out = home_three.activities([new, look, develop, play], "normal", [], has_talk=False)
    assert [a["id"] for a in out] == ["theme:pin", look["id"]]
    # Long shows them all.
    out = home_three.activities([new, look, develop, play], "long", [], has_talk=False)
    assert [a["id"] for a in out] == ["theme:pin", look["id"], develop["id"], "play:coach"]
