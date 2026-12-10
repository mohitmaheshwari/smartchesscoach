"""What the student did at a Watch stop. services/watch_answers.py.

Watch has recorded nothing since it shipped: every `watch_sessions` document
in production is `status: "ready"`, and the stop judge handed its answer back
without saving it. These tests lock the three things that made that worth
fixing carefully rather than quickly:

* the record cannot live in the session document, because
  `scripts/watch_session_worker.py:193` replaces that whole document when a
  lesson is rebuilt;
* the FIRST answer is the one kept, so trying again until the engine approves
  is not stored as having found it;
* a session belongs to a game, not to a student, so an answer is always
  written under the student who gave it.
"""
import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import watch_answers as wa  # noqa: E402

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


class Coll:
    def __init__(self):
        self.rows = {}

    async def update_one(self, key, update, upsert=False):
        mark = tuple(sorted(key.items()))
        row = self.rows.get(mark)
        if row is None:
            row = dict(update.get("$setOnInsert") or {})
            self.rows[mark] = row
        for field, by in (update.get("$inc") or {}).items():
            row[field] = (row.get(field) or 0) + by
        return None

    def find(self, query, _projection=None):
        rows = [r for r in self.rows.values()
                if all(r.get(k) == v for k, v in query.items())]

        class _Cursor:
            def sort(self, field, direction=1):
                rows.sort(key=lambda r: r.get(field) or NOW, reverse=direction < 0)
                return self

            async def to_list(self, _n=None):
                return rows

        return _Cursor()


class Broken(Coll):
    async def update_one(self, *_a, **_k):
        raise RuntimeError("store down")


class DB:
    def __init__(self, collection=None):
        self._c = collection or Coll()

    def __getitem__(self, _name):
        return self._c


def record(db, **kw):
    args = {"user_id": "u", "game_id": "g1", "ply": 30, "san": "Ng6",
            "tier": "best", "now": NOW}
    args.update(kw)
    return asyncio.run(wa.record_try(db, args.pop("user_id"), args.pop("game_id"),
                                     args.pop("ply"), args.pop("san"), args.pop("tier"),
                                     now=args.pop("now")))


def test_an_answer_is_recorded_under_the_student_who_gave_it():
    db = DB()
    assert record(db) is True
    row = next(iter(db._c.rows.values()))
    assert row["user_id"] == "u" and row["game_id"] == "g1" and row["ply"] == 30
    assert row["tier"] == "best" and row["tries"] == 1


def test_trying_again_until_it_is_approved_keeps_the_first_answer():
    db = DB()
    record(db, tier="mistake", san="Rf2")
    record(db, tier="best", san="Ng6")
    record(db, tier="best", san="Ng6")
    row = next(iter(db._c.rows.values()))
    assert row["tier"] == "mistake" and row["san"] == "Rf2"
    assert row["tries"] == 3
    assert wa.found_count([row]) == 0


def test_two_students_at_the_same_stop_are_two_records():
    db = DB()
    record(db)
    record(db, user_id="other", tier="mistake")
    assert len(db._c.rows) == 2


@pytest.mark.parametrize("bad", [{"ply": None}, {"ply": "later"}, {"user_id": ""},
                                 {"game_id": ""}])
def test_an_answer_with_no_place_to_put_it_is_refused(bad):
    db = DB()
    assert record(db, **bad) is False
    assert db._c.rows == {}


def test_a_store_that_is_down_never_breaks_the_move_the_student_just_made():
    assert record(DB(Broken())) is False


def test_reading_back_groups_by_game_and_counts_what_he_found():
    db = DB()
    record(db, ply=30, tier="best")
    record(db, ply=44, tier="mistake")
    record(db, game_id="g2", ply=12, tier="good")
    rows = asyncio.run(wa.answers_for(db, "u"))
    games = wa.by_game(rows)
    assert len(games["g1"]) == 2 and len(games["g2"]) == 1
    assert wa.found_count(games["g1"]) == 1
    assert wa.found_count(rows) == 2


def test_going_through_a_game_means_every_stop_answered():
    stops = [{"ply": 30}, {"ply": 44}]
    one = [{"ply": 30}]
    both = [{"ply": 30}, {"ply": 44}]
    assert wa.went_through(stops, both) is True
    assert wa.went_through(stops, one) is False
    # A game with no stops was never a lesson, so it cannot have been finished.
    assert wa.went_through([], both) is False
    assert wa.went_through(None, both) is False


def test_answering_a_stop_that_is_no_longer_in_the_lesson_is_not_finishing_it():
    """The worker rebuilds a session and its stops can move."""
    assert wa.went_through([{"ply": 30}, {"ply": 52}], [{"ply": 30}, {"ply": 44}]) is False
