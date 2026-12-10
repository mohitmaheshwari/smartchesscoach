"""Was there help on screen? Only the server's own records may answer.

services/practice_assistance.py. Progress tells a student what he has done
with help and what he has done on his own; those are different kinds of
evidence, and before this module nothing could tell them apart (every
`puzzle_attempts` row said `assistance: "not_measured"`).

So the thing to guard is the direction of the mistake: a wrong "on your own"
tells a student he can do something he cannot. A read that fails, a store that
is missing, an unreadable timestamp -- all of them must land on "not known",
never on "unaided".
"""
import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import practice_assistance as pa  # noqa: E402

NOW = datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)


def ago(minutes):
    return NOW - timedelta(minutes=minutes)


class Coll:
    def __init__(self, rows=()):
        self.rows = [dict(r) for r in rows]

    def _match(self, query):
        out = []
        for row in self.rows:
            ok = True
            for key, expected in (query or {}).items():
                if key == "$or":
                    ok = any(all(row.get(k) == v for k, v in c.items()) for c in expected)
                elif isinstance(expected, dict):
                    got = row.get(key)
                    for op, bound in expected.items():
                        if op == "$lt" and not (got is not None and got < bound):
                            ok = False
                elif row.get(key) != expected:
                    ok = False
                if not ok:
                    break
            if ok:
                out.append(row)
        return out

    async def count_documents(self, query, limit=0):
        found = len(self._match(query))
        return min(found, limit) if limit else found

    def find(self, query=None, _projection=None):
        rows = self._match(query)

        class _Cursor:
            async def to_list(self, _n=None):
                return rows

        return _Cursor()


class Broken(Coll):
    async def count_documents(self, *_a, **_k):
        raise RuntimeError("store down")

    def find(self, *_a, **_k):
        raise RuntimeError("store down")


class DB:
    def __init__(self, attempts=(), reveals=(), checks=()):
        self.puzzle_attempts = Coll(attempts)
        self.puzzle_reveals = Coll(reveals)
        self.landing_checks = Coll(checks)


def ask(db, **kw):
    return asyncio.run(pa.help_before_attempt(db, "u", "p1", now=NOW, **kw))


MINE = {"user_id": "u", "puzzle_id": "p1"}


# -- nothing on screen ------------------------------------------------------
def test_a_first_answer_with_nothing_shown_is_unaided():
    out = ask(DB())
    assert out["assistance"] == pa.NONE
    assert out["first_answer"] is True and out["retry_index"] == 0
    assert out["measured"] is True and out["limitation"] is None


def test_another_student_s_reveal_is_not_his():
    out = ask(DB(reveals=[{"user_id": "other", "puzzle_id": "p1", "created_at": ago(5)}]))
    assert out["assistance"] == pa.NONE


def test_a_reveal_of_another_position_is_not_this_one():
    out = ask(DB(reveals=[{**MINE, "puzzle_id": "p2", "created_at": ago(5)}]))
    assert out["assistance"] == pa.NONE


# -- help on screen ---------------------------------------------------------
def test_the_answer_shown_first_is_help():
    out = ask(DB(reveals=[{**MINE, "created_at": ago(5)}]))
    assert out["assistance"] == pa.ANSWER
    assert out["answer_revealed_before_attempt"] == "yes"


def test_the_reveal_endpoint_s_iso_string_is_understood():
    """`routes/training.py` writes `created_at` as an ISO string, not a date."""
    out = ask(DB(reveals=[{**MINE, "created_at": ago(5).isoformat()}]))
    assert out["assistance"] == pa.ANSWER


def test_a_reveal_whose_time_cannot_be_read_still_counts_as_shown():
    out = ask(DB(reveals=[{**MINE, "created_at": "whenever"}]))
    assert out["assistance"] == pa.ANSWER


def test_a_hint_the_server_handed_over_is_help():
    out = ask(DB(checks=[{**MINE, "hint_shown": True, "created_at": ago(2)}]))
    assert out["assistance"] == pa.HINT
    assert out["hint_shown_before_attempt"] == "yes"


def test_the_page_s_own_claim_can_only_take_independence_away():
    out = ask(DB(checks=[{**MINE, "used_hint": True, "created_at": ago(2)}]))
    assert out["assistance"] == pa.HINT


def test_a_hint_after_the_answer_was_given_is_not_help_for_it():
    out = ask(DB(checks=[{**MINE, "hint_shown": True, "created_at": NOW + timedelta(minutes=1)}]))
    assert out["assistance"] == pa.NONE


def test_the_answer_beats_the_hint_when_both_were_on_screen():
    out = ask(DB(reveals=[{**MINE, "created_at": ago(9)}],
                 checks=[{**MINE, "hint_shown": True, "created_at": ago(4)}]))
    assert out["assistance"] == pa.ANSWER


# -- a second try -----------------------------------------------------------
def test_a_second_try_is_counted_as_a_second_try():
    out = ask(DB(attempts=[{**MINE, "at": ago(3)}]))
    assert out["first_answer"] is False and out["retry_index"] == 1


def test_a_later_attempt_is_not_counted_against_this_one():
    out = ask(DB(attempts=[{**MINE, "at": NOW + timedelta(minutes=5)}]))
    assert out["first_answer"] is True


def test_a_drill_that_shows_the_answer_every_time_makes_a_retry_assisted():
    """`motif_drill_service` hands back `answer_san` with every answer."""
    out = ask(DB(attempts=[{**MINE, "at": ago(3)}]), answer_shown_each_try=True)
    assert out["assistance"] == pa.ANSWER

    first = ask(DB(), answer_shown_each_try=True)
    assert first["assistance"] == pa.NONE


def test_a_retry_elsewhere_is_unaided_until_something_was_shown():
    out = ask(DB(attempts=[{**MINE, "at": ago(3)}]))
    assert out["assistance"] == pa.NONE      # the verified path shows nothing on a wrong answer


# -- the direction of every failure ----------------------------------------
@pytest.mark.parametrize("broken", ["puzzle_attempts", "puzzle_reveals", "landing_checks"])
def test_a_store_that_cannot_be_read_is_never_read_as_unaided(broken):
    db = DB()
    setattr(db, broken, Broken())
    out = ask(db)
    assert out["assistance"] == pa.UNKNOWN
    assert out["measured"] is False and out["limitation"]
    assert out["first_answer"] is None and out["retry_index"] is None


def test_a_missing_identity_is_not_measured():
    assert asyncio.run(pa.help_before_attempt(DB(), "", "p1", now=NOW))["measured"] is False
    assert asyncio.run(pa.help_before_attempt(DB(), "u", "", now=NOW))["measured"] is False


# -- the one reader every surface should use --------------------------------
@pytest.mark.parametrize("attempt,expected", [
    (None, None),
    ({"correct": False, "measurement": {"assistance": "none", "first_answer": True}}, False),
    ({"correct": True, "measurement": {"assistance": "none", "first_answer": True}}, True),
    ({"correct": True, "measurement": {"assistance": "none", "first_answer": False}}, False),
    ({"correct": True, "measurement": {"assistance": "hint_shown"}}, False),
    ({"correct": True, "measurement": {"assistance": "answer_shown"}}, False),
    # Every row written before this was measured, and they stay unknown.
    ({"correct": True, "measurement": {"assistance": "not_measured"}}, None),
    ({"correct": True}, None),
])
def test_solved_alone_says_not_known_rather_than_guessing(attempt, expected):
    assert pa.solved_alone(attempt) is expected


# -- the writers put it in the record ---------------------------------------
START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


class WriteDB(DB):
    """The reads `grade_themed` makes, plus a puzzle_attempts that keeps rows."""

    def __init__(self, attempts=()):
        super().__init__(attempts=attempts)
        self.inserted = []
        parent = self

        class Attempts(Coll):
            async def insert_one(self, doc):
                parent.inserted.append(doc)
                self.rows.append(dict(doc))

        self.puzzle_attempts = Attempts(attempts)

        class Puzzles:
            async def find_one(self, _query, _projection=None):
                return {"fen": START, "moves": "e2e4 e7e5"}

        self.lichess_puzzles = Puzzles()


def test_a_theme_answer_records_what_was_on_screen():
    from services import motif_drill_service as drills

    db = WriteDB()
    out = asyncio.run(drills.grade_themed(db, "u", "lichess_puzzles:p9", "e7e5", topic="pin"))
    assert out["ok"] and out["correct"]
    measurement = db.inserted[0]["measurement"]
    assert measurement["assistance"] == pa.NONE
    assert measurement["first_answer"] is True and measurement["retry_index"] == 0
    assert measurement["measurement_status"] == "measured"


def test_a_second_theme_answer_is_recorded_as_after_the_answer():
    """This drill hands `answer_san` back on every try, so the second try at
    the same position follows having been shown it."""
    from services import motif_drill_service as drills

    db = WriteDB(attempts=[{"user_id": "u", "puzzle_id": "lichess_puzzles:p9",
                            "at": datetime.now(timezone.utc) - timedelta(minutes=1)}])
    asyncio.run(drills.grade_themed(db, "u", "lichess_puzzles:p9", "e7e5", topic="pin"))
    measurement = db.inserted[0]["measurement"]
    assert measurement["assistance"] == pa.ANSWER
    assert measurement["first_answer"] is False and measurement["retry_index"] == 1
    assert pa.solved_alone(db.inserted[0]) is False
