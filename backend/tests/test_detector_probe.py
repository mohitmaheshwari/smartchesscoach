"""Tests for the AS provider -- services/detector_probe.py.

The pack's Batch 1 names the cases it wants covered: skip, hints,
retries, equivalent solutions and no feedback leakage. Each has its own
test here, plus one test per refusal, because a refusal with no test is
a comment.

FIXTURES. The move position is
    r3k2r/ppp2ppp/8/3N4/8/8/PPP2PPP/R3K2R w - - 0 1
verified valid with White to move, chosen by listing its legal knight
moves in code rather than by reasoning about the board -- three fixtures
were discarded yesterday for being wrong chess that read fine in prose.
Nxc7+ is d5c7 and Nf6+ is d5f6, which is what makes it useful: the same
move has two spellings, and the UI sends one while items are authored in
the other.
"""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.detector_probe import (          # noqa: E402
    CLAIMS_BARRED_UNDER_IMPOSED_TIME, EXERCISE_ONLY_CLAIMS,
    MIN_ATTEMPTS_FOR_TRAIT, ProbeAttempt, ProbeItem, grade_attempt,
    merge_with_game_evidence, observation_from_attempts)

FORK_FEN = "r3k2r/ppp2ppp/8/3N4/8/8/PPP2PPP/R3K2R w - - 0 1"
ROW = "CG-08-01"


def _item(item_id="i1", **kw):
    base = dict(
        item_id=item_id, row_ids=(ROW,), task="board_move", fen=FORK_FEN,
        accept=("Nxc7+",), truth_source="test fixture, verified in code",
    )
    base.update(kw)
    return ProbeItem(**base)


def _attempt(item_id="i1", **kw):
    base = dict(item_id=item_id, user_id="u1")
    base.update(kw)
    return ProbeAttempt(**base)


# --------------------------------------------------------------------
# the fixture itself
# --------------------------------------------------------------------

def test_the_fixture_position_is_legal_and_its_two_spellings_are_one_move():
    chess = pytest.importorskip("chess")
    board = chess.Board(FORK_FEN)
    assert board.is_valid()
    assert board.turn is chess.WHITE
    assert board.parse_san("Nxc7+") == chess.Move.from_uci("d5c7")


# --------------------------------------------------------------------
# equivalent solutions
# --------------------------------------------------------------------

def test_uci_answer_matches_a_san_authored_item():
    """The spelling must not decide the verdict."""
    out = grade_attempt(_item(), _attempt(answer="d5c7"))
    assert out.verdict == "correct"


def test_san_answer_matches_a_uci_authored_item():
    out = grade_attempt(_item(accept=("d5c7",)), _attempt(answer="Nxc7+"))
    assert out.verdict == "correct"


def test_any_listed_sound_alternative_is_accepted():
    """A sound equivalent marked wrong poisons the numerator."""
    item = _item(accept=("Nxc7+", "Nf6+"))
    assert grade_attempt(item, _attempt(answer="Nf6+")).verdict == "correct"
    assert grade_attempt(item, _attempt(answer="d5f6")).verdict == "correct"


def test_a_different_legal_move_is_incorrect():
    assert grade_attempt(_item(), _attempt(answer="Nb4")).verdict == "incorrect"


def test_an_illegal_answer_is_incorrect_and_does_not_raise():
    assert grade_attempt(_item(), _attempt(answer="Qz9")).verdict == "incorrect"


# --------------------------------------------------------------------
# skip, unsure, hints, retries
# --------------------------------------------------------------------

def test_a_skip_is_not_a_wrong_answer():
    out = grade_attempt(_item(), _attempt(skipped=True))
    assert out.verdict == "skipped"
    assert out.counts_toward_numerator is False


def test_unsure_is_an_honest_answer_and_leaves_the_denominator():
    """Scoring 'unsure' wrong would teach him to guess, and a guess is
    noise we would then have to model."""
    out = grade_attempt(_item(), _attempt(unsure=True))
    assert out.verdict == "skipped"
    assert out.counts_toward_numerator is False


def test_a_solve_after_a_hint_is_graded_but_never_counted():
    out = grade_attempt(_item(), _attempt(answer="d5c7", hint_shown=True))
    assert out.verdict == "correct"          # it is still kept
    assert out.counts_toward_numerator is False
    assert "hint" in out.reason


def test_a_solve_on_a_retry_is_graded_but_never_counted():
    out = grade_attempt(_item(), _attempt(answer="d5c7", retry_index=1))
    assert out.verdict == "correct"
    assert out.counts_toward_numerator is False


# --------------------------------------------------------------------
# "nothing here" items -- the no-leakage half
# --------------------------------------------------------------------

def test_a_nothing_here_item_is_satisfied_by_answering_nothing_here():
    item = _item(task="threat_id", accept=(), answer_is_none=True,
                 control_kind="no_opportunity")
    assert grade_attempt(item, _attempt(answered_none=True)).verdict == "correct"


def test_claiming_a_pattern_on_a_nothing_here_item_is_incorrect():
    item = _item(task="threat_id", accept=(), answer_is_none=True,
                 control_kind="no_opportunity")
    assert grade_attempt(item, _attempt(answer="c7")).verdict == "incorrect"


def test_answering_nothing_here_when_something_was_there_is_incorrect():
    assert grade_attempt(_item(), _attempt(answered_none=True)).verdict \
        == "incorrect"


# --------------------------------------------------------------------
# an item that must not be served at all
# --------------------------------------------------------------------

def test_an_item_with_no_truth_source_cannot_be_graded():
    with pytest.raises(ValueError, match="truth_source"):
        grade_attempt(_item(truth_source=""), _attempt(answer="d5c7"))


def test_an_item_accepting_nothing_is_an_unauthored_item_not_a_trick():
    with pytest.raises(ValueError, match="unauthored"):
        grade_attempt(_item(accept=()), _attempt(answer="d5c7"))


def test_an_attempt_for_another_item_raises():
    with pytest.raises(ValueError):
        grade_attempt(_item("i1"), _attempt("i2", answer="d5c7"))


# --------------------------------------------------------------------
# the four refusals, at observation level
# --------------------------------------------------------------------

def _clean_set(n_real=4, n_controls=1, control_right=True):
    """n_real correct real items plus n_controls answered controls."""
    items, attempts = {}, []
    for k in range(n_real):
        i = _item("r%d" % k)
        items[i.item_id] = i
        attempts.append(_attempt(i.item_id, answer="d5c7"))
    for k in range(n_controls):
        i = _item("c%d" % k, accept=(), answer_is_none=True,
                  control_kind="no_opportunity", task="threat_id")
        items[i.item_id] = i
        attempts.append(_attempt(i.item_id,
                                 answered_none=control_right,
                                 answer=None if control_right else "c7"))
    return items, attempts


def test_a_claim_no_exercise_can_support_abstains_with_a_reason():
    items, attempts = _clean_set()
    obs = observation_from_attempts(ROW, "blunders_when_tilted", items, attempts)
    assert obs.supported is None
    assert "game evidence" in obs.abstain_reason


def test_one_exercise_cannot_establish_a_trait():
    items, attempts = _clean_set(n_real=1, n_controls=1)
    obs = observation_from_attempts(ROW, "recognises_pattern", items, attempts)
    assert obs.supported is None
    assert str(MIN_ATTEMPTS_FOR_TRAIT) in obs.abstain_reason


def test_without_a_control_it_cannot_tell_skill_from_a_standing_yes():
    items, attempts = _clean_set(n_real=5, n_controls=0)
    obs = observation_from_attempts(ROW, "recognises_pattern", items, attempts)
    assert obs.supported is None
    assert "control" in obs.abstain_reason


def test_a_false_positive_on_a_control_withholds_support():
    items, attempts = _clean_set(n_real=4, n_controls=1, control_right=False)
    obs = observation_from_attempts(ROW, "recognises_pattern", items, attempts)
    assert obs.false_positives == 1
    assert obs.supported is False


def test_all_real_right_and_the_control_held_is_supported():
    items, attempts = _clean_set(n_real=4, n_controls=1)
    obs = observation_from_attempts(ROW, "recognises_pattern", items, attempts)
    assert obs.supported is True
    assert obs.correct == 4
    assert obs.n_controls == 1
    assert obs.false_positives == 0


def test_hinted_answers_do_not_reach_the_minimum():
    """Four solves, every one after a hint, is not four clean answers."""
    items, attempts = _clean_set(n_real=4, n_controls=1)
    attempts = [ProbeAttempt(item_id=a.item_id, user_id=a.user_id,
                             answer=a.answer, answered_none=a.answered_none,
                             hint_shown=True) for a in attempts]
    obs = observation_from_attempts(ROW, "recognises_pattern", items, attempts)
    assert obs.supported is None
    assert obs.n_clean == 0


# --------------------------------------------------------------------
# rule 3: an imposed clock
# --------------------------------------------------------------------

def test_an_imposed_timer_bars_a_claim_about_voluntary_haste():
    """Mohit's rule, and the pack's: if we rushed him, the hurry is ours."""
    items, attempts = _clean_set(n_real=4, n_controls=1)
    items = {k: ProbeItem(item_id=v.item_id, row_ids=v.row_ids, task=v.task,
                          fen=v.fen, accept=v.accept,
                          truth_source=v.truth_source,
                          control_kind=v.control_kind,
                          answer_is_none=v.answer_is_none,
                          imposed_time_s=5.0)
             for k, v in items.items()}
    obs = observation_from_attempts(ROW, "voluntary_haste", items, attempts)
    assert obs.supported is None
    assert "our timer" in obs.abstain_reason


def test_at_free_pace_the_haste_claim_is_reachable():
    """The bar must not be a blanket ban, or it is dead code -- which is
    exactly how it was first written."""
    items, attempts = _clean_set(n_real=4, n_controls=1)
    assert all(i.imposed_time_s is None for i in items.values())
    obs = observation_from_attempts(ROW, "voluntary_haste", items, attempts)
    assert obs.supported is True
    assert obs.abstain_reason == ""


def test_every_barred_claim_is_also_an_allowed_claim():
    """Otherwise the earlier gate rejects it first and the bar never runs."""
    assert CLAIMS_BARRED_UNDER_IMPOSED_TIME <= EXERCISE_ONLY_CLAIMS


# --------------------------------------------------------------------
# rule 4: confidence before feedback
# --------------------------------------------------------------------

def test_confidence_recorded_after_feedback_cannot_support_calibration():
    items, attempts = _clean_set(n_real=4, n_controls=1)
    attempts = [ProbeAttempt(item_id=a.item_id, user_id=a.user_id,
                             answer=a.answer, answered_none=a.answered_none,
                             confidence=0.9,
                             confidence_before_feedback=False)
                for a in attempts]
    obs = observation_from_attempts(ROW, "calibrated_confidence", items, attempts)
    assert obs.supported is None
    assert "before feedback" in obs.abstain_reason


def test_confidence_with_no_number_at_all_abstains():
    items, attempts = _clean_set(n_real=4, n_controls=1)
    obs = observation_from_attempts(ROW, "calibrated_confidence", items, attempts)
    assert obs.supported is None


def test_confidence_captured_before_feedback_is_usable():
    items, attempts = _clean_set(n_real=4, n_controls=1)
    attempts = [ProbeAttempt(item_id=a.item_id, user_id=a.user_id,
                             answer=a.answer, answered_none=a.answered_none,
                             confidence=0.9,
                             confidence_before_feedback=True)
                for a in attempts]
    obs = observation_from_attempts(ROW, "calibrated_confidence", items, attempts)
    assert obs.supported is True


# --------------------------------------------------------------------
# rule 1: never one number
# --------------------------------------------------------------------

def test_exercise_and_game_evidence_cannot_be_merged():
    with pytest.raises(NotImplementedError, match="side by side"):
        merge_with_game_evidence({"probe": 0.8}, {"game": 0.36})


def test_the_evidence_mode_cannot_be_set_to_game():
    """Not a parameter, by construction."""
    items, attempts = _clean_set()
    obs = observation_from_attempts(ROW, "recognises_pattern", items, attempts)
    assert obs.evidence_mode == "EXERCISE"
    assert obs.may_claim_real_behaviour is False
    assert obs.as_payload()["may_claim_real_behaviour"] is False
    with pytest.raises(TypeError):
        type(obs)(row_id="x", claim="recognises_pattern",
                  evidence_mode="GAME")                    # type: ignore


def test_the_payload_carries_its_own_denominator():
    """So no aggregator downstream can widen it to every decision."""
    items, attempts = _clean_set()
    obs = observation_from_attempts(ROW, "recognises_pattern", items, attempts)
    assert obs.as_payload()["eligible_denominator"] \
        == "answered_clean_probe_items"


# --------------------------------------------------------------------
# attempts for other rows must not leak in
# --------------------------------------------------------------------

def test_an_item_serving_another_row_is_ignored():
    items, attempts = _clean_set(n_real=4, n_controls=1)
    other = _item("x1", row_ids=("CG-99-99",))
    items[other.item_id] = other
    attempts.append(_attempt("x1", answer="Nb4"))
    obs = observation_from_attempts(ROW, "recognises_pattern", items, attempts)
    assert obs.n_clean == 5          # the four reals plus the one control
    assert obs.supported is True
