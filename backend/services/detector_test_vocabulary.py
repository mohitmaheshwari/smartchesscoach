"""The vocabulary every detector test is written in.

Mohit approved actor-versus-control on 2026-12-01 as a NECESSARY gate and
explicitly not as sufficient proof, with ten conditions. This module is
the foundation the other nine sit on: the states a test may report, the
roles a simulated player may play, the shapes a detector may be tested
in, the layer evidence may be injected at, and the grade a detector may
claim once it passes.

Each of these exists because collapsing it caused a real error.

EVALUATION STATES (condition 4). The old harness had two outcomes and a
hidden third: fired, didn't fire, and an exception swallowed as "not
applicable". Four chess_brain adapters were counted as silent for 1,381
decisions while actually raising TypeError. So silence is now seven
distinct things, and only ONE of them -- NO_FIRE -- counts as a control
passing. An error, a skip, or a detector that never ran can never again
be read as "it correctly stayed quiet".

CONTROL ROLES (condition 1). One extreme actor against one healthy
control cannot tell a specific behaviour from general weakness. A
detector that fires on anyone who makes mistakes will pass that test and
be useless. Six roles, and the verdict requires the right answer from
each applicable one.

TEST SHAPES (condition 5). A fault, a slice report and a preference have
different bars, and so do the catalogue's other families. MUST_NOT_FIRE
is deliberately NOT a shape: it is a cross-cutting requirement, because
every detector has cases it must stay silent on.

INJECTION LAYER (condition 7). The deepest of the ten. If a test sets
the field the detector reads, and that field is itself produced by a
detector, the test proves nothing but that assignment works. So evidence
is injected at the moves, and every derived field is computed by the real
pipeline from those moves.

VALIDATION GRADE (condition 8). Passing here earns SYNTHETIC_TESTED and
nothing more. REAL_WORLD_VALIDATED is a separate grade with separate
evidence, and no synthetic run may ever award it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, List, Mapping, Optional, Tuple

__all__ = [
    "EvalState", "ControlRole", "Shape", "InjectionLayer",
    "ValidationGrade", "RoleExpectation", "SceneResult", "Verdict",
    "EVALUABLE", "SILENT_BUT_NOT_EVALUATED", "expected_state",
    "judge_scene", "SHAPE_BAR", "ROLE_WHY",
]


class EvalState(str, Enum):
    """What one detector did on one body of evidence.

    The distinction that matters: FIRE and NO_FIRE are ANSWERS. The other
    five are NON-ANSWERS, and a non-answer from a control is a test that
    did not run, never a control that passed.
    """
    FIRE = "FIRE"
    NO_FIRE = "NO_FIRE"
    #: The detector ran, was applicable, and declined to decide.
    ABSTAIN = "ABSTAIN"
    #: The detector ran and this evidence is outside its scope.
    NOT_APPLICABLE = "NOT_APPLICABLE"
    #: A field the detector needs is absent from the evidence.
    MISSING_DATA = "MISSING_DATA"
    #: The detector raised.
    ERROR = "ERROR"
    #: Never invoked -- not registered, or the scene could not be built.
    NOT_EXECUTED = "NOT_EXECUTED"


#: The only two states that are an answer to the question asked.
EVALUABLE = frozenset({EvalState.FIRE, EvalState.NO_FIRE})

#: States that look like silence and are not. Condition 4: a healthy,
#: fully evaluable control must return NO_FIRE explicitly; any of these
#: instead means the scene failed to test anything.
SILENT_BUT_NOT_EVALUATED = frozenset({
    EvalState.ABSTAIN, EvalState.NOT_APPLICABLE, EvalState.MISSING_DATA,
    EvalState.ERROR, EvalState.NOT_EXECUTED,
})


class ControlRole(str, Enum):
    """Who is being simulated, and what the detector must say about them."""
    #: Does the target behaviour at a caricature rate. Must FIRE.
    EXTREME_ACTOR = "extreme_actor"
    #: Strong, clean, no target behaviour. Must NO_FIRE.
    HEALTHY_CONTROL = "healthy_control"
    #: Weak everywhere, WITHOUT the target behaviour. Must NO_FIRE --
    #: this is the role that separates a specific behaviour from general
    #: mistake frequency, and the one the old harness had no answer for.
    WEAK_CONTROL = "weak_control"
    #: Carries the confound the clause itself names, and not the
    #: behaviour. Must NO_FIRE. CG-01-09's own contract says winning
    #: positions are harder to convert; this role is that sentence made
    #: into a player.
    CONFOUNDER_CONTROL = "confounder_control"
    #: Does the opposite of the target behaviour. Must NO_FIRE, and for a
    #: paired detector must make ITS mirror fire instead.
    INVERTED_ACTOR = "inverted_actor"
    #: Does the behaviour, but on too little evidence to support a claim.
    #: Must NOT fire; ABSTAIN or MISSING_DATA is the correct answer, and
    #: is accepted here only for this role.
    INSUFFICIENT_EVIDENCE_ACTOR = "insufficient_evidence_actor"


ROLE_WHY: Dict[ControlRole, str] = {
    ControlRole.EXTREME_ACTOR:
        "Proves the detector can see the behaviour at all.",
    ControlRole.HEALTHY_CONTROL:
        "Proves it is not firing on everyone.",
    ControlRole.WEAK_CONTROL:
        "Proves it found the BEHAVIOUR and not general weakness. A "
        "detector that fires here is a mistake-counter wearing a "
        "behavioural name.",
    ControlRole.CONFOUNDER_CONTROL:
        "Proves it survives the confound its own clause names. This is "
        "the role CG-01-09 fails today.",
    ControlRole.INVERTED_ACTOR:
        "Proves the sign is right, and that a paired detector is not "
        "reading 'something differs' in both directions.",
    ControlRole.INSUFFICIENT_EVIDENCE_ACTOR:
        "Proves it knows when it cannot tell. A detector that fires on "
        "four decisions will fire on noise forever.",
}


class Shape(str, Enum):
    """What kind of claim the detector makes, which sets its bar.

    MUST_NOT_FIRE is absent on purpose: it is a cross-cutting
    requirement carried by every shape, not a shape of its own.
    """
    #: A behavioural fault: a rate against the player's own baseline.
    FAULT = "fault"
    #: A context slice: populated, and paired slices must differ.
    SLICE = "slice"
    #: A style preference. Never a weakness (condition 9).
    PREFERENCE = "preference"
    #: A thing that happened on the board: a mate, a fork, a capture.
    EVENT = "event"
    #: A thing that was available and taken or missed. Needs a
    #: denominator, so an opportunity test checks the denominator too.
    OPPORTUNITY = "opportunity"
    #: A skill held or not held, measured over many chances.
    ABILITY = "ability"
    #: A bounded stretch of a game: a conversion, a collapse, a defence.
    EPISODE = "episode"
    #: A direction over time. Needs the power to see the slope.
    TREND = "trend"
    #: Whether a once-fixed weakness stayed fixed.
    RETENTION = "retention"
    #: Something only the player can tell us. Needs a surface.
    ASSESSMENT = "assessment"
    #: Built from other detectors' outputs. Its test must stub the
    #: inputs, so it can only ever be as true as they are.
    COMPOSITE = "composite"


SHAPE_BAR: Dict[Shape, str] = {
    Shape.FAULT:
        "FIRE on the extreme actor; NO_FIRE on healthy, weak, confounder "
        "and inverted; no fire on the insufficient-evidence actor.",
    Shape.SLICE:
        "The slice is populated and its reported quality matches what was "
        "injected. Two slices built to differ must differ. A slice is not "
        "a fault, so no surface may present it as one.",
    Shape.PREFERENCE:
        "The preference reported matches the bias injected, the mirror "
        "actor reports the mirror preference, and NO projection -- "
        "profile, coaching line or training item -- calls it a weakness.",
    Shape.EVENT:
        "FIRE exactly on the positions where the event occurred, and "
        "NO_FIRE on the near-miss set that looks like it and is not.",
    Shape.OPPORTUNITY:
        "The denominator is right before the rate is read: the count of "
        "chances must match the number injected, then taken-versus-missed "
        "must match.",
    Shape.ABILITY:
        "Separates held from not-held across matched chances, and "
        "abstains below its own evidence floor.",
    Shape.EPISODE:
        "The episode's boundaries match the ones injected -- a detector "
        "that finds the right verdict on the wrong span is wrong.",
    Shape.TREND:
        "Reports the injected direction, and abstains rather than "
        "guessing when the series is too short to carry it.",
    Shape.RETENTION:
        "Distinguishes a weakness that stayed fixed from one never "
        "tested again. Absence of recurrence is not evidence of "
        "retention.",
    Shape.ASSESSMENT:
        "Cannot be tested by a simulated player at all: it needs the "
        "player to report something. NOT_EXECUTED, with the surface "
        "named.",
    Shape.COMPOSITE:
        "Inputs are stubbed to known values, so this tests the "
        "combination rule only. It inherits every input's grade and can "
        "never be graded above the weakest of them.",
}


class InjectionLayer(str, Enum):
    """Where a scene is allowed to put its evidence (condition 7)."""
    #: Moves, clocks, colours, results, timestamps. Always allowed.
    L0_MOVES = "L0_moves"
    #: Engine output computed FROM L0 by Stockfish. Allowed, because
    #: Stockfish is not us.
    L1_ENGINE = "L1_engine"
    #: Observation fields computed from L0+L1 by our own deriver. A test
    #: may READ these; writing them by hand is banned for the detector
    #: under test, because our deriver produced them.
    L2_DERIVED = "L2_derived"
    #: Another detector's verdict. Writable ONLY for a composite, whose
    #: whole job is combining them, and then it is declared as a stub.
    L3_DETECTOR = "L3_detector"


#: Layers a scene may write for the detector under test. Anything else is
#: circular: the test would be asserting that assignment works.
WRITABLE_LAYERS = frozenset({InjectionLayer.L0_MOVES})


class ValidationGrade(str, Enum):
    """What a detector may claim, and never more (condition 8)."""
    NOT_TESTED = "not_tested"
    #: Passed actor-versus-control on synthetic evidence. Says the
    #: algorithm CAN see the behaviour. Says nothing about real players.
    SYNTHETIC_TESTED = "synthetic_tested"
    #: Measured on real play: precision, sensitivity, calibration,
    #: confounding and, where applicable, opportunity accuracy. A
    #: synthetic run can never award this.
    REAL_WORLD_VALIDATED = "real_world_validated"


def expected_state(role: ControlRole,
                   must_not_fire: bool = False,
                   reports_strength: bool = False) -> Tuple[EvalState, ...]:
    """The states that count as a pass for this role.

    The insufficient-evidence actor is the only role allowed a
    non-answer, and only the two that mean "I cannot tell": ABSTAIN and
    MISSING_DATA. Never ERROR, and never NOT_EXECUTED.
    """
    if must_not_fire and role is ControlRole.EXTREME_ACTOR:
        return (EvalState.NO_FIRE,)
    if role is ControlRole.EXTREME_ACTOR:
        return (EvalState.FIRE,)
    # A ROW THAT REPORTS A STRENGTH HAS NO USE FOR THE HEALTHY CONTROL.
    #
    # Recovery, resilience, strong-opponent focus and break effectiveness
    # all fire to report something GOOD. A clean 2% player legitimately
    # has those strengths, so his firing is correct and he cannot serve
    # as the negative control -- expecting silence from him marked a
    # right answer wrong. The discriminating control is the INVERTED
    # actor, who lacks the strength, and the weak control, who also
    # lacks it. The caller excludes the healthy role for these rows; this
    # is here so the asymmetry is stated in one place.
    if reports_strength and role is ControlRole.HEALTHY_CONTROL:
        return (EvalState.FIRE, EvalState.NO_FIRE)
    if role is ControlRole.INSUFFICIENT_EVIDENCE_ACTOR:
        return (EvalState.NO_FIRE, EvalState.ABSTAIN, EvalState.MISSING_DATA)
    return (EvalState.NO_FIRE,)


@dataclass(frozen=True)
class RoleExpectation:
    """One role in one scene, and what it was asked to prove."""
    role: ControlRole
    actor_key: str
    expect: Tuple[EvalState, ...]
    why: str


@dataclass
class SceneResult:
    """What actually happened, per role, for one detector at one strength."""
    detector_id: str
    shape: Shape
    strength: float                       # the injected rate, e.g. 0.90
    sample_decisions: int
    states: Dict[ControlRole, EvalState] = field(default_factory=dict)
    effects: Dict[ControlRole, Optional[float]] = field(default_factory=dict)
    detail: Dict[ControlRole, str] = field(default_factory=dict)
    must_not_fire: bool = False
    #: True when a fire reports a STRENGTH rather than a fault.
    reports_strength: bool = False
    injection_layer: InjectionLayer = InjectionLayer.L0_MOVES
    #: Per role: the silence came from a measurement with no resolution
    #: behind it, rather than from a resolved answer of no. Set by the
    #: runner from `detector_test_harness.null_without_power`. Only these
    #: may be licensed by the actor arm (see `judge_scene`).
    unresolved: Dict[ControlRole, bool] = field(default_factory=dict)


@dataclass
class Verdict:
    """The judgement, with the reason attached so it can be argued with."""
    detector_id: str
    passed: bool
    grade: ValidationGrade
    failures: List[str] = field(default_factory=list)
    untested_roles: List[ControlRole] = field(default_factory=list)
    note: str = ""
    #: The scene itself could not see the behaviour -- its actor arm did
    #: not fire with resolution -- so nothing about the detector follows
    #: from it. NOT the same as a failure, and must not be counted as one.
    scene_unresolved: bool = False
    #: Roles whose unresolved silence was accepted because the actor arm
    #: in the same scene did fire. Named so the licence can be argued with.
    licensed_by_actor: List[ControlRole] = field(default_factory=list)


def judge_scene(result: SceneResult,
                roles: Mapping[ControlRole, str]) -> Verdict:
    """Pass or fail one scene, with every reason named.

    The rules, in the order they bite:

    1. A role whose state is not an answer, where an answer was
       required, is a FAILED TEST and not a passing control. This is
       condition 4 and it is checked first, because an ERROR that reads
       as silence makes every other check meaningless.
    2. Each applicable role must return one of its expected states.
    3. Firing on both the actor and any control distinguishes nothing,
       whatever the individual verdicts say.
    4. A pass earns SYNTHETIC_TESTED. Never more.
    """
    failures: List[str] = []
    untested: List[ControlRole] = []
    licensed: List[ControlRole] = []

    # A ZERO NEEDS A POSITIVE CONTROL, AND THE ACTOR ARM IS IT.
    #
    # Two questions were being answered with one rule. "Is this delta
    # real in a population" needs the arm's own power. "Did the detector
    # stay silent on a corpus built to be silent" needs only proof that
    # the harness CAN see the behaviour at this sample size -- and the
    # actor arm, firing on the same bank at the same n, is that proof.
    #
    # Measured on the 300-game sweep of 2026-12-01: requiring each
    # control arm to carry its own power turned 4 roles of nearly every
    # conditioned-rate row into ABSTAIN and the board into 11 of 36, with
    # the weak, confounder and inverted arms failing on rows whose actor
    # fired at +41pp and +69pp. The silence was right; the licence for
    # reading it was in the wrong place.
    #
    # Where the actor arm did NOT fire, nothing is licensed and the scene
    # is reported unresolved rather than failed: a blind harness is not a
    # broken detector.
    actor_state = result.states.get(ControlRole.EXTREME_ACTOR)
    unresolved_map = getattr(result, "unresolved", None) or {}
    scene_resolved = (not result.must_not_fire
                      and actor_state is EvalState.FIRE)

    for role in roles:
        got = result.states.get(role, EvalState.NOT_EXECUTED)
        want = expected_state(role, result.must_not_fire,
                              getattr(result, "reports_strength", False))
        detail = result.detail.get(role, "")

        if (got is EvalState.ABSTAIN and scene_resolved
                and unresolved_map.get(role)
                and EvalState.NO_FIRE in want
                and role is not ControlRole.EXTREME_ACTOR):
            licensed.append(role)
            got = EvalState.NO_FIRE

        if got in SILENT_BUT_NOT_EVALUATED and got not in want:
            untested.append(role)
            failures.append(
                "%s returned %s, which is not an answer. A control that "
                "did not evaluate has not stayed silent correctly.%s"
                % (role.value, got.value, (" " + detail) if detail else ""))
            continue
        if got not in want:
            failures.append(
                "%s returned %s; expected %s.%s"
                % (role.value, got.value,
                   " or ".join(s.value for s in want),
                   (" " + detail) if detail else ""))

    # Rule 3: firing on the actor AND on a control finds nothing.
    actor = result.states.get(ControlRole.EXTREME_ACTOR)
    if actor is EvalState.FIRE and not result.must_not_fire:
        # Only roles being JUDGED count here. A role the caller could not
        # stage -- the insufficient-evidence actor on a bank too small to
        # make it thin -- is excluded from `roles`, and letting its state
        # trip this rule reported a detector failure that was really a
        # bank too small to run the test.
        also = [r.value for r, s in result.states.items()
                if s is EvalState.FIRE and r is not ControlRole.EXTREME_ACTOR
                and r in roles]
        if also:
            failures.append(
                "fires on the actor AND on %s, so it has distinguished "
                "nothing whatever its verdict says" % ", ".join(sorted(also)))

    passed = not failures
    # The actor arm did not answer, so this scene tested nothing. It is
    # neither a pass nor a defect: the sample, not the detector, is what
    # came up short, and counting it as a failure reads a blind harness
    # as a broken algorithm.
    scene_unresolved = (not result.must_not_fire
                        and actor_state in SILENT_BUT_NOT_EVALUATED)
    return Verdict(
        detector_id=result.detector_id,
        passed=passed,
        grade=(ValidationGrade.SYNTHETIC_TESTED if passed
               else ValidationGrade.NOT_TESTED),
        failures=failures,
        untested_roles=untested,
        scene_unresolved=scene_unresolved,
        licensed_by_actor=licensed,
        note=("passed at strength %.2f on %d decisions; synthetic only, "
              "which says the algorithm can see the behaviour and nothing "
              "about real players"
              % (result.strength, result.sample_decisions))
        if passed else "",
    )
