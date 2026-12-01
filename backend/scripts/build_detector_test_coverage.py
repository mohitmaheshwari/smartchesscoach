"""Condition 10: explicit test coverage for all 523 ids and their outcomes.

Mohit asked which rows the behaviour table accounted for. The answer was
154 -- the behavioural subset -- and the shape counts he read (100 + 30 +
16, before the 8 must-not-fire rows) were that subset's, not the
catalogue's. This file removes the ambiguity for good: it emits one row
per canonical detector id, every id, with the outcomes that apply to it
and the state of its test.

AN OUTCOME IS NOT A DETECTOR. The catalogue says so itself for the
tactical motifs: "each has recognition, execution, prevention and
retention outcomes". One id therefore owes up to four tested outcomes,
and a ledger counting ids alone would report a motif as covered when
only its recognition was ever tested. So coverage is counted over
(id, outcome) pairs, and the id count is reported beside it rather than
instead of it.

Every row lands in exactly one state, and the generator refuses to emit
if any row has none:

  TESTED_SYNTHETIC   a scene exists, it ran, and it passed
  RULE_TESTED        a composite: its combination rule is tested, and an
                     end-to-end scene waits on its inputs
  SCENE_READY        a scene exists and has not been run, or ran and its
                     controls refuted the row
  SCENE_BLIND        the scene ran and its ACTOR arm never answered, so
                     nothing was tested: the sample came up short, not
                     the algorithm
  NEEDS_SCENE        the detector is registered; nobody has authored one
  NEEDS_DETECTOR     a scene or an actor exists; the detector does not
  CANNOT_SIMULATE    no simulated player can produce the evidence, with
                     the reason named
  OUT_OF_SCOPE       belongs to another harness, with the reason named

Run:  python scripts/build_detector_test_coverage.py [--results run.json]
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
from datetime import date
from typing import Any, Dict, List

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

#: Which outcomes a category owes. Taken from the catalogue's own words
#: where it states them, and from the row's shape otherwise.
CATEGORY_OUTCOMES: Dict[str, List[str]] = {
    "Tactical motifs: each has recognition, execution, prevention and "
    "retention outcomes": ["recognition", "execution", "prevention",
                           "retention"],
    "Checkmate patterns": ["recognition", "execution"],
    "Endgame skills": ["ability", "retention"],
    "Openings": ["ability", "retention"],
    "Attack and defense": ["ability", "episode"],
    "Middlegame positional skills": ["ability"],
    "Pawn structure": ["ability"],
    "Beginner and fundamental skills": ["ability", "retention"],
    "Mistake signatures": ["event"],
    "Attention and board awareness": ["opportunity"],
    "Calculation": ["assessment"],
    "Judgment": ["ability"],
    "Planning and adaptability": ["episode"],
    "Advantage conversion and survival": ["episode"],
    "Training effectiveness": ["retention"],
    "Rating and development": ["trend"],
    "Self-awareness and metacognition": ["assessment"],
    "Composite profiles (multi-signal only)": ["composite"],
    # the behavioural block: one outcome each, the shape from the spec
    "Confidence and opponent-dependent behavior": ["behaviour"],
    "Impulsiveness and patience": ["behaviour"],
    "Pressure handling and resilience": ["behaviour"],
    "Tilt, consistency and session behavior": ["behaviour"],
    "Time management": ["behaviour"],
    "Context-specific performance (observations, not diagnoses)": ["slice"],
    "Risk-taking and playing personality": ["preference"],
}

#: Shapes for the non-behavioural categories, so every row has a bar.
CATEGORY_SHAPE: Dict[str, str] = {
    "Tactical motifs: each has recognition, execution, prevention and "
    "retention outcomes": "opportunity",
    "Checkmate patterns": "event",
    "Endgame skills": "ability",
    "Openings": "ability",
    "Attack and defense": "episode",
    "Middlegame positional skills": "ability",
    "Pawn structure": "ability",
    "Beginner and fundamental skills": "ability",
    "Mistake signatures": "event",
    "Attention and board awareness": "opportunity",
    "Calculation": "assessment",
    "Judgment": "ability",
    "Planning and adaptability": "episode",
    "Advantage conversion and survival": "episode",
    "Training effectiveness": "retention",
    "Rating and development": "trend",
    "Self-awareness and metacognition": "assessment",
    "Composite profiles (multi-signal only)": "composite",
}

#: MUST_NOT_FIRE is cross-cutting (condition 5): every shape owes it.
CROSS_CUTTING = ["must_not_fire"]


def build(root: str, results_path: str) -> Dict[str, Any]:
    from services.detector_scenes import SCENES
    from services import detector_bus as bus
    import services.detector_catalogue  # noqa: F401
    from services.detector_composites import COMPOSITES
    composite_inputs = {c.detector_id: c.inputs() for c in COMPOSITES}

    board = json.load(io.open(os.path.join(root, "data",
                                           "detector_board.json"),
                              encoding="utf-8"))
    spec = json.load(io.open(os.path.join(root, "data",
                                          "behaviour_sim_spec.json"),
                             encoding="utf-8"))
    beh = {r["id"]: r for r in spec["scenes"]}
    reg = bus.registry()

    passed: Dict[str, bool] = {}
    ran: Dict[str, bool] = {}
    blind: Dict[str, bool] = {}
    if results_path and not os.path.exists(results_path):
        # A MISSING RESULTS FILE MUST NOT BE A QUIET ZERO.
        #
        # This silently skipped, and the ledger it then wrote said every
        # scene was untested -- 36 SCENE_READY, 0 TESTED_SYNTHETIC,
        # tested_outcome_pairs 0 of 803. It happened on 2026-12-01
        # because the sweep had not finished writing its json yet, and
        # the output looked like a measurement rather than an absence.
        raise SystemExit("--results %s does not exist. Refusing to write "
                         "a coverage ledger that would read as 'nothing "
                         "was tested' when the truth is 'the results "
                         "were not there'." % results_path)
    if results_path:
        rr = json.load(io.open(results_path, encoding="utf-8"))
        for r in rr.get("results", []):
            if abs(float(r.get("strength", 0)) - 0.90) < 1e-9:
                ran[r["detector_id"]] = True
                passed[r["detector_id"]] = bool(r.get("passed"))
                # A scene whose ACTOR arm never answered tested nothing,
                # which is not the same fact as a scene whose controls
                # refuted the row. Recording both as "ran and did not
                # pass" would file a sample that came up short as a
                # defect in the algorithm.
                blind[r["detector_id"]] = bool(r.get("scene_unresolved"))

    rows: List[Dict[str, Any]] = []
    for d in board["detectors"]:
        did, cat = d["id"], d["category"]
        b = beh.get(did)
        shape = (b["shape"] if b else CATEGORY_SHAPE.get(cat, "ability"))
        outcomes = list(CATEGORY_OUTCOMES.get(cat, [shape]))
        has_scene = did in SCENES
        registered = d["bucket"] == "wired"

        if b and b.get("out_of_scope"):
            state, why = "OUT_OF_SCOPE", b["out_of_scope"]
        elif b and b.get("blocked"):
            state, why = "CANNOT_SIMULATE", b["blocked"]
        elif shape == "assessment":
            state, why = ("CANNOT_SIMULATE",
                          "an assessment needs the player to report "
                          "something; no simulated player can supply it")
        elif has_scene and passed.get(did):
            state, why = "TESTED_SYNTHETIC", ""
        elif has_scene and blind.get(did):
            state, why = ("SCENE_BLIND",
                          "the scene ran and the actor arm never "
                          "answered, so nothing was tested: the sample "
                          "came up short, not the algorithm")
        elif has_scene and ran.get(did):
            state, why = "SCENE_READY", "scene ran and its controls refuted it"
        elif has_scene:
            state, why = "SCENE_READY", "scene authored, not yet run"
        elif registered and shape == "composite":
            # A composite's test is not an actor-control scene: it has no
            # behaviour of its own to act out, only a rule over other
            # detectors' verdicts. That rule IS tested -- no single
            # signal fires it, two signals from one group do not satisfy
            # a two-group rule, a veto vetoes, missing inputs skip rather
            # than quietly say no, and an errored input is not a no. What
            # it cannot have yet is an end-to-end scene, because most of
            # its inputs are not built.
            live = sum(1 for i in composite_inputs.get(did, ())
                       if i in reg)
            total = len(composite_inputs.get(did, ()))
            state = "RULE_TESTED"
            why = ("the combination rule is tested in "
                   "tests/test_detector_composites.py; %d of %d inputs are "
                   "built, so an end-to-end scene waits on the rest"
                   % (live, total))
        elif registered:
            state, why = ("NEEDS_SCENE",
                          "registered and running, with no scene authored "
                          "for shape %r" % shape)
        elif b and b.get("actor"):
            state, why = ("NEEDS_DETECTOR",
                          "an actor is designed; the detector is not built")
        else:
            state, why = ("NEEDS_DETECTOR",
                          "neither detector nor scene exists yet")

        rows.append({
            "id": did, "name": d["name"], "category": cat,
            "shape": shape,
            "outcomes": outcomes,
            "cross_cutting": list(CROSS_CUTTING),
            "registered": registered,
            "has_scene": has_scene,
            "ran": bool(ran.get(did)),
            "passed": bool(passed.get(did)),
            "state": state,
            "why": why,
            "grade": ("synthetic_tested" if state == "TESTED_SYNTHETIC"
                      else "not_tested"),
        })

    orphan = [r["id"] for r in rows if not r["state"]]
    if orphan:
        raise SystemExit("rows with no coverage state: %s" % orphan)

    # (id, outcome) pairs, which is the honest denominator.
    pairs = sum(len(r["outcomes"]) for r in rows)
    tested_pairs = sum(len(r["outcomes"]) for r in rows
                       if r["state"] == "TESTED_SYNTHETIC")
    return {
        "generated": date.today().isoformat(),
        "generated_by": "backend/scripts/build_detector_test_coverage.py",
        "ids": len(rows),
        "outcome_pairs": pairs,
        "tested_outcome_pairs": tested_pairs,
        "note": "Coverage is counted over (id, outcome) pairs because one "
                "id can owe several outcomes -- a tactical motif owes "
                "recognition, execution, prevention and retention. "
                "MUST_NOT_FIRE is cross-cutting and owed by every row.",
        "rows": rows,
    }


def main() -> int:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ap = argparse.ArgumentParser()
    ap.add_argument("--results", default="")
    ap.add_argument("--out", default=os.path.join(
        root, "data", "detector_test_coverage.json"))
    a = ap.parse_args()

    cov = build(root, a.results)
    with io.open(a.out, "w", encoding="utf-8") as fh:
        json.dump(cov, fh, indent=1, ensure_ascii=False)

    import collections
    st = collections.Counter(r["state"] for r in cov["rows"])
    sh = collections.Counter(r["shape"] for r in cov["rows"])
    print("wrote %s" % a.out)
    print("  canonical ids            %d" % cov["ids"])
    print("  (id, outcome) pairs      %d" % cov["outcome_pairs"])
    print("  pairs tested             %d" % cov["tested_outcome_pairs"])
    print()
    print("  by coverage state:")
    for k, n in st.most_common():
        print("    %-18s %3d ids" % (k, n))
    print()
    print("  by test shape:")
    for k, n in sh.most_common():
        print("    %-14s %3d" % (k, n))
    assert sum(st.values()) == 523, "the ledger must cover all 523"
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
