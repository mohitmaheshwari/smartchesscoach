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


# ---- one read answers both questions ---------------------------------------

# (what to call, the collection it reads NEXT if the gate lets it through).
# Asserting that the next read never happens is the only assertion with power
# here: a stub whose session or analysis is empty returns [] anyway, so "it
# returned []" would pass with no gate at all. That mistake was made and caught
# while writing these -- removing the academy guard left all tests green.
EXTRACTORS = (
    ("puzzle_extraction_service.extract_puzzles_from_game", "game_analyses"),
    ("community_training_service.extract_training_positions", "game_analyses"),
    ("coach_puzzle_extractor.extract_puzzles_from_coach_session", "coach_sessions"),
)


def _call(dotted, db):
    import importlib
    module, func = dotted.split(".")
    return _run(getattr(importlib.import_module(f"services.{module}"), func)(db, "x", REAL))


class TestEachExtractorAsksOnce:
    """The account is read once, for the academy guard and the flags together."""

    @pytest.mark.parametrize("dotted,_next", EXTRACTORS)
    def test_one_round_trip(self, dotted, _next):
        db = _Db({"analytics_excluded": True})
        _call(dotted, db)
        assert db.users.reads == 1

    @pytest.mark.parametrize("dotted,_next", EXTRACTORS)
    def test_a_failed_read_publishes_nothing(self, dotted, _next):
        # Privacy wins over a puzzle here: publishing an academy child's
        # position because the database blinked breaks the consent page, and a
        # missed extraction can be run again (backfill_training.py).
        db = _Db(raises=True)
        with pytest.raises(RuntimeError):
            _call(dotted, db)
        assert db.community_puzzles.writes == []
        assert db.community_training_positions.writes == []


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

    @pytest.mark.parametrize("dotted,next_read", EXTRACTORS)
    def test_an_academy_child_is_kept_out_of_every_pool(self, dotted, next_read):
        # The coach-session extractor had no such guard until 2026-12-15, so a
        # child's session could reach a pool the consent page says it will not.
        db = _Db({"managed_by_academy": "academy_1"})
        assert _call(dotted, db) == []
        assert getattr(db, next_read).reads == 0, "the guard let the child through"

    @pytest.mark.parametrize("dotted,next_read", EXTRACTORS)
    def test_a_marked_account_never_gets_past_the_gate(self, dotted, next_read):
        db = _Db({"analytics_excluded": True})
        assert _call(dotted, db) == []
        assert getattr(db, next_read).reads == 0, "the gate let a test account through"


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
