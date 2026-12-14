"""The coach names the move, never the person.

The Play with Coach end screen told the tester on 2026-12-14:
"Pattern: Overconfidence in Winning Positions (3 times)", "New pattern
spotted: 'overconfidence'", "I'm starting to understand your style..."
(report_2026-12-14.md, item d). None of that is a fact about the board.
What was measured is a move that gave away a winning position; what was
printed is a claim about who the student is.

Two things had to be true for the sentence to disappear:
  - the catalogue stops minting the label, and
  - the rows already carrying it in coach_memory stop reading it back.
Both are tested here; the second is the one a rename alone would miss.
"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

from services.coach_memory import (  # noqa: E402
    DETECTABLE_WEAKNESSES,
    RENAMED_HABITS,
    student_facing_name,
)
from services.postgame_analysis import (  # noqa: E402
    HabitType,
    HabitViolation,
    _generate_memory_insights,
)

# Words that describe a person rather than a position. Not exhaustive and
# not meant to be: these are the ones this product has actually printed.
ABOUT_THE_PERSON = re.compile(
    r"\boverconfiden\w*|\bimpatien\w*|\bcareless\w*|\breckless\w*|\blazy\b"
    r"|\btimid\b|\bgreedy\b|\bstubborn\w*|\bgiving up\b|\byour style\b"
    r"|\bunderstand you\b",
    re.I,
)


def test_no_habit_in_the_catalogue_is_named_after_the_person():
    named = [
        (habit_id, info["name"])
        for habit_id, info in DETECTABLE_WEAKNESSES.items()
        if ABOUT_THE_PERSON.search(info["name"])
    ]
    assert not named, f"these habit names label the person: {named}"


def test_no_habit_description_labels_the_person_either():
    named = [
        (habit_id, info.get("description", ""))
        for habit_id, info in DETECTABLE_WEAKNESSES.items()
        if ABOUT_THE_PERSON.search(info.get("description", ""))
    ]
    assert not named, f"these habit descriptions label the person: {named}"


def test_a_row_already_stored_under_the_old_label_reads_as_the_new_name():
    for stored in ("Overconfidence in Winning Positions", "Giving Up Too Easily"):
        got = student_facing_name(stored)
        assert not ABOUT_THE_PERSON.search(got), f"{stored!r} still reads as {got!r}"


def test_the_habit_id_and_the_stored_name_give_the_same_words():
    assert student_facing_name("overconfidence") == student_facing_name(
        "Overconfidence in Winning Positions"
    )


def test_an_unknown_habit_is_not_given_a_label():
    assert student_facing_name("some_new_thing") == "Some New Thing"
    assert student_facing_name("") == ""


def test_every_renamed_habit_points_at_a_name_in_the_catalogue():
    names = {info["name"] for info in DETECTABLE_WEAKNESSES.values()}
    unknown = sorted(n for n in RENAMED_HABITS.values() if n not in names)
    # "Moves Played Very Fast" has no catalogue row yet (impatience is only
    # a HabitType), so it is allowed to stand alone -- but nothing else is.
    assert unknown == ["Moves Played Very Fast"], unknown


def test_the_end_screen_insight_drops_the_stored_label():
    """The whole point: a student carrying the old row stops reading it."""
    insights = _generate_memory_insights(
        mistakes=[],
        habit_violations=[HabitViolation(
            habit_type=HabitType.OVERCONFIDENCE,
            move_number=0,
            description="Made 1 big mistake(s) while winning.",
        )],
        habits_improved=[],
        known_weaknesses=[{
            "name": "Overconfidence in Winning Positions",
            "count": 3,
            "improving": False,
        }],
        games_together=4,
        avg_accuracy=70.0,
        avg_blunders=1.0,
        perf_rating=1200,
        actual_rating=1200,
    )
    assert insights, "the recurring pattern should still be reported"
    for insight in insights:
        assert not ABOUT_THE_PERSON.search(insight.message or ""), insight.message
        assert not ABOUT_THE_PERSON.search(insight.pattern_name or ""), insight.pattern_name
    assert any("Big Mistakes While Winning" in (i.message or "") for i in insights), (
        "the measured behaviour should be named instead"
    )


def test_the_milestone_line_no_longer_claims_to_know_the_student():
    insights = _generate_memory_insights(
        mistakes=[],
        habit_violations=[],
        habits_improved=[],
        known_weaknesses=[],
        games_together=5,
        avg_accuracy=70.0,
        avg_blunders=1.0,
        perf_rating=1200,
        actual_rating=1200,
    )
    milestones = [i for i in insights if i.insight_type == "milestone"]
    assert milestones, "game 5 should still be marked"
    for insight in milestones:
        assert not ABOUT_THE_PERSON.search(insight.message)
