"""A move's grade must come from the evaluation of THAT move.

The tester's game 90c6f085-f74c-4dd5-92d6-e703115c1cee, played on R97
(report_2026-12-14, "Retest after releases 96-98"):

    cards 0 blunders / 3 mistakes / 2 inaccuracies
    end screen 3 / 0 / 6
    "6. f4 (inaccuracy) lost 0.3 pawns"
    "7. Nf3 (inaccuracy) lost 0.2 pawns"

Both of those were Stockfish's own top move, and both cards were clean.
Replayed through the card's own evaluator at 800, 1200 and 1600, f4 and Nf3
came back `good` with cp_loss 0 and played_is_best True on every one of
three runs (depth 22 agrees: f4 -157 against Nf3 -160, and Nf3 +40 ahead of
Qd2 -127). So nothing that looked at the played move called it an
inaccuracy.

The row that did is a row for a move the student never played.
`/evaluate-pending` pushes one `coaching_decisions` row per
(move_index, uci) -- its `move_key` -- and a student who picks a piece up,
sees the evaluation and puts it back leaves a second row at the same index.
`_unified_coach_turn` selected by `move_index` alone and took the LAST
match, so the candidate's grade could be written onto the played move, into
both `move_history[i].evaluation` and the `evaluations` row the end screen
counts.

These tests pin the selector to the move that was actually played, and keep
the two cases that have nothing to compare matching as they did before.

Run:
    python -m pytest tests/test_the_grade_belongs_to_the_move_that_was_played.py -q
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from routes.coach_play import decision_grades_played_move  # noqa: E402


# ─── The tester's own two moves ───────────────────────────────────
# White's 6th move is move_history index 10, White's 7th is index 12.
# Each index carries the clean row for the move that was played and a row
# for a candidate graded an inaccuracy, with the cost the end screen
# printed.

F4_INDEX, F4_UCI = 10, "f2f4"
NF3_INDEX, NF3_UCI = 12, "g1f3"

F4_PLAYED = {
    "move_index": F4_INDEX,
    "move_key": f"{F4_INDEX}:{F4_UCI}",
    "source": "pwc_unified_v1",
    "eval_valid": True,
    "move_quality": "good",
    "cp_loss": 0,
    "best_move": "",
}
F4_CANDIDATE = {
    "move_index": F4_INDEX,
    "move_key": f"{F4_INDEX}:g1f3",
    "source": "pwc_unified_v1",
    "eval_valid": True,
    "move_quality": "inaccuracy",
    "cp_loss": 30,              # the screen's "lost 0.3 pawns"
    "best_move": "Nf3",
}
NF3_PLAYED = {
    "move_index": NF3_INDEX,
    "move_key": f"{NF3_INDEX}:{NF3_UCI}",
    "source": "pwc_unified_v1",
    "eval_valid": True,
    "move_quality": "good",
    "cp_loss": 0,
    "best_move": "",
}
NF3_CANDIDATE = {
    "move_index": NF3_INDEX,
    "move_key": f"{NF3_INDEX}:d1d2",
    "source": "pwc_unified_v1",
    "eval_valid": True,
    "move_quality": "inaccuracy",
    "cp_loss": 20,              # the screen's "lost 0.2 pawns"
    "best_move": "Qd2",
}


def _selected(decisions, move_index, played_uci):
    """What _unified_coach_turn would pick: the last matching unified row."""
    return next(
        (
            item
            for item in reversed(decisions)
            if item.get("source") == "pwc_unified_v1"
            and decision_grades_played_move(item, move_index, played_uci)
            and item.get("eval_valid")
        ),
        None,
    )


# ─── The two moves the tester reported ────────────────────────────

def test_f4_is_graded_by_f4_not_by_the_candidate_beside_it():
    """6.f4's card was clean; the screen said inaccuracy, lost 0.3 pawns."""
    decisions = [F4_PLAYED, F4_CANDIDATE]      # candidate pushed last
    chosen = _selected(decisions, F4_INDEX, F4_UCI)
    assert chosen is F4_PLAYED
    assert chosen["move_quality"] == "good"
    assert chosen["cp_loss"] == 0


def test_nf3_is_graded_by_nf3_not_by_the_candidate_beside_it():
    """7.Nf3's card was clean; the screen said inaccuracy, lost 0.2 pawns."""
    decisions = [NF3_PLAYED, NF3_CANDIDATE]
    chosen = _selected(decisions, NF3_INDEX, NF3_UCI)
    assert chosen is NF3_PLAYED
    assert chosen["move_quality"] == "good"
    assert chosen["cp_loss"] == 20 - 20       # i.e. 0; the 20 was not this move


def test_the_candidates_cost_never_reaches_the_played_move():
    """The 0.3 and 0.2 pawns the screen printed came from these rows."""
    for index, uci, candidate in (
        (F4_INDEX, F4_UCI, F4_CANDIDATE),
        (NF3_INDEX, NF3_UCI, NF3_CANDIDATE),
    ):
        assert not decision_grades_played_move(candidate, index, uci)


def test_order_does_not_decide_it():
    """The bug was 'last row at this index wins'. Either order, same answer."""
    for decisions in ([F4_PLAYED, F4_CANDIDATE], [F4_CANDIDATE, F4_PLAYED]):
        assert _selected(decisions, F4_INDEX, F4_UCI) is F4_PLAYED


def test_a_candidate_at_a_different_index_is_not_confused_for_this_one():
    decisions = [F4_PLAYED, NF3_CANDIDATE, NF3_PLAYED]
    assert _selected(decisions, F4_INDEX, F4_UCI) is F4_PLAYED
    assert _selected(decisions, NF3_INDEX, NF3_UCI) is NF3_PLAYED


def test_three_candidates_at_one_index_still_resolve_to_the_played_move():
    decisions = [
        {**F4_CANDIDATE, "move_key": f"{F4_INDEX}:d1e2", "move_quality": "mistake"},
        F4_PLAYED,
        F4_CANDIDATE,
        {**F4_CANDIDATE, "move_key": f"{F4_INDEX}:a2a3", "move_quality": "blunder"},
    ]
    assert _selected(decisions, F4_INDEX, F4_UCI) is F4_PLAYED


# ─── What must keep matching as it did ────────────────────────────

def test_a_row_from_before_move_key_still_matches_on_the_index():
    """Older sessions carry no move_key. Leaving the move ungraded would be
    a worse answer than the one we had."""
    legacy = {
        "move_index": F4_INDEX,
        "source": "pwc_unified_v1",
        "eval_valid": True,
        "move_quality": "good",
    }
    assert decision_grades_played_move(legacy, F4_INDEX, F4_UCI)
    assert _selected([legacy], F4_INDEX, F4_UCI) is legacy


def test_a_stored_move_with_no_uci_falls_back_to_the_index():
    """Nothing to compare: match as before rather than grade nothing."""
    assert decision_grades_played_move(F4_CANDIDATE, F4_INDEX, "")
    assert _selected([F4_PLAYED, F4_CANDIDATE], F4_INDEX, "") is F4_CANDIDATE


def test_case_does_not_matter_in_either_direction():
    assert decision_grades_played_move(F4_PLAYED, F4_INDEX, "F2F4")
    assert decision_grades_played_move(
        {**F4_PLAYED, "move_key": f"{F4_INDEX}:F2F4"}, F4_INDEX, F4_UCI
    )


def test_a_promotion_is_a_different_move_from_the_plain_push():
    """move_key carries the full uci, promotion suffix included."""
    queen = {"move_index": 40, "move_key": "40:e7e8q"}
    knight = {"move_index": 40, "move_key": "40:e7e8n"}
    assert decision_grades_played_move(queen, 40, "e7e8q")
    assert not decision_grades_played_move(knight, 40, "e7e8q")


# ─── Nothing crashes on a malformed row ───────────────────────────

@pytest.mark.parametrize("item", [None, "a string", 42, []])
def test_a_row_that_is_not_a_row_is_simply_not_a_match(item):
    assert not decision_grades_played_move(item, F4_INDEX, F4_UCI)


def test_a_row_with_no_index_is_not_a_match():
    assert not decision_grades_played_move({"move_key": f"{F4_INDEX}:{F4_UCI}"},
                                           F4_INDEX, F4_UCI)


def test_a_malformed_move_key_falls_back_to_the_index():
    """No colon means nothing to read a move out of."""
    assert decision_grades_played_move(
        {"move_index": F4_INDEX, "move_key": "nonsense"}, F4_INDEX, F4_UCI
    )


def test_the_selector_is_wired_into_the_unified_turn():
    """A test that passes while the route still matches by index alone
    would prove nothing."""
    import inspect
    from routes import coach_play

    source = inspect.getsource(coach_play._unified_coach_turn)
    selector = inspect.getsource(coach_play.card_grade_row)
    assert "card_grade_row(" in source
    assert "decision_grades_played_move" in selector
    assert 'move_history[user_index].get("uci")' in source
    # The two old index-only comparisons are gone from the selector.
    assert 'item.get("move_index") == user_index' not in source
    assert 'item.get("move_index") == move_index' not in selector
