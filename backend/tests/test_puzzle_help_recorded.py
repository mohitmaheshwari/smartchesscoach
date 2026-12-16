"""Regression: a puzzle answer records whether the idea was named and whether a hint was shown.

Milestone 1, 1D defect 8 (16 Dec). Before this, `motif_drill_service.grade_themed`
stored no help state at all, so a right answer on the theme drill -- whose page
names the idea in its title and question (MotifFindDrill.jsx) -- could not be told
apart from spotting the idea alone, and a study-game answer given under a
"Hint:" line (StudyGame.jsx) looked the same as one with nothing on screen.

Self-contained on purpose: it needs nothing but `grade_themed`, so on the
baseline (56d40873f) it fails on the missing record, not on an import.
"""
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import motif_drill_service as drills  # noqa: E402

START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


class _Rows:
    def __init__(self):
        self.rows = []

    async def count_documents(self, query, limit=0):
        return 0

    def find(self, query=None, _projection=None):
        class _Cursor:
            async def to_list(self, _n=None):
                return []
        return _Cursor()

    async def insert_one(self, doc):
        self.rows.append(dict(doc))


class _Puzzles:
    async def find_one(self, _query, _projection=None):
        return {"fen": START, "moves": "e2e4 e7e5"}


class _DB:
    def __init__(self):
        self.puzzle_attempts = _Rows()
        self.puzzle_reveals = _Rows()
        self.landing_checks = _Rows()
        self.lichess_puzzles = _Puzzles()


def _answer(topic):
    db = _DB()
    out = asyncio.run(drills.grade_themed(db, "u", "lichess_puzzles:p9", "e7e5", topic=topic))
    assert out["ok"] and out["correct"]
    return db.puzzle_attempts.rows[0].get("measurement") or {}


def test_a_theme_drill_answer_records_that_the_idea_was_named():
    m = _answer("king_safety")
    assert m.get("idea_named_before_attempt") == "yes"
    # Naming the idea is not a hint: nothing else was on screen.
    assert m.get("hint_shown_before_attempt") == "no"
    assert m.get("assistance") == "none"


def test_a_daily_theme_answer_records_that_the_idea_was_named():
    assert _answer("theme-fork").get("idea_named_before_attempt") == "yes"


def test_a_study_game_answer_records_its_hint():
    m = _answer("study-abc12")
    assert m.get("idea_named_before_attempt") == "yes"
    assert m.get("hint_shown_before_attempt") == "yes"
    assert m.get("assistance") == "hint_shown"


def test_naming_the_idea_never_hides_a_shown_answer():
    from services import practice_assistance as pa

    shown = {"assistance": pa.ANSWER, "answer_revealed_before_attempt": "yes",
             "hint_shown_before_attempt": "no", "measured": True}
    out = pa.with_named_idea(shown, hint_on_page=True)
    assert out["assistance"] == pa.ANSWER
    assert out["idea_named_before_attempt"] == "yes"


def test_a_store_that_cannot_be_read_still_records_the_hint_on_the_page():
    """A failed read lands on 'not known', but a hint the page always shows is
    known regardless, and it can only ever move an answer away from 'alone'."""
    from services import practice_assistance as pa

    out = pa.with_named_idea(pa.unmeasured("hint_state_unreadable"), hint_on_page=True)
    assert out["assistance"] == pa.HINT
    assert out["hint_shown_before_attempt"] == "yes"
    assert out["idea_named_before_attempt"] == "yes"
