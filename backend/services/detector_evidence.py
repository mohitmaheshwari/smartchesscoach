"""What a detector must prove before it may speak to a player.

A grade is bought with a measurement, and the measurement is stored here
beside the grade it bought: the label set, the sample size, the score, the
date, and the script that produced it. Not in a commit message, where it
cannot be audited six months later, and not in a person's memory.

THE BAR, stated so it can be argued with.

  CAPTION  needs recall >= 0.95 on n >= 200 against a label set WE DID NOT
           WRITE, **and** a negative control: the false-positive rate
           measured on positions the label set says are something else.
  SHADOW   everything else, including a detector with excellent recall and
           no negative control.

The negative control is not optional and it is the half that is usually
skipped. A detector that answers "yes" everywhere scores 100% recall. Mate
in one scored 300 of 300 on mateIn1 puzzles AND claimed a mate in 0 of 300
puzzles carrying no mate theme; the second number is what makes the first
mean anything. A rule with only the first number stays shadow no matter
how good it looks.

PRECEDENCE. These are consulted only after detector_quality's hand-written
table, so a reviewed human decision always beats an automatic promotion
and can be used to demote one. Nothing here can quietly overrule a person.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Optional

from services.detector_quality import (
    Authorization, QualityGrade, register_measured_authorization)

__all__ = ["Measurement", "MEASUREMENTS", "grade_from_measurement",
           "install"]

CAPTION_RECALL = 0.95
CAPTION_MIN_N = 200
CAPTION_MAX_FALSE_POSITIVE = 0.05


@dataclass(frozen=True)
class Measurement:
    """One detector's score against labels from outside this codebase."""
    quality_id: str
    detector_id: str
    label_set: str                      # e.g. "lichess:backRankMate"
    n: int
    recall: Optional[float] = None
    # the negative control: share of NON-matching positions it claimed
    control_label_set: Optional[str] = None
    control_n: Optional[int] = None
    false_positive_rate: Optional[float] = None
    measured_on: str = ""
    script: str = ""
    note: str = ""

    def has_negative_control(self) -> bool:
        return (self.control_n is not None and self.control_n >= 100
                and self.false_positive_rate is not None)


def grade_from_measurement(m: Measurement) -> QualityGrade:
    """The bar, applied. Deliberately boring and deliberately strict."""
    if m.recall is None or m.n < CAPTION_MIN_N:
        return QualityGrade.SHADOW
    if m.recall < CAPTION_RECALL:
        return QualityGrade.SHADOW
    if not m.has_negative_control():
        return QualityGrade.SHADOW
    if m.false_positive_rate > CAPTION_MAX_FALSE_POSITIVE:
        return QualityGrade.SHADOW
    return QualityGrade.CAPTION


def _rationale(m: Measurement) -> str:
    bits = ["%s on n=%d" % (m.label_set, m.n)]
    if m.recall is not None:
        bits.append("recall %.1f%%" % (100.0 * m.recall))
    if m.has_negative_control():
        bits.append("false positives %.1f%% on %s n=%d"
                    % (100.0 * m.false_positive_rate, m.control_label_set,
                       m.control_n))
    else:
        bits.append("NO negative control, so it stays shadow")
    if m.note:
        bits.append(m.note)
    return "; ".join(bits)


# --------------------------------------------------------------------------
# The record. Every entry is a number this repository actually produced,
# with the script that produced it, so any of them can be re-run.
# --------------------------------------------------------------------------

MEASUREMENTS: List[Measurement] = [
    # --- forced mate: the only two with BOTH halves measured so far -----
    Measurement(
        quality_id="shape:mate_in_one", detector_id="CG-09-01",
        label_set="lichess:mateIn1", n=300, recall=1.0,
        control_label_set="lichess puzzles carrying no mate theme",
        control_n=300, false_positive_rate=0.0,
        measured_on="2026-11-30",
        script="backend/scripts/prove_forced_mate.py",
        note="exhaustive search, 2.6 ms/position"),
    Measurement(
        quality_id="shape:mate_in_two", detector_id="CG-09-02",
        label_set="lichess:mateIn2", n=300, recall=1.0,
        control_label_set="lichess puzzles carrying no mate theme",
        control_n=300, false_positive_rate=0.0,
        measured_on="2026-11-30",
        script="backend/scripts/prove_forced_mate.py",
        note="exhaustive search, 6.4 ms/position"),

    # --- named mate shapes: recall only, so all of these stay shadow ----
    Measurement(
        quality_id="shape:back_rank_mate", detector_id="CG-09-05",
        label_set="lichess:backRankMate", n=300, recall=1.0,
        measured_on="2026-11-30",
        script="backend/scripts/prove_mate_patterns.py",
        note="negative control not yet run"),
    Measurement(
        quality_id="shape:smothered_mate", detector_id="CG-09-06",
        label_set="lichess:smotheredMate", n=300, recall=1.0,
        measured_on="2026-11-30",
        script="backend/scripts/prove_mate_patterns.py",
        note="negative control not yet run"),
    Measurement(
        quality_id="shape:arabian_mate", detector_id="CG-09-08",
        label_set="lichess:arabianMate", n=300, recall=1.0,
        measured_on="2026-11-30",
        script="backend/scripts/prove_mate_patterns.py",
        note="also matches hook_mate on 60 of 300; honest overlap"),
    Measurement(
        quality_id="shape:hook_mate", detector_id="CG-09-12",
        label_set="lichess:hookMate", n=300, recall=0.997,
        measured_on="2026-11-30",
        script="backend/scripts/prove_mate_patterns.py",
        note="negative control not yet run"),
    Measurement(
        quality_id="shape:boden_mate", detector_id="CG-09-10",
        label_set="lichess:bodenMate", n=300, recall=0.91,
        measured_on="2026-11-30",
        script="backend/scripts/prove_mate_patterns.py",
        note="below the 95% bar"),
    Measurement(
        quality_id="shape:dovetail_mate", detector_id="CG-09-13",
        label_set="lichess:dovetailMate", n=300, recall=0.903,
        measured_on="2026-11-30",
        script="backend/scripts/prove_mate_patterns.py",
        note="below the bar; dovetail and swallow's tail were swapped "
             "in the first version"),
    Measurement(
        quality_id="shape:double_bishop_mate", detector_id="CG-09-18",
        label_set="lichess:doubleBishopMate", n=300, recall=0.887,
        measured_on="2026-11-30",
        script="backend/scripts/prove_mate_patterns.py"),
    Measurement(
        quality_id="shape:anastasia_mate", detector_id="CG-09-09",
        label_set="lichess:anastasiaMate", n=300, recall=0.81,
        measured_on="2026-11-30",
        script="backend/scripts/prove_mate_patterns.py"),
    Measurement(
        quality_id="shape:kill_box_mate", detector_id="CG-09-21",
        label_set="lichess:killBoxMate", n=300, recall=0.80,
        measured_on="2026-11-30",
        script="backend/scripts/prove_mate_patterns.py"),
]


def install() -> Dict[str, QualityGrade]:
    """Apply every measurement to the gate. Returns what each one earned."""
    out: Dict[str, QualityGrade] = {}
    for m in MEASUREMENTS:
        grade = grade_from_measurement(m)
        register_measured_authorization(m.quality_id, Authorization(
            grade=grade,
            evidence_ref=m.script or "backend/services/detector_evidence.py",
            rationale=_rationale(m),
            limitations=() if m.has_negative_control() else (
                "No negative control: the false-positive rate on positions "
                "the label set calls something else has not been measured.",
            ),
        ))
        out[m.quality_id] = grade
    return out
