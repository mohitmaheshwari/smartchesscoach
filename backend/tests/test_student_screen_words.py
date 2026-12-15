"""Words a student reads must not be our internal names or a pasted seam.

report_2026-12-14: "overconfidence - avoided this game!" on the end screen,
"Next time, After choosing your move, ask: ...moved?." on Progress 2.
"""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.coach_memory import student_facing_name  # noqa: E402
from services.progress_two import _as_clause  # noqa: E402


def test_habit_ids_become_names():
    assert student_facing_name("overconfidence") == "Big Mistakes While Winning"
    for raw in ("overconfidence", "early_queen", "one_move_blunder", "impatience"):
        name = student_facing_name(raw)
        assert "_" not in name and name[:1].isupper(), (raw, name)


def test_next_time_reads_as_one_sentence():
    said = "Next time, " + _as_clause(
        "After choosing your move, ask: can they take the piece I just moved?")
    assert said == ("Next time, after choosing your move, ask: can they take "
                    "the piece I just moved?")
    assert _as_clause("Look at every capture") == "look at every capture."
    assert _as_clause("I check the captures first.") == "I check the captures first."
