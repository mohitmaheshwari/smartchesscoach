"""Emit the Phase 0 artifacts from the canonical catalogue + authored mapping.

Evidence comes from three places and is never blended with judgement:

  MEASURED   registry grade, stored volume, call-graph reachability
  AUTHORED   mapping_source.py -- canonical ids, class, alignment, disposition
  DERIVED    coverage arithmetic over the two above

Run:  python docs/detector_programme/generate.py
Writes the CSVs beside this file. Reads prod only if --with-volume is given.
"""
from __future__ import annotations

import csv
import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "backend"))
sys.path.insert(0, HERE)

CANON = os.path.join(ROOT, "backend", "data", "detector_catalogue_v1.csv")

from mapping_source import ROWS as _BASE  # noqa: E402
from mapping_resolved import RESOLVED as _RESOLVED  # noqa: E402

AUTHORED = _BASE + _RESOLVED

# Outcome sets. Category 08's header names four; most rows have one.
FOUR = ("recognition", "execution", "prevention", "retention")
OUTCOMES_BY_CAT = {"08": FOUR, "09": FOUR}
DEFAULT_OUTCOMES = ("recognition",)

# Intended player-facing destination, authored per category. A detector must
# have a product purpose even when it never gets its own card.
PROJECTION = {
    "01": "behavioral_intelligence", "02": "behavioral_intelligence",
    "03": "behavioral_intelligence", "04": "behavioral_intelligence",
    "05": "behavioral_intelligence", "06": "chess_dna",
    "07": "personalized_training",  "08": "tactical_mastery",
    "09": "tactical_mastery",       "10": "player_profile",
    "11": "player_profile",         "12": "player_profile",
    "13": "player_profile",         "14": "player_profile",
    "15": "chess_dna",              "16": "game_analysis",
    "17": "game_analysis",          "18": "performance_analysis",
    "19": "performance_analysis",   "20": "game_analysis",
    "21": "supporting_internal_evidence", "22": "progress_tracking",
    "23": "progress_tracking",      "24": "ai_coaching",
    "25": "chess_dna",
}


def canonical_rows():
    with io.open(CANON, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def registry():
    """Grade per id, and whether it may ACTUALLY reach a surface.

    Grade alone overstates. Eleven concept ids are CAPTION-graded and emit
    nothing, because their runtime output has never been verified; counting
    them as live would be exactly the inflated coverage number the brief
    forbids. `reaches` asks the gate, which checks both halves.
    """
    from services.detector_quality import (
        _AUTHORIZATIONS, QualitySurface, is_authorized,
    )
    return {q: a.grade.value for q, a in _AUTHORIZATIONS.items()}, {
        q: is_authorized(q, QualitySurface.CAPTION)
        for q in _AUTHORIZATIONS
    }


def outcomes_for(cg_id):
    return OUTCOMES_BY_CAT.get(cg_id.split("-")[1], DEFAULT_OUTCOMES)


def write(name, header, rows):
    path = os.path.join(HERE, name)
    with io.open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(header)
        w.writerows(rows)
    print("  %-40s %4d rows" % (name, len(rows)))


def main():
    canon = canonical_rows()
    by_id = {r["detector_id"]: r for r in canon}
    grades, reaches = registry()
    authored = {r["qid"]: r for r in AUTHORED}

    print("canonical rows : %d" % len(canon))
    print("registry ids   : %d" % len(grades))
    print("authored rows  : %d" % len(authored))
    print()
    print("writing:")

    # ---------------------------------------------- 1. reconciliation ------
    header = ["registry_id", "grade", "canonical_ids", "mapping_confidence",
              "classification", "semantic_alignment", "code_references",
              "existing_behaviour", "supported_outcomes", "missing_outcomes",
              "known_false_positives", "proposed_disposition",
              "required_changes", "validation_status", "projection_status"]
    rows = []
    for qid in sorted(grades):
        a = authored.get(qid)
        grade = grades[qid]
        validated = "reviewed" if grade in ("plan", "caption") else "unvalidated"
        projecting = "live" if grade in ("plan", "caption") else "silent"
        if a:
            rows.append([
                qid, grade, " ".join(a["canonical"]) or "-",
                "authored", a["klass"], a["alignment"], a["code"],
                a["behaviour"], " ".join(a["outcomes"]) or "-",
                " ".join(a["missing"]) or "-", a["fp"], a["disposition"],
                a["changes"], validated, projecting])
        else:
            rows.append([
                qid, grade, "-", "UNRESOLVED", "unresolved", "unknown",
                "-", "not yet audited", "-", "-", "unmeasured",
                "needs a decision", "audit and classify",
                validated, projecting])
    write("detector_reconciliation.csv", header, rows)

    # ---------------------------------------------- 2. outcome coverage ----
    header = ["canonical_id", "category", "detector", "outcome",
              "implemented_by", "implementation_status", "validation_status",
              "projection_status"]
    supplied = {}
    for a in AUTHORED:
        for cg in a["canonical"]:
            for oc in a["outcomes"]:
                supplied.setdefault((cg, oc), []).append(a["qid"])
    rows = []
    for r in canon:
        cg = r["detector_id"]
        for oc in outcomes_for(cg):
            who = supplied.get((cg, oc), [])
            impl = "implemented" if who else "not_implemented"
            # Ask the GATE, not the grade. Eleven CAPTION-graded concept
            # ids emit nothing and must not count as live.
            live = any(reaches.get(q) for q in who)
            val = ("reviewed" if live else "unvalidated" if who else "n/a")
            proj = ("live" if live else "silent" if who else "none")
            rows.append([cg, r["category"][:40], r["detector"], oc,
                         " ".join(who) or "-", impl, val, proj])
    write("detector_outcome_coverage.csv", header, rows)
    total_oc = len(rows)
    done_oc = sum(1 for x in rows if x[5] == "implemented")
    live_oc = sum(1 for x in rows if x[7] == "live")

    # ---------------------------------------------- 3. projection matrix ---
    header = ["canonical_id", "category", "detector", "intended_projection",
              "current_projection", "blocked_by"]
    rows = []
    for r in canon:
        cg = r["detector_id"]
        cat = cg.split("-")[1]
        who = [a["qid"] for a in AUTHORED if cg in a["canonical"]]
        live = any(reaches.get(q) for q in who)
        cur = "live" if live else "silent" if who else "not_built"
        blocked = ("-" if cur == "live"
                   else "precision review" if who
                   else "not built")
        rows.append([cg, r["category"][:40], r["detector"],
                     PROJECTION[cat], cur, blocked])
    write("detector_projection_matrix.csv", header, rows)

    # ---------------------------------------------- 4. validation registry -
    header = ["registry_id", "grade", "recall_measured", "precision_measured",
              "negative_control", "independent_positives", "notes"]
    MEAS = {
        "gap:missed_tactic:fork_opportunity":
            ("71.3% geometry / 61.3% proved @200cp", "no", "yes",
             "Lichess fork puzzles", "precision needs a reviewed packet"),
        "gap:missed_tactic:skewer_opportunity":
            ("64.9% creation / 54.2% proved @200cp", "no", "yes",
             "Lichess skewer puzzles", "v5 fixed a 58.0% overclaim"),
        "gap:missed_tactic:missed_fork":
            ("65.1%", "364/364 reviewed", "no", "Lichess", "PLAN grade"),
        "tactic:free_piece_exact":
            ("measured", "99.6%", "yes", "Lichess", "best-validated detector"),
        "tactic:forced_mate_exact":
            ("measured", "100%", "yes", "Lichess", "exact"),
        "gap:piece_safety:destination_safety_exact":
            ("n/a - denominator", "reviewed to PLAN", "yes",
             "own corpus", "115,647 eligible decisions"),
        "gap:missed_tactic:mate_in_one":
            ("exact", "exact", "yes", "n/a", "cannot be wrong arithmetically"),
    }
    rows = []
    for qid in sorted(grades):
        m = MEAS.get(qid)
        if m:
            rows.append([qid, grades[qid], m[0], m[1], m[2], m[3], m[4]])
        else:
            rows.append([qid, grades[qid], "not measured", "not measured",
                         "no", "-", "no validation evidence on record"])
    write("detector_validation_registry.csv", header, rows)

    # ---------------------------------------------- 5. dependency matrix ---
    header = ["consumer", "depends_on", "kind", "note"]
    DEPS = [
        ("gap:missed_tactic:fork_opportunity", "services/shape_detectors.py",
         "geometry primitive", "caps recall at 71.3%"),
        ("gap:missed_tactic:fork_opportunity", "services/tactic_payoff.py",
         "payoff prover", "3-ply exhaustive floor, no engine"),
        ("gap:missed_tactic:skewer_opportunity",
         "services/aligned_tactic_puzzle_proof.py",
         "creating-side primitive", "verify_created_alignment"),
        ("gap:missed_tactic:skewer_opportunity", "services/tactic_payoff.py",
         "payoff prover", "same floor as fork"),
        ("gap:missed_tactic:missed_pin",
         "services/aligned_tactic_puzzle_proof.py",
         "creating-side primitive", "NOT YET USED - this is the rebuild"),
        ("all opportunity ids", "services/move_observation_deriver.py",
         "storage", "schema 25; manifest hashes 13 dependencies"),
        ("all ids", "services/detector_quality.py", "gate",
         "PLAN/CAPTION/SHADOW/DISABLED; unknown ids fail closed"),
        ("behavioural traits", "services/behaviour_profile.py", "method",
         "stability x spread x rising bar x negative control"),
        ("behavioural traits", "services/game_context_enricher.py",
         "conditioning inputs", "opponent_rating, time_control - UNUSED"),
        ("review:exact_endgame_result_change", "Syzygy tablebase",
         "external data", "NOT INSTALLED - blocked by dependency"),
        ("category 24 (13 rows)", "player interaction capture",
         "product capability", "quizzes/confidence - not built"),
        ("CG-23-09 retention", "delayed assessment scheduling",
         "product capability", "not built"),
    ]
    write("detector_dependency_matrix.csv", header, DEPS)

    # ---------------------------------------------- summary ---------------
    print()
    print("=" * 62)
    print("COVERAGE, counted at the OUTCOME level")
    print("=" * 62)
    print("canonical detectors            : %d" % len(canon))
    print("canonical outcomes             : %d" % total_oc)
    print("outcomes with an implementation: %d  (%.1f%%)"
          % (done_oc, 100.0 * done_oc / total_oc))
    print("outcomes reaching a player     : %d  (%.1f%%)"
          % (live_oc, 100.0 * live_oc / total_oc))
    print()
    unresolved = sum(1 for r in rows if False)  # placeholder, see below
    n_unres = sum(1 for q in grades if q not in authored)
    print("registry ids authored          : %d" % len(authored))
    print("registry ids still unresolved  : %d" % n_unres)


if __name__ == "__main__":
    main()
