"""The end screen reports the grade each card showed. It never grades again.

The tester's game 5d6a5e94-73b5-4873-8a87-c32339702096, played on R90
(report_2026-12-14, "Retest after releases 86-90"): the move cards said
1 Blunder, 3 Mistakes, 1 Inaccuracy. The end screen of the same game said
4 / 1 / 4, called 2.d4 an inaccuracy that "lost 0.1 pawns" when its own card
had said "d4 is the best move in this position", and called 5.Nc3 an
inaccuracy when its card said Good.

A coach session carries the card's grade in two places, both written by
routes/coach_play.py while the game is on:

  * `evaluations[].move_quality`, pushed with `move_index` (:10292), and
  * `move_history[i].evaluation` (:10282).

The end screen had a THIRD answer: when neither was on the row it reached,
_verdict_of graded the move itself from whatever numbers were lying about.
Two searches of one position differ by a few centipawns, and a second grader
on a second rating differs by a whole band -- so the screen contradicted the
card the student had already read.

The game below is the tester's, move for move, with the grade each card
showed. Every test here says the same thing: those sixteen grades come back
out, whatever numbers or rating the screen is handed.

Run:
    python -m pytest tests/test_the_end_screen_reads_the_cards_grades.py -q
"""
import asyncio
import os
import sys
from collections import Counter
from typing import Dict, List, Optional

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.postgame_analysis import (  # noqa: E402
    MistakeType,
    _analyze_mistakes,
    _calculate_accuracy,
    _enough_to_score,
    _verdict_of,
    judged_and_played,
)

# The tester's sixteen moves as White, with the grade on each card
# (r90_pwc2_log.txt). Nc3 is played twice -- moves 3 and 5 -- which is why a
# lookup by notation cannot be trusted.
CARDS = [
    ("e4", "good"), ("d4", "good"), ("Nc3", "good"), ("Na4", "mistake"),
    ("Nc3", "good"), ("Nf3", "good"), ("Bd2", "good"), ("e5", "good"),
    ("Rb1", "mistake"), ("Ne5", "good"), ("Bf4", "good"), ("Bb5", "blunder"),
    ("Nxb5", "good"), ("c4", "good"), ("Ke2", "mistake"), ("Be3", "inaccuracy"),
]
COACH_REPLIES = [
    "Nc6", "Nf6", "d6", "c6", "Qa5", "Qc7", "e5", "exd4",
    "e4", "Nbd7", "a5", "axb5", "Qb6", "e6", "Nd5", "Nxe3",
]
AS_PLAYED = 1, 3, 1   # blunders, mistakes, inaccuracies, from the cards


def session(
    *,
    stored_grades: bool = True,
    eval_before: float = 0.5,
    eval_after: float = 0.4,
    writer_b_rows: bool = True,
    overwrite_evaluation: Optional[str] = None,
):
    """The game as the live loop stores it.

    `eval_before`/`eval_after` are the numbers a second grader would work
    from. They are deliberately a loss big enough to be graded something, so
    a test can tell "read the card" from "graded it again".
    """
    history: List[Dict] = []
    rows: List[Dict] = []
    for n, ((san, grade), reply) in enumerate(zip(CARDS, COACH_REPLIES)):
        index = len(history)
        move = {"move": san, "by": "player",
                "eval_before": eval_before, "eval_after": eval_after}
        if overwrite_evaluation is not None:
            move["evaluation"] = overwrite_evaluation
        elif stored_grades:
            move["evaluation"] = grade
        history.append(move)
        history.append({"move": reply, "by": "coach"})
        if stored_grades:
            # Writer A: keyed by move_index, carries the card's own grade.
            rows.append({
                "move_index": index, "move_number": n + 1, "move": san,
                "by": "player", "move_quality": grade,
                "eval_before": eval_before, "eval_after": eval_after,
                "cp_loss": int(round((eval_before - eval_after) * 100)),
            })
        if writer_b_rows:
            # Writer B: no move_index, no grade. Matched by notation only.
            rows.append({
                "move_number": n + 1, "move": san, "by": "player",
                "score": eval_after,
                "eval_before": eval_before, "eval_after": eval_after,
            })
    return history, rows


def counts(mistakes) -> Dict[str, int]:
    seen = Counter(m.mistake_type for m in mistakes)
    return {
        "blunders": seen[MistakeType.BLUNDER],
        "mistakes": seen[MistakeType.MISTAKE],
        "inaccuracies": seen[MistakeType.INACCURACY],
    }


def analyse(history, rows, rating=1200):
    return asyncio.run(_analyze_mistakes(history, rows, "white", rating))


# ─── THE GAME THE TESTER PLAYED ───────────────────────────────────


def test_the_end_screen_counts_what_the_cards_said():
    history, rows = session()
    got = counts(analyse(history, rows))
    assert (got["blunders"], got["mistakes"], got["inaccuracies"]) == AS_PLAYED


def test_the_best_move_is_never_called_an_inaccuracy():
    """2.d4 was the top move and its card said so. The end screen printed
    "Move 2. d4 (inaccuracy) ... lost 0.1 pawns"."""
    history, rows = session(eval_before=0.55, eval_after=0.45)
    flagged = {m.move_played for m in analyse(history, rows)}
    assert "d4" not in flagged
    assert "e4" not in flagged


def test_a_move_played_twice_keeps_its_own_grade():
    """Nc3 is moves 3 and 5. Both cards said Good; the screen called 5 an
    inaccuracy."""
    history, rows = session()
    assert "Nc3" not in {m.move_played for m in analyse(history, rows)}


def test_the_rating_cannot_change_the_count():
    """The end screen and the card do not have to agree on the student's
    rating -- the session default is 1200 while the coach's own reading of
    this student was 1407. A grade already given cannot move."""
    history, rows = session()
    for rating in (600, 800, 1200, 1407, 1900, 2400):
        got = counts(analyse(history, rows, rating))
        assert (got["blunders"], got["mistakes"], got["inaccuracies"]) == AS_PLAYED, rating


def test_the_numbers_cannot_change_the_count():
    """A second search of the same position differs by a few centipawns.
    That difference used to be the whole verdict."""
    for before, after in ((0.5, 0.4), (3.0, -3.0), (0.0, 0.0), (-2.0, -2.4)):
        history, rows = session(eval_before=before, eval_after=after)
        got = counts(analyse(history, rows))
        assert (got["blunders"], got["mistakes"], got["inaccuracies"]) == AS_PLAYED


def test_writer_bs_rows_cannot_outvote_the_card():
    """Writer B pushes a row with no move_index and no grade. It must not be
    the row the screen reads."""
    with_b, rows_with = session(writer_b_rows=True)
    without_b, rows_without = session(writer_b_rows=False)
    assert counts(analyse(with_b, rows_with)) == counts(analyse(without_b, rows_without))


# ─── WHAT HAPPENS WHEN NOBODY WROTE A GRADE ───────────────────────


def test_an_ungraded_move_is_not_graded_now():
    """"Not judged" and "judged and fine" are different answers, and so are
    "not judged" and "let me work one out". The screen says how many moves
    were judged; it does not invent verdicts for the rest."""
    history, rows = session(stored_grades=False)
    assert analyse(history, rows) == []
    judged, played = judged_and_played(history, rows, "white")
    assert played == 16
    assert judged == 0


def test_an_ungraded_game_cannot_claim_an_accuracy():
    """The screen's own chain: count what was judged, refuse a figure when
    that is too little of the game, and score only over the judged moves."""
    history, rows = session(stored_grades=False)
    judged, played = judged_and_played(history, rows, "white")
    assert not _enough_to_score(judged, played)
    assert _calculate_accuracy(analyse(history, rows), judged) is None


def test_a_graded_game_still_gets_an_accuracy():
    history, rows = session()
    judged, played = judged_and_played(history, rows, "white")
    assert _enough_to_score(judged, played)
    accuracy = _calculate_accuracy(analyse(history, rows), judged)
    assert accuracy is not None and 0 <= accuracy <= 100


def test_a_half_graded_game_counts_only_the_graded_half():
    history, rows = session()
    for move in history:
        if move.get("by") == "player" and move["move"] in ("Ke2", "Be3"):
            move.pop("evaluation", None)
    rows = [r for r in rows
            if not (r.get("move_quality") and r["move"] in ("Ke2", "Be3"))]
    got = counts(analyse(history, rows))
    assert (got["blunders"], got["mistakes"], got["inaccuracies"]) == (1, 2, 0)
    judged, played = judged_and_played(history, rows, "white")
    assert (judged, played) == (14, 16)


# ─── _verdict_of, DIRECTLY ────────────────────────────────────────


def test_a_stored_grade_is_returned_unchanged():
    for grade, kind in (("blunder", MistakeType.BLUNDER),
                        ("mistake", MistakeType.MISTAKE),
                        ("inaccuracy", MistakeType.INACCURACY),
                        ("good", None),
                        ("excellent", None)):
        verdict = _verdict_of({"move_quality": grade}, {}, 1200)
        assert verdict is not None
        assert verdict[0] is kind, grade


def test_the_grade_on_the_move_is_read_when_the_row_has_none():
    verdict = _verdict_of({"eval_before": 3.0, "eval_after": -3.0},
                          {"evaluation": "inaccuracy"}, 1200)
    assert verdict[0] is MistakeType.INACCURACY


def test_a_row_with_no_grade_at_all_is_not_a_verdict():
    assert _verdict_of({"cp_loss": 400}, {}, 1200) is None
    assert _verdict_of({"eval_before": 3.0, "eval_after": -3.0}, {}, 1200) is None
    assert _verdict_of({}, {}, 1200) is None


def test_the_cost_still_comes_from_the_record():
    """The grade is the card's. The figure beside it is still whatever the
    engine wrote, and stays absent when nothing wrote one."""
    _kind, cost, _best = _verdict_of(
        {"move_quality": "blunder", "cp_loss": 470}, {}, 1200)
    assert cost == pytest.approx(-4.7)
    _kind, cost, _best = _verdict_of({"move_quality": "blunder"}, {}, 1200)
    assert cost is None


def test_the_screen_has_no_grader_of_its_own_left():
    import io

    source = io.open(
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "services", "postgame_analysis.py"),
        encoding="utf-8").read()
    start = source.index("def _verdict_of(")
    body = source[start:source.index("\ndef ", start + 10)]
    assert "_grade_from_cost" not in body, (
        "_verdict_of must report the stored grade, never work one out")


# ─── TWO WRITERS, EITHER ORDER ────────────────────────────────────


def _interleave(graded_first: bool):
    """Both rows for every move, in the given order."""
    history, _rows = session(writer_b_rows=False)
    rows = []
    n = 0
    for index, move in enumerate(history):
        if move.get("by") != "player":
            continue
        n += 1
        san = move["move"]
        a = {"move_index": index, "move_number": n, "move": san, "by": "player",
             "move_quality": move["evaluation"], "eval_before": 0.5,
             "eval_after": 0.4, "cp_loss": 10}
        b = {"move_index": index, "move_number": n, "move": san, "by": "player",
             "score": -3.0, "eval_before": 3.0, "eval_after": -3.0}
        rows.extend([a, b] if graded_first else [b, a])
    return history, rows


@pytest.mark.parametrize("graded_first", [True, False])
def test_the_row_that_knows_the_grade_wins_whichever_landed_first(graded_first):
    history, rows = _interleave(graded_first)
    got = counts(analyse(history, rows))
    assert (got["blunders"], got["mistakes"], got["inaccuracies"]) == AS_PLAYED


def test_the_numberless_row_cannot_shadow_the_graded_one():
    """Both writers stamp move_index now, so both land in the same slot."""
    from services.postgame_analysis import _eval_lookups

    graded = {"move_index": 4, "move": "Nc3", "move_quality": "good"}
    bare = {"move_index": 4, "move": "Nc3", "eval_before": 3.0, "eval_after": -3.0}
    for order in ((graded, bare), (bare, graded)):
        by_index, by_san = _eval_lookups(list(order))
        assert by_index[4]["move_quality"] == "good"
        assert by_san["Nc3"]["move_quality"] == "good"


def test_the_live_loop_stamps_the_index_on_its_row():
    import io

    source = io.open(
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "routes", "coach_play.py"),
        encoding="utf-8").read()
    assert '_row["move_index"] = _eval_index' in source
    assert '_row["move_quality"] = move_history[_eval_index].get("evaluation")' in source


def test_the_live_loop_does_not_overwrite_the_cards_grade():
    import io

    source = io.open(
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "routes", "coach_play.py"),
        encoding="utf-8").read()
    at = source.index('move_history[i]["evaluation"] = _classify_move(')
    before = source[at - 700:at]
    assert 'if not move_history[i].get("evaluation"):' in before


# ─── ONE HABIT, ONE NUMBER ────────────────────────────────────────


def _violation(habit_value: str):
    from services.postgame_analysis import HabitType, HabitViolation

    return HabitViolation(
        habit_type=HabitType(habit_value), move_number=4,
        description="Left the pawn on e4 where it could be taken.",
    )


def test_one_habit_carries_one_number_down_the_screen():
    """The tester's screen said "in 7 of your games", "(7 times)" and "it's
    appeared 6 times" about one habit."""
    from services.postgame_analysis import (
        _generate_memory_insights, _generate_recommendations,
        PerformanceRating,
    )

    known = [{"name": "one_move_blunder", "count": 6, "improving": False}]
    violations = [_violation("one_move_blunder")]
    insights = _generate_memory_insights(
        [], violations, [], known, games_together=9, avg_accuracy=50,
        avg_blunders=1, perf_rating=1200, actual_rating=1200,
    )
    recurring = [i for i in insights if i.insight_type == "recurring_pattern"]
    assert len(recurring) == 1
    assert recurring[0].occurrence_count == 7
    assert "7 of your games" in recurring[0].message

    _priority, suggestions = _generate_recommendations(
        [], violations, [], PerformanceRating(
            estimated_rating=1200, confidence="low",
            comparison_to_actual="same", rating_change_suggested=0),
        known,
    )
    line = next(s for s in suggestions if s.startswith("Priority: Fix"))
    assert "appeared 7 times" in line, line


def test_a_habit_that_stayed_away_today_does_not_gain_a_game():
    from services.postgame_analysis import (
        _generate_recommendations, PerformanceRating,
    )

    known = [{"name": "one_move_blunder", "count": 6, "improving": False}]
    _priority, suggestions = _generate_recommendations(
        [], [], [], PerformanceRating(
            estimated_rating=1200, confidence="low",
            comparison_to_actual="same", rating_change_suggested=0),
        known,
    )
    line = next(s for s in suggestions if s.startswith("Priority: Fix"))
    assert "appeared 6 times" in line, line


def test_the_number_is_worked_out_in_one_place():
    import io

    source = io.open(
        os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "services", "postgame_analysis.py"),
        encoding="utf-8").read()
    assert source.count("def _times_seen(") == 1
    assert "weakness_count + 1" not in source
    assert "it's appeared {worst.get('count')}" not in source
