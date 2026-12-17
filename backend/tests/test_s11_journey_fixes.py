"""Three bugs from the finished S11 journey (FOUNDATION/m9/9G_journey.md,
"Not working yet"), 17 Dec.

  item 2   a FIX answer counted only if Home was opened again that day;
           the answer now closes its row (daily_plan.close_fix_row).
  item 7   Home 1's "Did it hold?" was mounted only in the conversation
           branch, which coach-pages players never take (HomePageNew.jsx).
  item 10  the Home 2 day talk said "look back at Look back: fork., ...".
"""
import copy
import inspect
from datetime import datetime, timezone
from pathlib import Path

import pytest

from services import daily_plan as dp
from services import home_two_student as h2

UID = "u-journey"


class _Rows:
    def __init__(self, rows):
        self.rows = rows

    def sort(self, key, direction):
        self.rows.sort(key=lambda d: d.get(key) or "", reverse=direction < 0)
        return self

    def limit(self, n):
        self.rows = self.rows[:n]
        return self

    async def to_list(self, _n):
        return self.rows


def _open(doc, match):
    """The {"id": x, "done_at": None} $elemMatch, as Mongo reads it:
    done_at missing or null."""
    want = match["$elemMatch"]["id"]
    return next((t for t in doc.get("tasks") or [] if t.get("id") == want and t.get("done_at") is None), None)


class _Plans:
    def __init__(self, docs):
        self.docs = docs

    def find(self, flt, _proj=None):
        return _Rows([copy.deepcopy(d) for d in self.docs
                      if d["user_id"] == flt["user_id"] and _open(d, flt["tasks"])])

    async def update_one(self, flt, upd):
        for d in self.docs:
            if d["user_id"] == flt["user_id"] and d["day"] == flt["day"]:
                row = _open(d, flt["tasks"])
                if row is not None:
                    row["done_at"] = upd["$set"]["tasks.$.done_at"]
                    return type("R", (), {"modified_count": 1})()
        return type("R", (), {"modified_count": 0})()


class _DB(dict):
    def __getitem__(self, name):
        return dict.__getitem__(self, name)


def _row(ref="g1:20", done_at=None):
    return {"id": f"fix:find:{ref}", "slot": "fix", "kind": "fix", "plan_action": "find", "ref": ref,
            "url": f"/game/{ref.split(':')[0]}?move={ref.split(':')[1]}", "step_key": "habit:gap:x:y",
            "done_at": done_at}


def _db(*docs):
    return _DB({dp.COLLECTION: _Plans(list(docs))})


@pytest.fixture
def activity(monkeypatch):
    from services import player_coach_file as pcf
    calls = []

    async def record(db, user_id, step_key, action, ref, now=None):
        calls.append((step_key, action, ref))
        return True
    monkeypatch.setattr(pcf, "record_activity", record)
    return calls


# ---- item 2 -------------------------------------------------------------

@pytest.mark.asyncio
async def test_the_answer_closes_its_fix_row_with_no_home_open(activity):
    day = {"user_id": UID, "day": "2026-12-16", "tz": "Asia/Kolkata", "tasks": [_row()]}
    db = _db(day)
    at = datetime(2026, 12, 16, 17, 0, tzinfo=timezone.utc)          # 22:30 in Kolkata, same day
    assert await dp.close_fix_row(db, UID, "g1_m20", at) is True
    assert day["tasks"][0]["done_at"] == at
    assert activity == [("habit:gap:x:y", "find", "g1:20")]           # the plan's work moves on
    # The next day reads it: the last FIX answer is this one.
    assert dp.last_fix_answer([{**day, "tasks": [{**day["tasks"][0], "answer": "wrong"}]}])["ref"] == "g1:20"
    # A second answer closes nothing more and records nothing more.
    assert await dp.close_fix_row(db, UID, "g1_m20", at) is False
    assert len(activity) == 1


@pytest.mark.asyncio
async def test_the_day_is_the_students_own_day(activity):
    day = {"user_id": UID, "day": "2026-12-17", "tz": "Asia/Kolkata", "tasks": [_row()]}
    db = _db(day)
    # 18:00 UTC on the 16th is 23:30 in Kolkata on the 16th: before that row's day.
    assert await dp.close_fix_row(db, UID, "g1_m20", datetime(2026, 12, 16, 18, 0, tzinfo=timezone.utc)) is False
    # 19:00 UTC is 00:30 on the 17th there: the row's own day.
    assert await dp.close_fix_row(db, UID, "g1_m20", datetime(2026, 12, 16, 19, 0, tzinfo=timezone.utc)) is True


@pytest.mark.asyncio
async def test_a_row_from_an_earlier_day_answered_today_is_closed(activity):
    older = {"user_id": UID, "day": "2026-12-15", "tz": "UTC", "tasks": [_row()]}
    db = _db(older)
    assert await dp.close_fix_row(db, UID, "g1_m20", datetime(2026, 12, 16, 9, tzinfo=timezone.utc)) is True


@pytest.mark.asyncio
async def test_not_a_fix_puzzle_or_no_row_closes_nothing(activity):
    db = _db({"user_id": UID, "day": "2026-12-16", "tz": "UTC", "tasks": [_row(done_at=datetime(2026, 12, 16, tzinfo=timezone.utc))]})
    assert await dp.close_fix_row(db, UID, "lichess_abc", None) is False
    assert await dp.close_fix_row(db, UID, "g1_m20", None) is False      # already done
    assert await dp.close_fix_row(None, UID, "g1_m20", None) is False    # never raises
    assert activity == []


def test_the_answer_write_calls_it():
    from services import verified_puzzle_attempt_service as v
    src = inspect.getsource(v)
    at = src.index("await find_answered(")
    assert "close_fix_row(" in src[at:at + 600]


# ---- item 10 ------------------------------------------------------------

def test_the_day_talk_names_the_look_back_once():
    for title, name in (("Look back: fork.", "fork"), ("Look back: the Petroff trap.", "the Petroff trap"),
                        ("Pins", "Pins")):
        assert h2.look_back_name(title) == name
    talk = h2._day_line({"evidence": {}}, "look_back",
                        [{"slot": "look_back", "title": "Look back: fork.", "url": "/x"}], True)
    assert talk["turns"][0]["lines"] == ["Today, let us look back at fork, to check it has stuck."]


# ---- item 7 -------------------------------------------------------------

def test_home_mounts_did_it_hold_in_the_coach_pages_branch():
    src = (Path(__file__).resolve().parents[2] / "frontend/src/pages/HomePageNew.jsx").read_text(encoding="utf-8")
    branch = src[src.index("{user?.coach_pages ? ("):]
    branch = branch[:branch.index(") : (")]
    assert "<FollowUpLine />" in branch and branch.index("<FollowUpLine />") < branch.index("<DayCard flush />")
