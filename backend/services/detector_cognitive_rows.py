"""The cognitive slice: CG-15-06, CG-15-08, CG-24-02.

Three rows a played game cannot answer, because a PGN records the move
he made and nothing about how he got there. They are the second half of
the pack's Batch 1, and they run on the AS provider in
services/detector_probe.py.

Each of the three arrived with its own falsifier, written in the spec's
"Independent validation lead" line. Those are not decoration -- none of
these three has an outside label set, so the falsifier is the ONLY thing
standing between the row and a plausible number nobody checked. They are
quoted on each function and tested in tests/test_detector_cognitive.py:

  CG-15-06  "Correct own move plus misses strongest reply => robust move
             credit only, not awareness."
  CG-15-08  "Submit different move in same equivalence class; no
             omission. Omit distinct only-saving class => miss."
  CG-24-02  "Synthetic 80% confidence/80% observed calibration should
             beat 90%/40%; change confidence only, correctness
             unchanged."

ALL THREE STAY SHADOW. Each produces exercise evidence, which says what
he can do when asked, and none of them may be read as what he does when
nobody asks. The payloads carry `evidence_mode: EXERCISE` and their own
denominator for that reason.
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional, Tuple

from services.detector_bus import DetectorSpec, register
from services.detector_probe import (MIN_ATTEMPTS_FOR_TRAIT,
                                     calibration_from_attempts,
                                     grade_attempt, observation_from_attempts,
                                     omitted_classes)

logger = logging.getLogger(__name__)

__all__ = ["CALIBRATION_MIN_DECISIONS"]

# The spec says "across many tasks, not one response" without a number.
# Eight is the smallest count at which two confidence bins can each hold
# more than a single answer, which is what a calibration gap per bin
# needs to mean anything. It is a floor, not a sufficiency claim: the
# payload carries n so a reader can judge, and the gate keeps the row
# shadow regardless.
CALIBRATION_MIN_DECISIONS = 8


def _probe_bundle(ctx: Any) -> Optional[Tuple[Dict[str, Any], List[Any]]]:
    """Unpack `ctx.probes` as (items_by_id, attempts), or None."""
    probes = getattr(ctx, "probes", None)
    if probes is None:
        return None
    if isinstance(probes, dict):
        items = probes.get("items") or {}
        attempts = probes.get("attempts") or []
    else:
        try:
            items, attempts = probes
        except Exception:
            return None
    if not isinstance(items, dict):
        return None
    return items, list(attempts)


# ---------------------------------------------------------------------
# CG-15-06 -- opponent best-response awareness
# ---------------------------------------------------------------------

def _opponent_reply_awareness(ctx: Any) -> Optional[Dict[str, Any]]:
    """Did he name the opponent's strongest relevant reply?

    FALSIFIER (the spec's own): a correct own move while missing the
    strongest reply earns ROBUST MOVE CREDIT ONLY, never awareness. So
    this row reads nothing but the submitted reply. Reading the move too
    is the mistake the exclusion line exists to prevent -- a good move
    can be played for the wrong reason, or for none, and crediting it as
    awareness would make the row agree with the player's rating instead
    of with his understanding.
    """
    bundle = _probe_bundle(ctx)
    if bundle is None:
        return {"_skipped": "no probe evidence for this player"}
    items, attempts = bundle

    reply_items = {k: v for k, v in items.items()
                   if v.task == "opponent_reply" and "CG-15-06" in v.row_ids}
    if not reply_items:
        return {"_skipped": "no opponent-reply probe has been served"}

    reply_attempts = [a for a in attempts if a.item_id in reply_items]
    obs = observation_from_attempts("CG-15-06", "predicts_opponent_reply",
                                    reply_items, reply_attempts)
    if obs.supported is None:
        return {"_skipped": obs.abstain_reason}

    payload = obs.as_payload()
    payload["awareness_demonstrated"] = bool(obs.supported)
    # Stated separately and never folded in, per the spec: "Robust game
    # choice separately recorded as robust execution."
    payload["robust_execution_credit"] = "not_measured_here"
    payload["reads"] = "the submitted reply only, never the player's own move"
    return payload


# ---------------------------------------------------------------------
# CG-15-08 -- candidate move omission
# ---------------------------------------------------------------------

def _candidate_omission(ctx: Any) -> Optional[Dict[str, Any]]:
    """Which required candidate classes did he fail to put forward?

    FALSIFIER (the spec's own): a different move in the SAME equivalence
    class is not an omission; a distinct only-saving class left out is.
    `omitted_classes` credits a move to its class for exactly that
    reason.

    The denominator is the required classes across authored tasks, and
    emphatically "not all legal moves" -- using legal moves would make
    every player look like they omit thirty candidates per position,
    which is the shape of the 87% fork-miss artifact.
    """
    bundle = _probe_bundle(ctx)
    if bundle is None:
        return {"_skipped": "no probe evidence for this player"}
    items, attempts = bundle

    gen_items = {k: v for k, v in items.items()
                 if v.task == "candidate_generation"
                 and "CG-15-08" in v.row_ids}
    if not gen_items:
        return {"_skipped": "no candidate-generation probe has been served"}

    required = 0
    omitted: List[str] = []
    graded = 0
    unfinished = 0
    for a in attempts:
        item = gen_items.get(a.item_id)
        if item is None:
            continue
        if not a.is_clean():
            continue
        miss = omitted_classes(item, a)
        if miss is None:
            # He never pressed done, so an empty list would be a claim
            # about a task he had not finished.
            unfinished += 1
            continue
        graded += 1
        required += len(item.required_classes)
        omitted.extend("%s:%s" % (item.item_id, c) for c in miss)

    if graded == 0:
        return {"_skipped":
                "no completed candidate-generation task (%d unfinished)"
                % unfinished}
    if graded < MIN_ATTEMPTS_FOR_TRAIT:
        return {"_skipped":
                "%d completed tasks, need %d; one exercise cannot "
                "establish a persistent trait"
                % (graded, MIN_ATTEMPTS_FOR_TRAIT)}
    if not omitted:
        return None                    # nothing to report: he found them all

    return {
        "evidence_mode": "EXERCISE",
        "may_claim_real_behaviour": False,
        "eligible_denominator": "required_candidate_classes_in_authored_tasks",
        "tasks_completed": graded,
        "tasks_unfinished": unfinished,
        "classes_required": required,
        "classes_omitted": len(omitted),
        "omitted": sorted(omitted),
        "note": ("counts classes, not moves: a different move in the same "
                 "equivalence class is not an omission"),
    }


# ---------------------------------------------------------------------
# CG-24-02 -- confidence calibration
# ---------------------------------------------------------------------

def _confidence_calibration(ctx: Any) -> Optional[Dict[str, Any]]:
    """Do his stated probabilities track how often he is right?

    FALSIFIER (the spec's own): holding correctness fixed and changing
    only the stated numbers, 80% claimed with 80% observed must score
    better than 90% claimed with 40% observed. A Brier score satisfies
    that by construction, which is why it is the measure here rather
    than an accuracy figure -- accuracy cannot tell those two apart at
    all, since correctness is identical in both.

    Speed is never read as confidence. The spec's exclusion list says so
    and `calibration_from_attempts` never looks at elapsed time.
    """
    bundle = _probe_bundle(ctx)
    if bundle is None:
        return {"_skipped": "no probe evidence for this player"}
    items, attempts = bundle

    cal = calibration_from_attempts(items, attempts, row_id="CG-24-02")
    if cal.get("n", 0) == 0:
        return {"_skipped": cal.get("reason", "no usable confidence data")}
    if cal["n"] < CALIBRATION_MIN_DECISIONS:
        return {"_skipped":
                "%d graded decisions with a pre-feedback confidence, need "
                "%d; a calibration from one response is not a calibration"
                % (cal["n"], CALIBRATION_MIN_DECISIONS)}

    overconfident = [b for b, d in cal["bins"].items() if d["gap"] > 0.15]

    # How much of this was answered under a clock WE imposed.
    #
    # Rule 3 bars a claim about voluntary HASTE under our own timer, and
    # calibration is not that claim -- stated confidence against observed
    # correctness is still a real quantity under time pressure. But it is
    # a DIFFERENT quantity from free-pace calibration, and a reader who
    # cannot see which one this is will assume the second. Surfaced by
    # scripts/probe_actor.py's rushed_by_us actor on 2026-12-02.
    imposed = 0
    for a in attempts:
        it = items.get(a.item_id)
        if it is not None and "CG-24-02" in it.row_ids \
                and it.imposed_time_s is not None:
            imposed += 1

    return {
        "evidence_mode": "EXERCISE",
        "may_claim_real_behaviour": False,
        "eligible_denominator": "graded_decisions_with_pre_feedback_confidence",
        "n": cal["n"],
        "brier": cal["brier"],
        "bins": cal["bins"],
        "overconfident_bins": sorted(overconfident),
        "items_under_imposed_time": imposed,
        "is_free_pace": imposed == 0,
        "note": ("positive gap means he claimed more than he got; speed is "
                 "never read as confidence"),
    }


# ---------------------------------------------------------------------
# registration
# ---------------------------------------------------------------------
_ROWS = (
    ("CG-15-06", "Opponent best-response awareness",
     "probe:opponent_reply_awareness", _opponent_reply_awareness),
    ("CG-15-08", "Candidate move omission",
     "probe:candidate_omission", _candidate_omission),
    ("CG-24-02", "Confidence calibration",
     "probe:confidence_calibration", _confidence_calibration),
)

for _did, _name, _qid, _fn in _ROWS:
    try:
        register(DetectorSpec(
            detector_id=_did, name=_name, quality_id=_qid, fn=_fn,
            scope="player", needs=frozenset({"probes"}),
        ))
    except ValueError:
        # A duplicate id is the registry refusing a second implementation
        # of one canonical row, which is it doing its job. Import order
        # should not decide which one wins.
        continue
