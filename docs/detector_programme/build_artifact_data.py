"""Merge the catalogue, my readings and the real build status into one JSON.

Feeds the review artifact Mohit asked for on 2026-11-30. Three sources, no
retyping: the canonical CSV supplies FIRE and MUST NOT FIRE, my_readings.py
supplies my understanding of the 398 rows outside the conditioned-rate set,
and conditioned_rate_definitions.py supplies both reading AND status for the
other 125.
"""

import csv
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(ROOT, "backend"))
sys.path.insert(0, HERE)

from my_readings import READINGS                                # noqa: E402
from data.conditioned_rate_definitions import BY_ID             # noqa: E402

CSV_PATH = os.path.join(ROOT, "backend", "data", "detector_catalogue_v1.csv")

# Where a real implementation exists today, and what it is. Anything not
# listed here has no detector code at all -- which is the honest default for
# most of the catalogue.
#
# VALIDATED means recall was measured against labels ChessGuru did not
# write (Lichess puzzle themes, 2026-11-30). PARTIAL means code exists but
# has never been validated, or is held off every surface by
# RUNTIME_UNVALIDATED.
BUILD = {
    # validated against independent labels
    "CG-09-01": ("VALIDATED", "tactic_opportunity.mate_in_one_moves. 100% "
                 "recall on 1,200 Lichess mateIn1 puzzles; 0% on mateIn2."),
    "CG-20-03": ("VALIDATED", "tactic_opportunity.free_material_moves. "
                 "96.1% recall on Lichess hangingPiece; 0.8% on sacrifice."),
    "CG-08-01": ("VALIDATED", "tactic_opportunity.fork_moves with a 3-ply "
                 "board proof. 63.8% recall on the solver's own move, "
                 "91.1% including deeper in the line; 3.0% on skewers. The "
                 "fork code is shared by CG-08-01 to CG-08-06."),
    "CG-08-09": ("VALIDATED", "tactic_opportunity.skewer_moves, payoff "
                 "restricted to the alignment's own squares. 48.5% / 81.8% "
                 "recall; 1.4% on Lichess pins. Abstains rather than "
                 "denying when 3 plies cannot settle it (72.6% abstain)."),

    # code exists, never validated
    "CG-08-02": ("PARTIAL", "shape_detectors.detect_pawn_fork, plus the "
                 "shared fork proof. No independent recall measured."),
    "CG-08-03": ("PARTIAL", "shape_detectors.detect_queen_fork."),
    "CG-08-04": ("PARTIAL", "shape_detectors.detect_bishop_fork."),
    "CG-08-05": ("PARTIAL", "shape_detectors.detect_rook_fork."),
    "CG-08-07": ("PARTIAL", "shape_detectors.detect_pin. The registry id "
                 "gap:missed_tactic:missed_pin was classified SEMANTICALLY "
                 "INCORRECT on 2026-11-30 and needs rebuilding, with "
                 "absolute and relative pins as separate outcomes."),
    "CG-08-08": ("PARTIAL", "same detect_pin code as CG-08-07, which is "
                 "the defect: the two are not separated today."),
    "CG-08-10": ("PARTIAL", "shape_detectors.detect_hidden_attack."),
    "CG-08-13": ("PARTIAL", "shape_detectors.detect_double_attack_line."),
    "CG-08-17": ("PARTIAL", "shape_detectors.detect_tired_defender."),
    "CG-08-18": ("PARTIAL", "shape_detectors.detect_remove_the_guard."),
    "CG-08-20": ("PARTIAL", "shape_detectors.detect_in_between_move."),
    "CG-08-21": ("PARTIAL", "shape_detectors.detect_clearance_for_attack "
                 "and detect_clearance_then_check."),
    "CG-08-24": ("PARTIAL", "shape_detectors.detect_no_safe_square and "
                 "brain:trapped_piece_detector -- the latter is in "
                 "RUNTIME_UNVALIDATED and has never stored output."),
    "CG-08-25": ("PARTIAL", "shape_detectors.detect_free_piece."),
    "CG-08-35": ("PARTIAL", "shape_detectors.detect_back_rank_trap."),
    "CG-09-06": ("PARTIAL", "shape_detectors.detect_knight_mate."),
    "CG-09-17": ("PARTIAL", "shape_detectors.detect_h7_attack."),
    "CG-09-19": ("PARTIAL", "shape_detectors.detect_queen_knight_mate."),
    "CG-11-07": ("PARTIAL", "shape_detectors.detect_strong_knight_square."),
    "CG-11-08": ("PARTIAL", "shape_detectors.detect_open_long_line and "
                 "detect_long_diagonal_bishop."),
    "CG-12-17": ("PARTIAL", "shape_detectors.detect_king_pawn_lifted and "
                 "detect_pawn_hole_fianchetto."),
    "CG-12-18": ("PARTIAL", "shape_detectors.detect_weak_squares."),
    "CG-20-01": ("PARTIAL", "three implementations and no single owner: "
                 "shape_detectors.detect_free_piece, "
                 "brain:hanging_piece_detector (RUNTIME_UNVALIDATED, never "
                 "stored output), and the piece_safety cognitive gap."),
    "CG-20-02": ("PARTIAL", "shape_detectors.detect_free_pawn."),
    "CG-07-02": ("PARTIAL", "the piece_safety cognitive gap, which is "
                 "assigned downstream of cp_loss and so cannot slice the "
                 "position before the move."),
    "CG-10-07": ("PARTIAL", "concept detectors trap_* and "
                 "defend_fried_liver. Fired a miss at 49cp on 2026-11-30, "
                 "below any mistake floor, because 43 of the 48 concept "
                 "detectors do not accept cp_loss at all."),
    "CG-10-09": ("PARTIAL", "concept detector coached_development. "
                 "Validated 2026-11-30 and FAILED: of 24 misses, 63% "
                 "carried a cognitive_gap unrelated to development "
                 "(king_safety 8, piece_safety 7). Held off every surface."),
    "CG-10-13": ("PARTIAL", "concept detector opening_castling. 5 misses, "
                 "2 of 5 consistent with the move's own gap. Sample far "
                 "too small."),
    "CG-10-15": ("PARTIAL", "concept detector opening_center. 13 misses, "
                 "85% consistent -- the most promising of the 48, still "
                 "unvalidated and held off every surface."),
    "CG-14-01": ("PARTIAL", "concept detector endgame_opposition. 2 misses "
                 "total. Ungated: it can emit a miss with no mistake "
                 "floor."),
    "CG-14-36": ("PARTIAL", "concept detector "
                 "endgame_king_centralization. 8 misses, 63% consistent."),
    "CG-23-01": ("PARTIAL", "the puzzle_attempts collection records "
                 "solves, but it holds 838 rows in total, so nothing is "
                 "measurable per player yet."),
    "CG-23-02": ("PARTIAL", "same puzzle_attempts collection; first versus "
                 "assisted attempts are not distinguished."),
}

# The 20 endgame_curriculum concept detectors exist and were silent on all
# 4,457 user moves of a 120-game sample -- genuine abstention, wrong corpus.
for _id in ("CG-14-04", "CG-14-05", "CG-14-11", "CG-14-12", "CG-14-13",
            "CG-14-22", "CG-14-23", "CG-14-24", "CG-14-34", "CG-14-40"):
    BUILD.setdefault(_id, ("PARTIAL",
                           "one of the 20 endgame_curriculum__* concept "
                           "detectors. All 20 were invoked 4,457 times on a "
                           "120-game sample and never fired -- genuine "
                           "abstention, because a mixed-play corpus is the "
                           "wrong instrument. Needs targeted fixtures."))

STATUS_MEANING = {
    "VALIDATED": "Built, and recall measured against labels we did not write.",
    "PARTIAL": "Code exists but has never been validated, or is held off every surface.",
    "READY": "Runs on the conditioned-rate engine today.",
    "OBSERVATION": "Reports a summary rather than a diagnosis, by contract.",
    "EPISODE": "Runs on the evaluation-episode engine today.",
    "PRIMITIVE": "Needs one chess classification we do not store.",
    "SESSION": "Needs a game-level or session-level sequence we have not built.",
    "DATA": "Needs data we do not capture.",
    "COMPOSITE": "Combines other detectors, so it waits on its inputs.",
    "NOT BUILT": "No detector code exists for this at all.",
}


# What is each detector actually WAITING ON? Measured 2026-11-30, not
# guessed: no .rtbw/.rtbz file exists on this machine or the prod box, and
# 0 of 5,436 user_concept_understanding rows have ever been marked mastered
# (mastered_at is null everywhere).
RUNS_STATUSES = {"READY", "OBSERVATION", "EPISODE", "VALIDATED"}

BLOCKER_BY_CATEGORY = {
    "Endgame skills":
        "SYZYGY. Needs an exact adjudicator to say whether a position was "
        "won, drawn or thrown away. No tablebase file exists on this "
        "machine or the prod box, so these cannot start at all.",
    "Training effectiveness":
        "PRODUCT, not algorithm. Needs a before/after on training, and 0 "
        "of 5,436 user_concept_understanding rows have ever been marked "
        "mastered.",
    "Rating and development":
        "PRODUCT. Needs a rating series over time: a data-capture "
        "question before it is a detector.",
    "Judgment":
        "DEFINITION. No board fact decides this, so my reading would BE "
        "the specification and I would be marking my own homework. Needs "
        "Mohit's correction before any code.",
    "Planning and adaptability":
        "DEFINITION. Nothing on the board settles whether a plan was "
        "good, so the standard has to come from Mohit.",
    "Self-awareness and metacognition":
        "DEFINITION. Measures what the player knew about his own play, "
        "which no position proves.",
    "Composite profiles (multi-signal only)":
        "DOWNSTREAM. Combines other detectors by definition, so it waits "
        "on its inputs and cannot be built earlier.",
    "Calculation":
        "DEFINITION, then board. I can propose a reading from engine "
        "lines and depth, but it needs Mohit's steer on what counts as a "
        "calculation failure rather than a knowledge gap.",
    "Risk-taking and playing personality":
        "DEFINITION, then board. Risk is a preference, not an error, so "
        "the standard is a product decision first.",
}
BOARD_BLOCKER = (
    "BOARD-PROVABLE. Needs its own prover: a fact established on the "
    "board, engine-checked, with recall measured against labels we did "
    "not write. No external blocker -- this is throughput. Fork and "
    "skewer, the two done properly, each took about a day.")


def blocker_for(category, status, note, confound):
    """One line saying what this detector is waiting on."""
    if status in RUNS_STATUSES:
        if confound:
            return ("RUNS, but a rival explanation its own contract names "
                    "is not excluded yet.")
        return "RUNS today."
    if status == "PARTIAL":
        return ("BUILT BUT UNPROVEN. Code exists and has never been "
                "validated, or is held off every surface. " + (note or ""))
    if status in ("PRIMITIVE", "SESSION", "DATA", "COMPOSITE"):
        return note or ("Blocked on a named prerequisite (%s)." % status)
    return BLOCKER_BY_CATEGORY.get(category, BOARD_BLOCKER)


# The one-word answer to "what is this waiting on", so the page can group
# by it without parsing prose in the browser.
def bucket_for(category, status, confound):
    if status in RUNS_STATUSES:
        return "confounded" if confound else "runs"
    if status == "PARTIAL":
        return "unproven"
    if status in ("PRIMITIVE", "SESSION", "DATA", "COMPOSITE"):
        return "prerequisite"
    if category == "Endgame skills":
        return "tablebase"
    if category in ("Training effectiveness", "Rating and development"):
        return "product"
    if category == "Composite profiles (multi-signal only)":
        return "downstream"
    if category in ("Judgment", "Planning and adaptability",
                    "Self-awareness and metacognition", "Calculation",
                    "Risk-taking and playing personality"):
        return "definition"
    return "board"


def main():
    rows = list(csv.DictReader(io.open(CSV_PATH, encoding="utf-8-sig")))
    assert len(rows) == 523, len(rows)
    out = []
    missing = []
    for r in rows:
        did = r["detector_id"]
        crd = BY_ID.get(did)
        if crd is not None:
            reading = crd.sentence
            status = crd.status
            note = crd.blocker or ""
            confound = crd.confound or ""
        else:
            reading = READINGS.get(did, "")
            if not reading:
                missing.append(did)
            built = BUILD.get(did)
            status = built[0] if built else "NOT BUILT"
            note = built[1] if built else ""
            confound = ""
        out.append({
            "id": did,
            "category": r["category"],
            "name": r["detector"],
            "fire": r["fire_or_qualifying_observation"],
            "never": r["must_not_fire"],
            "reading": reading,
            "status": status,
            "note": note,
            "confound": confound,
            "blocker": blocker_for(r["category"], status, note, confound),
            "bucket": bucket_for(r["category"], status, confound),
        })
    assert not missing, "no reading written for: %s" % missing[:10]

    cats = []
    seen = set()
    for row in out:
        if row["category"] not in seen:
            seen.add(row["category"])
            cats.append(row["category"])

    payload = {"detectors": out, "categories": cats,
               "status_meaning": STATUS_MEANING}
    dest = os.path.join(HERE, "artifact_data.json")
    io.open(dest, "w", encoding="utf-8").write(
        json.dumps(payload, ensure_ascii=False, separators=(",", ":")))
    import collections
    c = collections.Counter(row["status"] for row in out)
    print("wrote %s  (%d detectors, %d categories, %.0f KB)"
          % (dest, len(out), len(cats), os.path.getsize(dest) / 1024.0))
    for k, v in c.most_common():
        print("   %-12s %3d" % (k, v))


if __name__ == "__main__":
    main()
