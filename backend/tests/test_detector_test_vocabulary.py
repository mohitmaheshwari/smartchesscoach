"""The judge must fail when it should. A judge that cannot fail is the
same bug as a detector that cannot stay silent, one level up.

Every test here asserts a FAILURE path as well as a pass path, because
the whole value of condition 4 is that an error stops reading as silence.
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.detector_test_vocabulary import (  # noqa: E402
    ControlRole, EvalState, InjectionLayer, SceneResult, Shape,
    ValidationGrade, WRITABLE_LAYERS, expected_state, judge_scene,
    EVALUABLE, SILENT_BUT_NOT_EVALUATED, SHAPE_BAR, ROLE_WHY)

ROLES = {
    ControlRole.EXTREME_ACTOR: "a",
    ControlRole.HEALTHY_CONTROL: "h",
    ControlRole.WEAK_CONTROL: "w",
    ControlRole.CONFOUNDER_CONTROL: "c",
    ControlRole.INVERTED_ACTOR: "i",
    ControlRole.INSUFFICIENT_EVIDENCE_ACTOR: "n",
}


def _scene(**states) -> SceneResult:
    r = SceneResult(detector_id="CG-TEST", shape=Shape.FAULT,
                    strength=0.90, sample_decisions=4000)
    for k, v in states.items():
        r.states[getattr(ControlRole, k.upper())] = v
    return r


def _clean_pass() -> SceneResult:
    return _scene(extreme_actor=EvalState.FIRE,
                  healthy_control=EvalState.NO_FIRE,
                  weak_control=EvalState.NO_FIRE,
                  confounder_control=EvalState.NO_FIRE,
                  inverted_actor=EvalState.NO_FIRE,
                  insufficient_evidence_actor=EvalState.ABSTAIN)


def test_a_clean_scene_passes_and_earns_only_the_synthetic_grade():
    v = judge_scene(_clean_pass(), ROLES)
    assert v.passed, v.failures
    assert v.grade is ValidationGrade.SYNTHETIC_TESTED
    # Condition 8: a synthetic run must never award real-world validation.
    assert v.grade is not ValidationGrade.REAL_WORLD_VALIDATED


def test_an_error_on_a_control_is_a_failed_test_not_a_passing_control():
    """THE failure this condition exists for. Four chess_brain adapters
    raised TypeError for 1,381 decisions and were counted as silent."""
    s = _clean_pass()
    s.states[ControlRole.HEALTHY_CONTROL] = EvalState.ERROR
    v = judge_scene(s, ROLES)
    assert not v.passed
    assert ControlRole.HEALTHY_CONTROL in v.untested_roles
    assert "not an answer" in " ".join(v.failures)


def test_every_non_answer_state_fails_a_control():
    for state in sorted(SILENT_BUT_NOT_EVALUATED, key=lambda s: s.value):
        s = _clean_pass()
        s.states[ControlRole.WEAK_CONTROL] = state
        v = judge_scene(s, ROLES)
        assert not v.passed, "%s was accepted as a passing control" % state
        assert ControlRole.WEAK_CONTROL in v.untested_roles


def test_a_detector_that_never_ran_does_not_pass_by_default():
    s = _clean_pass()
    del s.states[ControlRole.CONFOUNDER_CONTROL]
    v = judge_scene(s, ROLES)
    assert not v.passed
    assert ControlRole.CONFOUNDER_CONTROL in v.untested_roles


def test_firing_on_the_weak_control_fails_because_it_is_a_mistake_counter():
    """Condition 1's whole point: a detector that fires on anyone who
    errs has found mistake frequency, not the behaviour."""
    s = _clean_pass()
    s.states[ControlRole.WEAK_CONTROL] = EvalState.FIRE
    v = judge_scene(s, ROLES)
    assert not v.passed
    assert any("distinguished nothing" in f for f in v.failures)


def test_firing_on_the_confounder_fails_which_is_cg_01_09_today():
    s = _clean_pass()
    s.states[ControlRole.CONFOUNDER_CONTROL] = EvalState.FIRE
    v = judge_scene(s, ROLES)
    assert not v.passed


def test_a_silent_actor_fails_so_broken_cannot_pass_as_underpowered():
    s = _clean_pass()
    s.states[ControlRole.EXTREME_ACTOR] = EvalState.NO_FIRE
    v = judge_scene(s, ROLES)
    assert not v.passed
    assert "extreme_actor" in " ".join(v.failures)


def test_the_insufficient_evidence_actor_may_abstain_but_may_not_error():
    for ok in (EvalState.NO_FIRE, EvalState.ABSTAIN, EvalState.MISSING_DATA):
        s = _clean_pass()
        s.states[ControlRole.INSUFFICIENT_EVIDENCE_ACTOR] = ok
        assert judge_scene(s, ROLES).passed, ok
    for bad in (EvalState.FIRE, EvalState.ERROR, EvalState.NOT_EXECUTED):
        s = _clean_pass()
        s.states[ControlRole.INSUFFICIENT_EVIDENCE_ACTOR] = bad
        assert not judge_scene(s, ROLES).passed, bad


def test_an_inverted_requirement_flips_what_the_actor_must_do():
    """fast_but_accurate moves in under 2 seconds and errs on 2%. A row
    that calls him impulsive is reading the clock, not a fault."""
    s = _clean_pass()
    s.must_not_fire = True
    s.states[ControlRole.EXTREME_ACTOR] = EvalState.FIRE
    assert not judge_scene(s, ROLES).passed
    s.states[ControlRole.EXTREME_ACTOR] = EvalState.NO_FIRE
    assert judge_scene(s, ROLES).passed
    assert expected_state(ControlRole.EXTREME_ACTOR, True) == \
        (EvalState.NO_FIRE,)


def test_only_the_moves_layer_may_be_written_so_validation_is_not_circular():
    """Condition 7. Writing a derived field would assert that assignment
    works, which is not a detector test."""
    assert WRITABLE_LAYERS == frozenset({InjectionLayer.L0_MOVES})
    for banned in (InjectionLayer.L1_ENGINE, InjectionLayer.L2_DERIVED,
                   InjectionLayer.L3_DETECTOR):
        assert banned not in WRITABLE_LAYERS


def test_fire_and_no_fire_are_the_only_answers():
    assert EVALUABLE == frozenset({EvalState.FIRE, EvalState.NO_FIRE})
    assert not (EVALUABLE & SILENT_BUT_NOT_EVALUATED)
    assert len(EVALUABLE) + len(SILENT_BUT_NOT_EVALUATED) == len(EvalState)


def test_every_shape_and_every_role_states_its_bar():
    """A shape or role with no written bar is a silent default, and a
    silent default is how a test starts passing for the wrong reason."""
    for shape in Shape:
        assert SHAPE_BAR.get(shape), "no bar written for %s" % shape
    for role in ControlRole:
        assert ROLE_WHY.get(role), "no reason written for %s" % role


def test_must_not_fire_is_not_a_shape():
    """It is cross-cutting: every shape carries it."""
    assert "must_not_fire" not in {s.value for s in Shape}
