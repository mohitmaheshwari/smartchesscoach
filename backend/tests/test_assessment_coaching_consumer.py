"""One consumer turns evidence into a coaching decision, and withholds claims.

The 2026-12-03 ruling: a minimal reusable evidence-to-intervention
consumer that reuses existing concept-understanding infrastructure, with
no separate coaching system per detector, and which may offer diagnostic
exercises and state facts about completed attempts while evidence is
provisional -- but may not publish proficiency or mastery claims.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from data.assessment_row_contracts import (                       # noqa: E402
    Dimension, EvidenceMode, contract_for,
)
from services.assessment_coaching_consumer import (               # noqa: E402
    LADDER, CoachingDecision, decide, decide_many, next_action,
)
from services.micro_assessment import LESSON_TYPE                 # noqa: E402

ROW = "CG-15-12"


def _answer(day, result="correct", ids=(ROW,),
            mode=EvidenceMode.INDEPENDENT, key=None):
    return {"event_type": "answer_submitted", "canonical_ids": list(ids),
            "result": result, "evidence_eligible": True, "mode": mode,
            "occurred_at": day + "T10:00:00+00:00",
            "shared_with": list(ids),
            "evidence_key": key or "%s:%s:%s" % (day, result, ids[0])}


def _session(events):
    return {"lesson_type": LESSON_TYPE, "events": events}


def _offered(ids=(ROW,)):
    return {"event_type": "item_offered", "canonical_ids": list(ids)}


# ------------------------------------------- reuse, not a parallel system
def test_the_state_vocabulary_is_the_one_that_already_exists():
    """Inventing new labels would be the separate system the ruling forbids."""
    from services.personal_curriculum import EvidenceStatus, StudentState

    d = decide(ROW, "u1", [])
    assert d.student_state in {s.value for s in StudentState}
    assert d.evidence_status in {s.value for s in EvidenceStatus}

    evs = [_offered(), _answer("2026-12-01"), _answer("2026-12-02")]
    d2 = decide(ROW, "u1", [_session(evs)])
    assert d2.student_state in {s.value for s in StudentState}
    assert d2.evidence_status in {s.value for s in EvidenceStatus}


def test_many_rows_go_through_the_same_consumer():
    out = decide_many([ROW, "CG-23-08", "CG-23-04"], "u1", [])
    assert set(out) == {ROW, "CG-23-08", "CG-23-04"}
    assert all(isinstance(v, CoachingDecision) for v in out.values())


# ------------------------------------------------ the six questions
def test_with_no_evidence_nothing_is_demonstrated_and_everything_is_unknown():
    d = decide(ROW, "u1", [])
    assert d.evidence_status == "not_measured"
    assert d.student_state == "new"
    assert d.demonstrated == []
    assert set(d.unknown) == set(LADDER)
    # It still knows what to ask next.
    assert d.investigate and "CG-15-12" in d.investigate
    # And nothing is supported, so no intervention is proposed.
    assert d.intervene is None


def test_the_investigation_follows_the_ladder_not_an_arbitrary_gap():
    """Asking about game transfer before he can do it alone wastes his minute."""
    d = decide(ROW, "u1", [])
    assert Dimension.PROMPTED_RECOGNITION in d.unknown
    assert "prompted recognition" in d.investigate


def _many(result="correct", days=None, mode=EvidenceMode.INDEPENDENT):
    """Enough observations to reach the row's own floor.

    CG-15-12 requires six. Two is a different threshold for a different
    purpose, which the next test pins down.
    """
    n = contract_for(ROW).min_observations
    days = days or ["2026-12-%02d" % (d + 1) for d in range(n)]
    return [_offered()] + [
        _answer(days[i % len(days)], result=result, mode=mode,
                key="k%d" % i)
        for i in range(n)]


def test_two_tiers_the_floor_to_act_is_not_the_floor_to_claim():
    """Two unaided correct answers on two days is initial positive
    evidence -- a floor for the coach to ACT on -- and is NOT enough for
    the dimension to be called evidenced. The row's own contract sets
    the second floor, and for CG-15-12 that is six observations.
    """
    from services.micro_assessment import initial_positive_evidence

    two = [_offered(), _answer("2026-12-01"), _answer("2026-12-02")]
    sessions = [_session(two)]
    assert initial_positive_evidence(ROW, sessions) is True

    d = decide(ROW, "u1", sessions)
    assert Dimension.INDEPENDENT_RECOGNITION not in d.demonstrated
    assert d.student_state == "learning"
    # It may still be acted on: an exercise is offered and a fact stated.
    assert d.investigate
    assert any("diagnostic exercise" in s for s in d.permitted_statements)


def test_reaching_the_rows_own_floor_reads_as_can_do_alone():
    d = decide(ROW, "u1", [_session(_many())])
    assert Dimension.INDEPENDENT_RECOGNITION in d.demonstrated
    assert d.student_state == "can_do_alone"
    assert d.evidence_status == "trustworthy"


def test_replay_evidence_alone_never_reads_as_can_do_alone():
    evs = [_offered(),
           _answer("2026-12-01", mode=EvidenceMode.DIAGNOSTIC_REPLAY),
           _answer("2026-12-02", mode=EvidenceMode.DIAGNOSTIC_REPLAY)]
    d = decide(ROW, "u1", [_session(evs)])
    assert Dimension.INDEPENDENT_RECOGNITION not in d.demonstrated
    assert Dimension.INDEPENDENT_RECOGNITION in d.unknown
    assert d.student_state in ("can_do_with_help", "learning")
    # So the next step is to ask it unprompted.
    assert "independent recognition" in (d.investigate or "")


def test_a_contradicted_dimension_produces_a_matching_intervention():
    d = decide(ROW, "u1", [_session(_many(result="wrong"))])
    assert Dimension.INDEPENDENT_RECOGNITION in d.weak
    assert d.intervene and "on his own" in d.intervene


def test_the_measure_comes_from_the_rows_own_denominator():
    d = decide(ROW, "u1", [])
    contract = contract_for(ROW)
    assert contract is not None
    assert d.measure == contract.denominator
    assert "ANSWERED" in d.measure


# ------------------------------------------------ what may be said
def test_a_fact_about_completed_attempts_is_always_allowed():
    evs = [_offered(), _answer("2026-12-01"),
           _answer("2026-12-02", result="wrong")]
    d = decide(ROW, "u1", [_session(evs)])
    facts = [s for s in d.permitted_statements if s.startswith("factual:")]
    assert facts, d.permitted_statements
    assert "1 of 2" in facts[0]


def test_a_proficiency_claim_is_withheld_while_thresholds_are_provisional():
    """Even when the evidence is trustworthy and the unit is confirmed."""
    evs = [_offered(), _answer("2026-12-01"), _answer("2026-12-02")]
    d = decide(ROW, "u1", [_session(evs)])
    assert d.evidence_status == "trustworthy"
    assert contract_for(ROW).unit_status == "confirmed"
    assert d.withheld_claims, "a provisional threshold must withhold a claim"
    assert any("provisional" in w for w in d.withheld_claims)
    assert not d.may_publish_proficiency


def test_a_diagnostic_exercise_is_permitted_even_on_provisional_evidence():
    d = decide(ROW, "u1", [_session([_offered(), _answer("2026-12-01")])])
    assert any("diagnostic exercise" in s for s in d.permitted_statements)


#: A catalogue row that genuinely has no per-row contract. CG-15-01
#: used to serve here and now HAS one, which is why this is looked up
#: rather than written down.
def _row_without_a_contract():
    from data.assessment_row_contracts import BY_ID
    from data.detector_requirements import REQUIREMENTS
    for r in REQUIREMENTS:
        if r.detector_id not in BY_ID:
            return r.detector_id
    raise AssertionError("every row now has a contract; update this test")


def test_a_row_with_no_contract_may_say_nothing_about_ability():
    row = _row_without_a_contract()
    d = decide(row, "u1", [])
    assert contract_for(row) is None
    assert any("no per-row contract" in w for w in d.withheld_claims)
    assert not d.may_publish_proficiency
    assert d.measure is None


def test_sparse_evidence_withholds_any_ability_statement():
    d = decide(ROW, "u1", [_session([_offered(), _answer("2026-12-01")])])
    assert d.evidence_status == "sparse"
    assert any("sparse" in w for w in d.withheld_claims)


def test_emerging_evidence_is_noted_as_actionable_but_not_claimable():
    d = decide(ROW, "u1", [_session([_offered(), _answer("2026-12-01")])])
    assert d.notes
    assert "Acting is fine; claiming is not." in " ".join(d.notes)


# ------------------------------------------------ choosing one next action
def test_a_supported_weakness_beats_an_unknown():
    """Fixing something known wrong is worth more than learning one more fact."""
    decisions = decide_many([ROW, "CG-23-08"], "u1",
                            [_session(_many(result="wrong"))])
    action = next_action(decisions)
    assert action
    assert "on his own" in action          # the intervention, not a probe


def test_with_nothing_weak_the_next_action_is_the_first_unknown_rung():
    decisions = decide_many([ROW], "u1", [])
    action = next_action(decisions)
    assert action and "prompted recognition" in action


def test_next_action_is_none_when_there_is_nothing_to_do():
    class Done:
        weak: list = []
        unknown: list = []
        intervene = None
        investigate = None
    assert next_action({"x": Done()}) is None
