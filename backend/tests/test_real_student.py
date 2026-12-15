"""A test account's games never reach other students, and a real one's always do.

The pools here are the ones other students are served from:
`community_puzzles` and `community_training_positions`. Before
services/real_student.py nothing asked whose account a position came from, and
fifteen throwaway speed-test accounts put at least 501 positions into the
shared pool (measured on prod 2026-12-15).

The default matters as much as the gate: a missing document, a missing flag or
a database error must all leave a REAL student's puzzles alone, so each of
those is tested too.
"""
import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.real_student import (  # noqa: E402
    ACCOUNT_FLAG_FIELDS,
    account_is_not_a_real_student,
    dev_user_id,
    feeds_the_shared_pools,
)

REAL = "user_a_real_student"


class _Collection:
    """Records every read and refuses every write, loudly."""

    def __init__(self, doc=None, raises=False):
        self._doc, self._raises = doc, raises
        self.reads = 0
        self.writes = []

    async def find_one(self, *a, **k):
        self.reads += 1
        if self._raises:
            raise RuntimeError("mongo is not answering")
        return self._doc

    def find(self, *a, **k):
        self.reads += 1
        raise AssertionError("the gate should have returned before this")

    async def insert_one(self, doc):
        self.writes.append(doc)
        raise AssertionError("nothing may be written to a shared pool here")

    async def insert_many(self, docs):
        self.writes.extend(docs)
        raise AssertionError("nothing may be written to a shared pool here")


class _Db:
    def __init__(self, user_doc=None, raises=False):
        self.users = _Collection(user_doc, raises)
        self._others = {}

    def __getattr__(self, name):
        # Any other collection: reading it means the gate let the call through.
        others = self.__dict__.setdefault("_others", {})
        if name not in others:
            others[name] = _Collection(None)
        return others[name]

    def __getitem__(self, name):
        return getattr(self, name)


def _run(coro):
    return asyncio.get_event_loop_policy().new_event_loop().run_until_complete(coro)


# ---- the pure test ---------------------------------------------------------

class TestWhoIsNotARealStudent:
    def test_the_dev_user_is_not(self):
        assert account_is_not_a_real_student(None, dev_user_id()) is True

    def test_a_demo_account_is_not(self):
        assert account_is_not_a_real_student({"is_demo": True}, REAL) is True

    def test_an_account_we_marked_is_not(self):
        assert account_is_not_a_real_student({"analytics_excluded": True}, REAL) is True

    def test_an_ordinary_account_is(self):
        assert account_is_not_a_real_student({"is_demo": False}, REAL) is False

    def test_a_missing_flag_means_a_real_student(self):
        assert account_is_not_a_real_student({}, REAL) is False

    def test_a_missing_document_means_a_real_student(self):
        assert account_is_not_a_real_student(None, REAL) is False

    def test_the_projection_asks_for_both_flags(self):
        # A caller that reads its own document relies on these names.
        assert ACCOUNT_FLAG_FIELDS["is_demo"] == 1
        assert ACCOUNT_FLAG_FIELDS["analytics_excluded"] == 1


# ---- the asking version ----------------------------------------------------

class TestFeedsTheSharedPools:
    def test_a_marked_account_does_not(self):
        assert _run(feeds_the_shared_pools(_Db({"analytics_excluded": True}), REAL)) is False

    def test_a_demo_account_does_not(self):
        assert _run(feeds_the_shared_pools(_Db({"is_demo": True}), REAL)) is False

    def test_an_ordinary_account_does(self):
        assert _run(feeds_the_shared_pools(_Db({}), REAL)) is True

    def test_an_unknown_account_does(self):
        assert _run(feeds_the_shared_pools(_Db(None), REAL)) is True

    def test_a_database_error_leaves_a_real_student_alone(self):
        # Rule: a real student must never lose their puzzles to a failed lookup.
        assert _run(feeds_the_shared_pools(_Db(raises=True), REAL)) is True

    def test_the_dev_user_is_not_even_looked_up(self):
        db = _Db({})
        assert _run(feeds_the_shared_pools(db, dev_user_id())) is False
        assert db.users.reads == 0


# ---- the three ways a position reaches a pool ------------------------------

MARKED = {"analytics_excluded": True}


class TestNothingReachesAPoolFromAMarkedAccount:
    def test_community_puzzles_from_a_game(self):
        from services.puzzle_extraction_service import extract_puzzles_from_game
        db = _Db(MARKED)
        assert _run(extract_puzzles_from_game(db, "game_1", REAL)) == []
        assert db.community_puzzles.writes == []

    def test_training_positions_from_a_game(self):
        from services.community_training_service import extract_training_positions
        db = _Db(MARKED)
        assert _run(extract_training_positions(db, "game_1", REAL)) == []
        assert db.community_training_positions.writes == []

    def test_training_positions_from_a_coach_session(self):
        from services.coach_puzzle_extractor import extract_puzzles_from_coach_session
        db = _Db(MARKED)
        assert _run(extract_puzzles_from_coach_session(db, "session_1", REAL)) == []
        assert db.community_training_positions.writes == []


class TestARealStudentIsLetThrough:
    """The gate must not be a wall. Each extractor goes on to read the game."""

    def test_community_puzzles_from_a_game(self):
        from services.puzzle_extraction_service import extract_puzzles_from_game
        db = _Db({})
        _run(extract_puzzles_from_game(db, "game_1", REAL))
        assert db.game_analyses.reads == 1

    def test_training_positions_from_a_game(self):
        from services.community_training_service import extract_training_positions
        db = _Db({})
        _run(extract_training_positions(db, "game_1", REAL))
        assert db.game_analyses.reads >= 1

    def test_training_positions_from_a_coach_session(self):
        from services.coach_puzzle_extractor import extract_puzzles_from_coach_session
        db = _Db({})
        _run(extract_puzzles_from_coach_session(db, "session_1", REAL))
        assert db.coach_sessions.reads == 1

    def test_an_academy_child_is_still_kept_out(self):
        # The guard that was already there must survive this change.
        from services.puzzle_extraction_service import extract_puzzles_from_game
        db = _Db({"managed_by_academy": "academy_1"})
        assert _run(extract_puzzles_from_game(db, "game_1", REAL)) == []
        assert db.game_analyses.reads == 0


class TestTheMarkedAccountKeepsItsOwnWork:
    """Only the SHARED pools are skipped. Nothing of the student's own is
    touched: the gate reads the account and returns, and writes nothing."""

    def test_it_writes_nothing_at_all(self):
        from services.puzzle_extraction_service import extract_puzzles_from_game
        db = _Db(MARKED)
        _run(extract_puzzles_from_game(db, "game_1", REAL))
        for name, col in db.__dict__["_others"].items():
            assert col.writes == [], f"{name} was written to"

    def test_it_does_not_touch_the_game_or_its_analysis(self):
        from services.community_training_service import extract_training_positions
        db = _Db(MARKED)
        _run(extract_training_positions(db, "game_1", REAL))
        assert db.games.reads == 0
        assert db.game_analyses.reads == 0
