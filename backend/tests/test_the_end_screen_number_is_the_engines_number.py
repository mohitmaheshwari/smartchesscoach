"""
The end screen prints the engine's number, or no number.

From the tester's retest of releases 77-80 (report_2026-12-14):

  "Nc3 ... lost 0.0 pawns" and "Bh6 (blunder) Lost 0.0 pawns" on a move
  that went +2.29 to -2.39, on a screen that also said "Accuracy 100%".

  "Priority: Fix 'Overconfidence in Winning Positions'" still on both end
  screens, and one habit listed three ways on one screen: "4 times",
  "(5 times)" and "New pattern spotted".

Cause of the first: one of the two writers of a session's `evaluations`
(routes/coach_play.py:10509-10517) appends a row with evals and no cp_loss,
and the grade for that move is written separately onto move_history as
`evaluation` (:10488). _verdict_of read cp_loss, found None, and returned a
cost of 0.0 -- which both the sentence and _calculate_accuracy believed.

Cause of the second: a prose-against-prose comparison that the renamed
labels broke, plus a count read before this game was written to memory and
printed next to a count that had this game added.

Run directly:
    python -m pytest tests/test_the_end_screen_number_is_the_engines_number.py
"""

import asyncio
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.postgame_analysis import (  # noqa: E402
    HabitType,
    HabitViolation,
    MistakeAnalysis,
    MistakeType,
    PerformanceRating,
    _analyze_mistakes,
    _calculate_accuracy,
    _cost_in_pawns,
    _generate_memory_insights,
    _generate_recommendations,
    _remembered,
    _same_habit,
    _verdict_of,
)


# ─── what a move cost ───────────────────────────────────────────────

def test_cp_loss_is_used_when_it_is_there():
    assert _cost_in_pawns({"cp_loss": 468}, {}) == 4.68


def test_the_evals_on_the_row_answer_when_cp_loss_does_not():
    # The tester's Bh6: +2.29 before, -2.39 after, student's own side.
    row = {"move_quality": "blunder", "eval_before": 2.29, "eval_after": -2.39}
    assert abs(_cost_in_pawns(row, {}) - 4.68) < 0.001


def test_the_move_row_answers_when_the_eval_row_has_nothing():
    move = {"evaluation": "mistake", "eval_before": 1.0, "eval_after": -0.5}
    assert abs(_cost_in_pawns({}, move) - 1.5) < 0.001


def test_a_move_that_gained_is_not_reported_as_a_cost():
    assert _cost_in_pawns({"eval_before": -1.0, "eval_after": 1.0}, {}) is None


def test_nothing_on_record_means_nothing_is_claimed():
    assert _cost_in_pawns({"move_quality": "blunder"}, {}) is None


def test_the_verdict_carries_no_cost_rather_than_a_zero_one():
    kind, cost, _best = _verdict_of({"move_quality": "blunder"}, {})
    assert kind is MistakeType.BLUNDER
    assert cost is None, "0.0 is a claim; None is the absence of one"


def test_the_end_screen_no_longer_grades_at_all():
    """
    Retest item 1 (cards 0/2/3, end screen 2/1/4) was a second grader here:
    when the stored grade was missing, _verdict_of worked one out. Giving it
    the card's own bands narrowed the gap but could not close it -- the end
    screen also graded different NUMBERS, from a second search of the same
    position, and on whatever rating it was handed. On R90 one game's cards
    said 1/3/1 and its end screen said 4/1/4 (report_2026-12-14, game
    5d6a5e94).

    There is one grade now: the card's. See
    tests/test_the_end_screen_reads_the_cards_grades.py.
    """
    for rating in (800, 1200, 1600, 1900):
        assert _verdict_of({"cp_loss": 120}, {}, rating) is None, rating
        assert _verdict_of({"eval_before": 1.0, "eval_after": -0.2}, {}, rating) is None


def test_the_stored_grade_is_what_comes_back():
    """And it comes back the same at every rating, because it is not a
    judgement being made here -- it is one being repeated."""
    for rating in (800, 1200, 1600, 1900):
        kind, _cost, _best = _verdict_of(
            {"cp_loss": 120, "move_quality": "inaccuracy"}, {}, rating)
        assert kind is MistakeType.INACCURACY, rating


def test_a_move_that_gained_is_not_an_error_either():
    """It is not graded here at all now; an ungraded move is no verdict."""
    assert _verdict_of({"eval_before": -1.0, "eval_after": 1.0}, {}, 1200) is None
    kind, change, _best = _verdict_of(
        {"eval_before": -1.0, "eval_after": 1.0, "move_quality": "excellent"},
        {}, 1200)
    assert kind is None
    assert change is None or change <= 0


def test_the_verdict_costs_what_the_evals_say():
    kind, cost, _best = _verdict_of(
        {"move_quality": "blunder", "eval_before": 2.29, "eval_after": -2.39}, {}
    )
    assert kind is MistakeType.BLUNDER
    assert abs(cost + 4.68) < 0.001


# ─── the sentence ───────────────────────────────────────────────────

def _mistakes(move_history, evaluations, user_color="white"):
    return asyncio.run(_analyze_mistakes(move_history, evaluations, user_color))


def test_no_sentence_says_zero_point_zero_pawns():
    history = [{"move": "Bh6", "by": "player", "fen_before": "", "fen_after": ""}]
    evaluations = [{"move_index": 0, "move": "Bh6", "move_quality": "blunder"}]
    said = _mistakes(history, evaluations)
    assert len(said) == 1
    assert "0.0 pawns" not in said[0].explanation
    assert said[0].evaluation_change is None


def test_the_real_number_is_still_printed_when_it_is_known():
    history = [{"move": "Bh6", "by": "player", "fen_before": "", "fen_after": ""}]
    evaluations = [{
        "move_index": 0, "move": "Bh6", "move_quality": "blunder",
        "eval_before": 2.29, "eval_after": -2.39,
    }]
    said = _mistakes(history, evaluations)
    assert "4.7 pawns" in said[0].explanation


# ─── praise never explains a mistake ────────────────────────────────

def test_the_classifiers_praise_patterns_are_all_known_here():
    """
    Every pattern mistake_classifier counts as a good play has to be in
    _NOT_FAULTS, or its praise sentence can be printed under an error grade.
    """
    import mistake_classifier as mc
    from services.postgame_analysis import _NOT_FAULTS

    good = {
        mc.MistakeType.AVOIDED_FORK.value, mc.MistakeType.AVOIDED_PIN.value,
        mc.MistakeType.AVOIDED_SKEWER.value, mc.MistakeType.AVOIDED_THREAT.value,
        mc.MistakeType.AVOIDED_DISCOVERED_ATTACK.value,
        mc.MistakeType.EXECUTED_FORK.value, mc.MistakeType.EXECUTED_PIN.value,
        mc.MistakeType.EXECUTED_SKEWER.value,
        mc.MistakeType.EXECUTED_DISCOVERED_ATTACK.value,
        mc.MistakeType.EXPLOITED_OVERLOADED_DEFENDER.value,
        mc.MistakeType.GOOD_MOVE.value, mc.MistakeType.EXCELLENT_MOVE.value,
    }
    assert good <= set(_NOT_FAULTS), good - set(_NOT_FAULTS)


def test_a_fault_pattern_is_still_a_fault():
    from services.postgame_analysis import _is_a_fault

    for fault in ("hanging_piece", "walked_into_fork", "missed_fork",
                  "king_safety_error", "material_blunder"):
        assert _is_a_fault(fault), fault


def test_praise_does_not_replace_the_explanation_of_an_error(monkeypatch):
    """Retest false claim 3: "Qxg7 (inaccuracy) Excellent fork with your queen!"."""
    import mistake_classifier as mc

    class _Praise:
        mistake_type = mc.MistakeType.EXECUTED_FORK
        pattern_details = {"reason": "Excellent fork with your queen!"}

    monkeypatch.setattr(mc, "classify_mistake", lambda **_kw: _Praise())

    history = [{
        "move": "Qxg7", "by": "player",
        "fen_before": "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3",
        "fen_after": "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq - 2 3",
    }]
    evaluations = [{
        "move_index": 0, "move": "Qxg7", "move_quality": "inaccuracy",
        "eval_before": 1.0, "eval_after": 0.4,
    }]
    said = _mistakes(history, evaluations)
    assert len(said) == 1
    assert "Excellent" not in said[0].explanation
    # The pattern itself is still recorded, just not used as the words.
    assert said[0].tactical_pattern == "executed_fork"


# ─── the accuracy ───────────────────────────────────────────────────

def _m(kind, change):
    return MistakeAnalysis(
        move_number=1, move_played="Bh6", mistake_type=kind,
        severity="critical", explanation="", evaluation_change=change,
    )


def test_a_blunder_of_unknown_cost_blocks_the_accuracy():
    assert _calculate_accuracy([_m(MistakeType.BLUNDER, None)], 30) is None


def test_a_blunder_with_a_cost_still_scores():
    accuracy = _calculate_accuracy([_m(MistakeType.BLUNDER, -4.68)], 30)
    assert accuracy is not None
    assert accuracy < 100


def test_a_clean_game_still_scores_100():
    assert _calculate_accuracy([], 30) == 100.0


def test_no_judged_moves_is_not_a_hundred_percent():
    assert _calculate_accuracy([], 0) is None


# ─── the habit's name and its count ──────────────────────────────────

def test_the_renamed_label_is_still_the_same_habit():
    assert _same_habit("Big Mistakes While Winning", "overconfidence")
    assert _same_habit("Overconfidence in Winning Positions", "overconfidence")
    assert _remembered([{"name": "Big Mistakes While Winning", "count": 4}],
                       "overconfidence") is not None


def test_two_different_habits_are_not_the_same_habit():
    assert not _same_habit("Big Mistakes While Winning", "early_queen")


def test_the_priority_line_never_says_a_personality_label():
    priority, suggestions = _generate_recommendations(
        mistakes=[],
        habit_violations=[],
        habits_weak=[],
        perf_rating=PerformanceRating(1200, "low", "at", 0),
        known_weaknesses=[{"name": "Overconfidence in Winning Positions", "count": 4}],
    )
    line = next(s for s in suggestions if s.startswith("Priority:"))
    assert "Overconfidence" not in line
    assert "Big Mistakes While Winning" in line
    assert "overconfidence" not in priority


def _insights(known, violations):
    return _generate_memory_insights(
        mistakes=[], habit_violations=violations, habits_improved=[],
        known_weaknesses=known, games_together=6, avg_accuracy=70.0,
        avg_blunders=1.0, perf_rating=1200, actual_rating=1200,
    )


def test_one_habit_is_reported_once_not_as_old_and_new_at_once():
    known = [{"name": "Big Mistakes While Winning", "count": 4}]
    violations = [HabitViolation(HabitType.OVERCONFIDENCE, 0, "big mistake while winning")]
    kinds = [i.insight_type for i in _insights(known, violations)]
    assert "recurring_pattern" in kinds
    assert "first_time" not in kinds


def test_the_sentence_and_the_count_are_the_same_number():
    known = [{"name": "Big Mistakes While Winning", "count": 4}]
    violations = [HabitViolation(HabitType.OVERCONFIDENCE, 0, "big mistake while winning")]
    recurring = next(i for i in _insights(known, violations)
                     if i.insight_type == "recurring_pattern")
    assert recurring.occurrence_count == 5
    assert "5 times" in recurring.message
    assert "4" not in recurring.message, "the card said 5 while the sentence said 4"


def test_the_gentle_tier_is_still_the_gentle_tier():
    """
    The number moved up by one; the tone must not. A habit remembered twice
    still gets the quiet line, not "let's focus on this".
    """
    known = [{"name": "Early Queen Development", "count": 2}]
    violations = [HabitViolation(HabitType.EARLY_QUEEN, 5, "queen out early")]
    recurring = next(i for i in _insights(known, violations)
                     if i.insight_type == "recurring_pattern")
    assert "stay aware" in recurring.message.lower()
    assert recurring.occurrence_count == 3


def test_a_habit_the_coach_has_never_seen_is_still_announced_as_new():
    violations = [HabitViolation(HabitType.EARLY_QUEEN, 3, "queen out early")]
    kinds = [i.insight_type for i in _insights([], violations)]
    assert "first_time" in kinds
