"""The 25 composite profiles: CG-25-01 to CG-25-25.

Mohit's ruling of 2026-11-30 was "build them fully, assume inputs are
correct", so these are built now and their inputs are taken at face
value. What a composite may never do is pretend it has evidence it does
not have, and that is where all the care in this file goes.

THE CATEGORY'S OWN NAME IS THE RULE. "Composite profiles (multi-signal
only)". Every one of the 25 MUST NOT FIRE clauses says some version of
"not from one signal": not from a low rating, not from one reversal, not
from many checks and captures, not from an endgame win rate. So no
composite here can fire on a single input, ever, and a test asserts it
for all 25 rather than trusting 25 hand-written rules to each remember.

GROUPS, NOT A COUNT. Most of these clauses are "X coexists with Y":
training mastery alongside real-game failure, advanced strengths
alongside foundational gaps, advantage creation alongside advantage
loss. A count of two fires cannot express that -- two fires from the
same side would satisfy it -- so a composite declares GROUPS and needs
at least one fire from each. A single-group composite is then just the
simple case with a higher total.

EVIDENCE BEFORE CONCLUSION. A composite skips, with the missing ids
named, unless enough of its inputs actually RAN. An input that errored
counts as not run, because an exception is an absence of evidence and
not a no. Without that rule an unbuilt or broken input would read as a
profile that does not apply, which is how a pipeline gap becomes a clean
bill of health.

WHAT A COMPOSITE'S GRADE CAN BE. It inherits every input's grade and can
never be graded above the weakest of them. A composite built on shadow
inputs is a shadow finding no matter how many of them agree, and the
runtime gate enforces that separately -- these fire as observations.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Tuple

from services.detector_bus import CompositeContext, DetectorSpec, register

__all__ = ["Composite", "COMPOSITES", "composite_for"]


@dataclass(frozen=True)
class Composite:
    """One profile: which verdicts must agree, and what vetoes it."""
    detector_id: str
    name: str
    #: At least `min_per_group` of each group must have fired. Groups are
    #: how "X coexists with Y" is expressed.
    groups: Tuple[Tuple[str, ...], ...]
    #: Total fires required across all groups. Never below 2: the
    #: category is multi-signal only.
    min_total: int = 2
    min_per_group: int = 1
    #: Any of these firing vetoes the profile outright, because the
    #: clause says it is a different player.
    forbids: Tuple[str, ...] = ()
    #: How many inputs must have been EVALUATED before a conclusion is
    #: allowed. Defaults to min_total.
    min_evaluated: Optional[int] = None
    group_names: Tuple[str, ...] = ()
    why: str = ""

    def inputs(self) -> Tuple[str, ...]:
        seen: Dict[str, None] = {}
        for g in self.groups:
            for i in g:
                seen[i] = None
        for i in self.forbids:
            seen[i] = None
        return tuple(seen)

    def evaluate(self, ctx: CompositeContext) -> Optional[Dict[str, Any]]:
        need_eval = (self.min_evaluated if self.min_evaluated is not None
                     else self.min_total)
        considered = [i for g in self.groups for i in g]
        ran = [i for i in considered if ctx.was_evaluated(i)]
        missing = [i for i in considered if not ctx.was_evaluated(i)]

        if len(ran) < need_eval:
            return {"_skipped":
                    "not enough of its inputs ran: %d of %d evaluated, "
                    "need %d. Missing: %s"
                    % (len(ran), len(considered), need_eval,
                       ", ".join(missing[:8]) or "-")}

        vetoed = [i for i in self.forbids if ctx.fired(i)]
        if vetoed:
            return None

        per_group = []
        for g in self.groups:
            hits = [i for i in g if ctx.fired(i)]
            per_group.append(hits)
            if len(hits) < self.min_per_group:
                return None

        total = sum(len(h) for h in per_group)
        if total < max(2, self.min_total):
            return None

        return {
            "signals": [i for h in per_group for i in h],
            "by_group": {
                (self.group_names[n] if n < len(self.group_names)
                 else "group_%d" % (n + 1)): h
                for n, h in enumerate(per_group)},
            "signal_count": total,
            "inputs_evaluated": len(ran),
            "inputs_missing": missing,
            "claim": "a profile assembled from %d independent detectors, "
                     "not a measurement of its own" % total,
            "grade_note": "inherits its inputs' grades and can never be "
                          "graded above the weakest of them",
        }


def _c(*a, **k) -> Composite:
    return Composite(*a, **k)


#: Groups are written so each one is a DIFFERENT kind of evidence. Two
#: fires from the same group never satisfy a two-group composite, which
#: is what "coexists with" means and what a bare count cannot say.
COMPOSITES: Tuple[Composite, ...] = (

    _c("CG-25-01", "Complete beginner detector",
       groups=(("CG-07-02", "CG-07-03", "CG-07-07", "CG-07-08",
                "CG-07-13"),),
       min_total=3, group_names=("foundational gaps",),
       why="Three foundational gaps, not one. Rating is never read, so "
           "the clause's 'not a low rating' holds by construction."),

    _c("CG-25-02", "Knows-but-doesn't-apply",
       groups=(("CG-23-08", "CG-23-01"), ("CG-23-18", "CG-20-15")),
       group_names=("training mastery", "real-game failure"),
       why="Mastery in training AND failure on matched real chances. Two "
           "groups, because two training signals alone are not the "
           "profile."),

    _c("CG-25-03", "Plays-below-potential",
       groups=(("CG-22-06", "CG-22-07"), ("CG-18-14", "CG-21-13")),
       group_names=("skill above rating", "better in some context"),
       why="A measured gap between skill and rating, plus a context "
           "where he already plays better."),

    _c("CG-25-04", "Self-sabotage pattern",
       groups=(("CG-19-01", "CG-19-02", "CG-19-03"),
               ("CG-19-06", "CG-19-07", "CG-19-08", "CG-01-09")),
       group_names=("builds an advantage", "gives it away"),
       why="He must do BOTH. Losing advantages he never built is a "
           "different player, and the clause says describe behaviour, "
           "not intent -- so nothing here claims a motive."),

    _c("CG-25-05", "Memorization-without-understanding",
       groups=(("CG-21-22", "CG-10-01"), ("CG-17-15", "CG-17-01")),
       group_names=("knows the lines", "fails off the lines"),
       why="Good inside the repertoire, lost outside it."),

    _c("CG-25-06", "Primary improvement bottleneck (composite)",
       groups=(("CG-20-15", "CG-20-14"), ("CG-22-08", "CG-22-13"),
               ("CG-23-18", "CG-23-09")),
       min_total=3, min_per_group=1,
       group_names=("recurrence", "impact on rating", "trainability"),
       why="Three different kinds of evidence converging on one "
           "mechanism. The clause forbids 'most frequent tag alone', "
           "which is exactly what a single recurrence group would be."),

    _c("CG-25-07", "Breakthrough readiness",
       groups=(("CG-22-07", "CG-22-10"), ("CG-22-03", "CG-22-01")),
       group_names=("skill rising", "rating lagging"),
       why="Skills approaching the next band while the rating has not "
           "followed. States a belief, never a promised result."),

    _c("CG-25-08", "Careless winner",
       groups=(("CG-19-06", "CG-01-09"), ("CG-01-01", "CG-21-08")),
       group_names=("leaks advantages", "worse when favoured"),
       why="Advantage leakage plus a favourable-context effect."),

    _c("CG-25-09", "Intimidated player",
       groups=(("CG-01-03", "CG-21-07"), ("CG-01-02", "CG-01-06")),
       group_names=("worse against stronger", "passive concessions"),
       forbids=("CG-01-05",),
       why="A quality drop against stronger opponents AND passive "
           "choices. Vetoed by strong-opponent focus, because a player "
           "who plays BETTER against stronger opponents is not "
           "intimidated by them."),

    _c("CG-25-10", "Impatient attacker",
       groups=(("CG-02-06", "CG-02-08"), ("CG-02-07", "CG-02-11")),
       group_names=("attacks before preparing", "forcing moves that cost"),
       forbids=("CG-06-02",),
       why="Premature attacks AND harmful forcing play. Vetoed by "
           "natural defensiveness."),

    _c("CG-25-11", "Reluctant attacker",
       groups=(("CG-16-07", "CG-06-02"), ("CG-01-06", "CG-02-09")),
       group_names=("passive when active play was sound",
                    "concedes rather than presses"),
       forbids=("CG-06-01", "CG-06-15"),
       why="Misses sound active resources. Vetoed by natural "
           "aggressiveness, because the same player cannot be both."),

    _c("CG-25-12", "One-dimensional player",
       groups=(("CG-21-09", "CG-21-10", "CG-21-11", "CG-21-16",
                "CG-21-17"), ("CG-17-13", "CG-17-15")),
       group_names=("competent in one position family",
                    "does not adapt"),
       forbids=("CG-06-16",),
       why="A structure-specific deficit AND a failure to adapt. Vetoed "
           "by style adaptability, which the clause names as the "
           "difference between this and a narrow repertoire."),

    _c("CG-25-13", "Overthinker",
       groups=(("CG-02-12", "CG-18-03"), ("CG-18-08", "CG-18-11")),
       group_names=("spends too long on routine decisions",
                    "and pays for it later"),
       why="Inefficient allocation AND self-created time trouble. The "
           "clause excludes deep necessary calculation, which is why the "
           "second group -- the cost -- is required."),

    _c("CG-25-14", "Natural tactician",
       groups=(("CG-08-37", "CG-08-40", "CG-08-42"),
               ("CG-15-04", "CG-06-10")),
       group_names=("sees tactics", "calculates them"),
       forbids=("CG-08-39", "CG-08-38"),
       why="Recognition AND execution. Vetoed by tactical execution "
           "failure and by tactical false positives: seeing combinations "
           "that are not there is not talent."),

    _c("CG-25-15", "Natural strategist",
       groups=(("CG-17-01", "CG-17-03", "CG-17-09"),
               ("CG-16-13", "CG-06-11")),
       group_names=("forms and executes plans", "judges the long term"),
       forbids=("CG-16-07",),
       why="Planning AND long-term judgment. Vetoed by unnecessary "
           "passivity, which the clause names: avoiding tactics is not "
           "strategy."),

    _c("CG-25-16", "Endgame specialist",
       groups=(("CG-14-01", "CG-14-29", "CG-14-36"),
               ("CG-19-01", "CG-03-11")),
       group_names=("endgame technique", "converts and defends them"),
       why="Technique across several endings AND conversion. Win rate is "
           "never read, which the clause forbids as sole evidence."),

    _c("CG-25-17", "Opening-dependent player",
       groups=(("CG-21-22", "CG-10-01"), ("CG-17-15", "CG-16-01")),
       group_names=("strong in the known repertoire",
                    "weak after a deviation"),
       why="The clause requires unfamiliarity to be ESTABLISHED, so the "
           "familiar/unfamiliar slice is in the first group rather than "
           "assumed."),

    _c("CG-25-18", "Resilient fighter",
       groups=(("CG-03-08", "CG-03-13"), ("CG-03-05", "CG-19-11",
                                          "CG-03-12")),
       group_names=("finds defensive resources", "recovers and comes back"),
       why="Defence AND recovery. The clause excludes refusing to resign "
           "in hopeless positions, which neither group can produce."),

    _c("CG-25-19", "Fragile advantage holder",
       groups=(("CG-19-01", "CG-19-02", "CG-19-03", "CG-19-04"),
               ("CG-19-06", "CG-19-08", "CG-19-16")),
       group_names=("creates advantages", "cannot keep them"),
       why="Creation AND preservation failure. The clause excludes an "
           "inability to create advantages at all, which is why the "
           "first group is required."),

    _c("CG-25-20", "Puzzle specialist",
       groups=(("CG-23-01", "CG-23-02", "CG-23-08"),
               ("CG-23-18", "CG-08-39")),
       group_names=("solves puzzles", "does not transfer to games"),
       why="Puzzle mastery exceeding matched real-game execution."),

    _c("CG-25-21", "Inconsistent player",
       groups=(("CG-04-12",), ("CG-15-05", "CG-19-16", "CG-21-21")),
       group_names=("measured volatility", "corroborating instability"),
       why="Volatility beyond sampling AND a second independent signal. "
           "The clause excludes raw rating swings, which are not read."),

    _c("CG-25-22", "Possible tilt-prone player",
       groups=(("CG-04-03", "CG-04-11"), ("CG-04-01", "CG-04-04")),
       group_names=("requeues fast after a loss",
                    "and plays worse when he does"),
       why="Both halves, because the clause says losses alone are not "
           "evidence. 'Possible' is kept in the name on purpose: this "
           "is a behaviour pattern, not a diagnosis of a state."),

    _c("CG-25-23", "Potentially fatigued player",
       groups=(("CG-04-05", "CG-04-07"), ("CG-04-08",)),
       group_names=("declines as a session runs on",
                    "recovers after a break"),
       why="The break recovery is required, because without it 'late "
           "games are harder' explains the decline just as well. Named "
           "'potentially' because no physiological claim is being made."),

    _c("CG-25-24", "Unbalanced learner",
       groups=(("CG-08-37", "CG-08-40", "CG-14-01", "CG-17-01"),
               ("CG-07-02", "CG-07-03", "CG-07-07", "CG-07-08",
                "CG-07-13")),
       group_names=("validated advanced strength",
                    "material foundational gap"),
       why="An advanced strength AND a foundational gap, which is the "
           "whole profile. The clause forbids treating a MISSING score "
           "as a weakness, and a missing input is never a fire here."),

    _c("CG-25-25", "Ineffective learner",
       groups=(("CG-23-13", "CG-23-14"),
               ("CG-23-09", "CG-23-10", "CG-23-19")),
       group_names=("practises consistently", "without measurable gain"),
       why="Consistent practice AND no improvement. The clause ends by "
           "warning against blaming the player rather than the training "
           "design, so nothing here attributes the failure to him."),
)


def composite_for(detector_id: str) -> Optional[Composite]:
    for c in COMPOSITES:
        if c.detector_id == detector_id:
            return c
    return None


def _runner(c: Composite):
    def run(ctx: CompositeContext) -> Optional[Dict[str, Any]]:
        return c.evaluate(ctx)
    return run


for _c_ in COMPOSITES:
    register(DetectorSpec(
        detector_id=_c_.detector_id,
        name=_c_.name,
        quality_id="composite:%s" % _c_.detector_id.lower().replace("-", "_"),
        fn=_runner(_c_),
        scope="composite",
    ))
