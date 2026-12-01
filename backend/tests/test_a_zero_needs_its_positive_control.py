"""A control's silence is read against the actor arm, not against itself.

Found on the 300-game sweep of 2026-12-01. Requiring every control arm
to carry its own statistical power turned the weak, confounder and
inverted arms of nearly every conditioned-rate row into ABSTAIN, and the
board read 11 of 36 -- including rows whose actor arm fired at +41pp and
+69pp. The silence was correct; what was wrong was where the licence to
read it came from.

Two questions were being answered by one rule:

  "Is this delta real in a population?" needs that arm's own power.
  "Did the detector stay silent on a corpus built to be silent?" needs
  only proof that the harness can see the behaviour at this sample size
  -- and the actor arm, on the same bank at the same n, is that proof.

Where the actor arm itself did not answer, nothing is licensed and the
scene is reported BLIND rather than failed: a sample that could not test
the row is not a row that failed.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.detector_test_vocabulary import (                  # noqa: E402
    ControlRole, EvalState, SceneResult, Shape, judge_scene)

ROLES = {r: "" for r in (
    ControlRole.EXTREME_ACTOR, ControlRole.HEALTHY_CONTROL,
    ControlRole.WEAK_CONTROL, ControlRole.CONFOUNDER_CONTROL,
    ControlRole.INVERTED_ACTOR)}

UNPOWERED = "measured null with no power: mde=5.8 against a 2.0 margin"


def _scene(**states):
    """CG-04-06's actual shape on the 300-game sweep."""
    res = SceneResult(detector_id="CG-04-06", shape=Shape.FAULT,
                      strength=0.90, sample_decisions=9000)
    for role, (st, unresolved) in states.items():
        r = ControlRole(role)
        res.states[r] = st
        res.unresolved[r] = unresolved
        res.detail[r] = UNPOWERED if unresolved else ""
    return res


def test_the_actor_arm_licenses_an_unresolved_control_silence():
    v = judge_scene(_scene(
        extreme_actor=(EvalState.FIRE, False),
        healthy_control=(EvalState.NO_FIRE, False),
        weak_control=(EvalState.ABSTAIN, True),
        confounder_control=(EvalState.ABSTAIN, True),
        inverted_actor=(EvalState.ABSTAIN, True)), ROLES)
    assert v.passed, v.failures
    assert set(v.licensed_by_actor) == {
        ControlRole.WEAK_CONTROL, ControlRole.CONFOUNDER_CONTROL,
        ControlRole.INVERTED_ACTOR}
    assert not v.scene_unresolved


def test_without_a_firing_actor_nothing_is_licensed():
    """CG-02-01's shape: every arm abstained. Licensing the controls here
    would hand a pass to a detector that never evaluated anything."""
    v = judge_scene(_scene(
        extreme_actor=(EvalState.ABSTAIN, True),
        healthy_control=(EvalState.ABSTAIN, True),
        weak_control=(EvalState.ABSTAIN, True),
        confounder_control=(EvalState.ABSTAIN, True),
        inverted_actor=(EvalState.ABSTAIN, True)), ROLES)
    assert not v.passed
    assert v.licensed_by_actor == []


def test_a_scene_whose_actor_never_answered_is_blind_not_failed():
    v = judge_scene(_scene(
        extreme_actor=(EvalState.ABSTAIN, True),
        healthy_control=(EvalState.ABSTAIN, True),
        weak_control=(EvalState.ABSTAIN, True),
        confounder_control=(EvalState.ABSTAIN, True),
        inverted_actor=(EvalState.ABSTAIN, True)), ROLES)
    assert v.scene_unresolved


def test_an_actor_that_answered_no_is_a_real_failure_not_a_blind_scene():
    """NO_FIRE from a caricature actor is an answer, and the wrong one.
    It must never be filed under "the sample could not tell"."""
    v = judge_scene(_scene(
        extreme_actor=(EvalState.NO_FIRE, False),
        healthy_control=(EvalState.NO_FIRE, False),
        weak_control=(EvalState.NO_FIRE, False),
        confounder_control=(EvalState.NO_FIRE, False),
        inverted_actor=(EvalState.NO_FIRE, False)), ROLES)
    assert not v.passed
    assert not v.scene_unresolved


def test_a_resolved_silence_was_never_in_need_of_a_licence():
    v = judge_scene(_scene(
        extreme_actor=(EvalState.FIRE, False),
        healthy_control=(EvalState.NO_FIRE, False),
        weak_control=(EvalState.NO_FIRE, False),
        confounder_control=(EvalState.NO_FIRE, False),
        inverted_actor=(EvalState.NO_FIRE, False)), ROLES)
    assert v.passed
    assert v.licensed_by_actor == []


def test_a_licence_does_not_cover_a_control_that_actually_fired():
    """CG-03-02's shape: the confounder fired. A firing control is an
    answer, and the licence has no business touching it."""
    v = judge_scene(_scene(
        extreme_actor=(EvalState.FIRE, False),
        healthy_control=(EvalState.NO_FIRE, False),
        weak_control=(EvalState.ABSTAIN, True),
        confounder_control=(EvalState.FIRE, False),
        inverted_actor=(EvalState.ABSTAIN, True)), ROLES)
    assert not v.passed
    assert any("distinguished nothing" in f for f in v.failures)


def test_an_error_is_never_licensed_however_well_the_actor_fired():
    """ERROR is not silence. Rescuing it would hide a crash behind a
    passing actor -- the exact thing condition 4 exists to stop."""
    res = _scene(
        extreme_actor=(EvalState.FIRE, False),
        healthy_control=(EvalState.NO_FIRE, False),
        weak_control=(EvalState.ERROR, False),
        confounder_control=(EvalState.ABSTAIN, True),
        inverted_actor=(EvalState.ABSTAIN, True))
    v = judge_scene(res, ROLES)
    assert not v.passed
    assert ControlRole.WEAK_CONTROL in v.untested_roles
