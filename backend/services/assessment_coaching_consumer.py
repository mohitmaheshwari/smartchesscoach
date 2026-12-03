"""One consumer that turns assessment evidence into a coaching decision.

The 2026-12-03 ruling: build a minimal reusable evidence-to-intervention
consumer, reuse the existing concept-understanding and coaching
infrastructure, and do NOT create a separate coaching system per
detector. So this is one module that any of the assessment-bound rows
goes through, and it answers the six questions the ruling names:

  demonstrated   what ability has been demonstrated?
  weak           what particular subskill appears weak?
  unknown        what remains unknown?
  investigate    which exercise would investigate the uncertainty?
  intervene      which training intervention addresses the supported
                 weakness?
  measure        how will subsequent improvement be measured?

REUSE, not reinvention. The vocabulary is the one already in
`services/personal_curriculum.py` -- `StudentState`
(new/learning/can_do_with_help/can_do_alone/used_in_games/reliable) and
`EvidenceStatus`
(trustworthy/sparse/stale/conflicting/not_measured). Those map onto the
seven dimensions directly: assisted success is CAN_DO_WITH_HELP,
unassisted success is CAN_DO_ALONE, game transfer is USED_IN_GAMES.
Inventing a parallel set of labels would have been the "separate
coaching system" the ruling forbids.

WHAT IT MAY SAY. While a row's unit is proposed or its thresholds are
provisional -- which is every row but CG-15-12's unit -- the consumer
may offer a diagnostic exercise and may state FACTS about completed
attempts ("you reconstructed two of three positions correctly"). It may
NOT publish a proficiency or mastery claim. `permitted_statements`
enforces that from the row's own contract rather than from a rule
written here, so a contract change cannot be bypassed.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from data.assessment_row_contracts import (
    ALL_DIMENSIONS, Dimension, EvidenceMode, contract_for, mode_supports,
)
from services.micro_assessment import (
    MIN_ANSWERS_FOR_A_CLAIM, MIN_DISTINCT_DAYS_FOR_A_CLAIM, DimensionState,
    Proficiency, observations_for, profile,
)

#: The dimensions a coach acts on first, in order. A player who cannot
#: do it alone is not helped by being asked about game transfer, and a
#: player who can is not helped by another prompted drill.
LADDER: Tuple[str, ...] = (
    Dimension.PROMPTED_RECOGNITION,
    Dimension.INDEPENDENT_RECOGNITION,
    Dimension.EXECUTION,
    Dimension.REASONING_RECOGNITION,
    Dimension.CONCEPT_DISCRIMINATION,
    Dimension.DELAYED_RETENTION,
    Dimension.REAL_GAME_TRANSFER,
)

#: Dimension state -> the existing StudentState vocabulary.
_STUDENT_STATE = {
    (Dimension.PROMPTED_RECOGNITION, Proficiency.EVIDENCED):
        "can_do_with_help",
    (Dimension.INDEPENDENT_RECOGNITION, Proficiency.EVIDENCED):
        "can_do_alone",
    (Dimension.EXECUTION, Proficiency.EVIDENCED): "can_do_alone",
    (Dimension.REAL_GAME_TRANSFER, Proficiency.EVIDENCED): "used_in_games",
}


@dataclass(frozen=True)
class CoachingDecision:
    """What the coach may do about one concept for one player."""

    detector_id: str
    user_id: str
    student_state: str              # from StudentState
    evidence_status: str            # from EvidenceStatus
    demonstrated: List[str] = field(default_factory=list)
    weak: List[str] = field(default_factory=list)
    unknown: List[str] = field(default_factory=list)
    investigate: Optional[str] = None
    intervene: Optional[str] = None
    measure: Optional[str] = None
    permitted_statements: List[str] = field(default_factory=list)
    withheld_claims: List[str] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)

    @property
    def may_publish_proficiency(self) -> bool:
        return not self.withheld_claims


def _evidence_status(states: Mapping[str, DimensionState],
                     total_observations: int) -> str:
    """Reuses EvidenceStatus rather than inventing a parallel set."""
    if total_observations == 0:
        return "not_measured"
    kinds = {s.state for s in states.values()}
    if Proficiency.DECLINING in kinds:
        return "conflicting"
    if Proficiency.EVIDENCED in kinds and Proficiency.CONTRADICTED in kinds:
        return "conflicting"
    if total_observations < MIN_ANSWERS_FOR_A_CLAIM:
        return "sparse"
    days = max((s.distinct_days for s in states.values()), default=0)
    if days < MIN_DISTINCT_DAYS_FOR_A_CLAIM:
        return "sparse"
    return "trustworthy"


def _student_state(states: Mapping[str, DimensionState]) -> str:
    """The highest rung the evidence actually supports."""
    best = "new"
    order = ("new", "learning", "can_do_with_help", "can_do_alone",
             "used_in_games")
    for dim in LADDER:
        st = states.get(dim)
        if st is None:
            continue
        if st.state == Proficiency.EVIDENCED:
            mapped = _STUDENT_STATE.get((dim, Proficiency.EVIDENCED))
            if mapped and order.index(mapped) > order.index(best):
                best = mapped
        elif st.state in (Proficiency.EMERGING, Proficiency.DECLINING):
            if order.index("learning") > order.index(best):
                best = "learning"
    return best


def _investigation_for(detector_id: str, unknown: Sequence[str],
                       weak: Sequence[str]) -> Optional[str]:
    """Which exercise would reduce the uncertainty that matters most.

    The first unknown rung ON THE LADDER, not an arbitrary one: asking
    about game transfer before the player can do it alone measures
    nothing useful and spends his minute.
    """
    for dim in LADDER:
        if dim in unknown:
            mode = (EvidenceMode.TRANSFER
                    if dim == Dimension.REAL_GAME_TRANSFER
                    else EvidenceMode.DIAGNOSTIC_REPLAY
                    if dim == Dimension.PROMPTED_RECOGNITION
                    else EvidenceMode.INDEPENDENT)
            return ("one %s task in %s mode, to find out whether he can "
                    "do this %s" % (detector_id, mode,
                                    dim.replace("_", " ")))
    if weak:
        return ("one more %s task on %s, to tell a bad day from a real "
                "gap" % (detector_id, weak[0].replace("_", " ")))
    return None


def _intervention_for(detector_id: str, weak: Sequence[str],
                      status: str) -> Optional[str]:
    """Training only for a weakness the evidence actually supports."""
    if status in ("not_measured", "sparse"):
        return None                 # nothing is supported yet
    if not weak:
        return None
    dim = weak[0]
    if dim in (Dimension.PROMPTED_RECOGNITION,
               Dimension.INDEPENDENT_RECOGNITION):
        return ("teach the pattern first, then re-ask it unprompted: he "
                "does not yet find it on his own")
    if dim == Dimension.EXECUTION:
        return ("he recognises it and misplays it, so drill the execution "
                "rather than the idea")
    if dim == Dimension.DELAYED_RETENTION:
        return "space the practice: he has it and then loses it"
    if dim == Dimension.CONCEPT_DISCRIMINATION:
        return ("contrast it against the pattern he confuses it with, in "
                "the same sitting")
    if dim == Dimension.REAL_GAME_TRANSFER:
        return ("he can do it in an exercise and not in a game: put it in "
                "front of him during play, not in another drill")
    return None


def decide(detector_id: str, user_id: str,
           sessions: Sequence[Mapping[str, Any]]) -> CoachingDecision:
    """The one entry point. Every assessment-bound row goes through it."""
    states = profile(detector_id, user_id, sessions)
    obs = observations_for(detector_id, sessions)
    contract = contract_for(detector_id)

    demonstrated = [d for d in LADDER
                    if states[d].state == Proficiency.EVIDENCED]
    weak = [d for d in LADDER
            if states[d].state in (Proficiency.CONTRADICTED,
                                   Proficiency.DECLINING)]
    unknown = [d for d in LADDER
               if states[d].state == Proficiency.UNEVIDENCED]
    emerging = [d for d in LADDER
                if states[d].state == Proficiency.EMERGING]

    status = _evidence_status(states, len(obs))
    student = _student_state(states)

    notes: List[str] = []
    if emerging:
        notes.append(
            "positive but below the floor on: %s. Acting is fine; claiming "
            "is not." % ", ".join(d.replace("_", " ") for d in emerging))

    # ---- what may be SAID ------------------------------------------
    permitted: List[str] = []
    withheld: List[str] = []
    correct = sum(1 for o in obs if o.get("correct"))
    if obs:
        # A fact about completed attempts is always allowed: it is a
        # record of what happened, not a claim about ability.
        permitted.append(
            "factual: %d of %d completed tasks were answered correctly"
            % (correct, len(obs)))
    if contract is None:
        withheld.append(
            "%s has no per-row contract, so no claim may be made from this "
            "evidence at all" % detector_id)
    else:
        if contract.unit_status != "confirmed":
            withheld.append(
                "the eligible unit for %s is still a proposal, so no rate "
                "may be shown" % detector_id)
        if contract.threshold_status != "provisional":
            permitted.append("proficiency may be stated against a "
                             "calibrated threshold")
        else:
            withheld.append(
                "thresholds for %s are provisional, so no proficiency or "
                "mastery claim may be published" % detector_id)
        permitted.append("a diagnostic exercise may be offered")
    if status in ("not_measured", "sparse"):
        withheld.append("evidence is %s; nothing about ability may be "
                        "stated" % status)

    return CoachingDecision(
        detector_id=detector_id, user_id=user_id, student_state=student,
        evidence_status=status,
        demonstrated=list(demonstrated), weak=list(weak),
        unknown=list(unknown),
        investigate=_investigation_for(detector_id, unknown, weak or emerging),
        intervene=_intervention_for(detector_id, weak, status),
        measure=(contract.denominator if contract else None),
        permitted_statements=permitted, withheld_claims=withheld,
        notes=notes)


def decide_many(detector_ids: Sequence[str], user_id: str,
                sessions: Sequence[Mapping[str, Any]]
                ) -> Dict[str, CoachingDecision]:
    """Several rows at once, through the same consumer.

    Here so a caller cannot be tempted to write its own loop with its
    own rules, which is how one coaching system per detector begins.
    """
    return {d: decide(d, user_id, sessions) for d in detector_ids}


def next_action(decisions: Mapping[str, CoachingDecision]) -> Optional[str]:
    """The single thing worth doing next, across every row considered.

    A supported weakness beats an unknown: fixing something we know is
    wrong is worth more than finding out one more thing. Within each,
    ladder order decides, so the earliest rung comes first.
    """
    for d in decisions.values():
        if d.weak and d.intervene:
            return d.intervene
    for dim in LADDER:
        for d in decisions.values():
            if dim in d.unknown and d.investigate:
                return d.investigate
    return None
