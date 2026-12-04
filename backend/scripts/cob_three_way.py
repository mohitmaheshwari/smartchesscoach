"""Three-way agreement: Lichess label x production prover x independent ref.

Ruling A forbids a reference that consumes the production verdict. Step 1
(8a556217a) did exactly that, so its 79.0% / 25.8% / 69.5% are an
AGREEMENT RATE between an external label and production code, not ground
truth.

This measures all three independently and reports the 2x2, so the cells
that matter become visible:

  both agree, label agrees  -> a usable base position
  production fires, ref not -> production may be over-claiming
  ref fires, production not -> production may be missing it
  neither                   -> the theme tag is not a move-level label

Read-only. One JSON out.
"""
import collections
import io
import json
import os
import sys
import time

import chess
from pymongo import MongoClient

sys.path.insert(0, ".")
from cob_reference_motifs import (          # noqa: E402
    reference_fork, reference_alignment, material,
)

sys.path.insert(0, os.environ.get("REPO_BACKEND", "."))
from services.fork_puzzle_proof import verify_created_fork      # noqa: E402
from services.aligned_tactic_puzzle_proof import (              # noqa: E402
    verify_created_alignment,
)

PRODUCTION = {
    "fork": lambda b, m: verify_created_fork(b, m),
    "pin": lambda b, m: verify_created_alignment(b, m, "pin"),
    "skewer": lambda b, m: verify_created_alignment(b, m, "skewer"),
}
REFERENCE = {
    "fork": lambda b, m: reference_fork(b, m),
    "pin": lambda b, m: reference_alignment(b, m, "pin"),
    "skewer": lambda b, m: reference_alignment(b, m, "skewer"),
}

SAMPLE = int(os.environ.get("SAMPLE", "150"))
uri = os.environ.get("CHESSGURU_RO_URI")
out_path = os.environ.get("OUT", "cob_three_way.json")
if not uri:
    sys.exit("CHESSGURU_RO_URI must be set")

db = MongoClient(uri, serverSelectionTimeoutMS=30000)["chess_coach"]
pz = db["lichess_puzzles"]
PROJ = {"_id": 0, "puzzle_id": 1, "fen": 1, "moves": 1, "themes": 1,
        "rating": 1}

result = {"measured": "2026-12-04", "sample_per_motif": SAMPLE, "motifs": {}}

for theme in ("fork", "pin", "skewer"):
    # `.find(...).limit(N)` was the first N documents in natural order, not
    # a sample of the corpus -- a quiet selection bias in every figure the
    # earlier run produced. $sample draws at random.
    rows = list(pz.aggregate([
        {"$match": {"themes": theme}},
        {"$sample": {"size": SAMPLE}},
        {"$project": PROJ},
    ], allowDiskUse=True))
    cell = collections.Counter()
    disagreements = []
    consequence = collections.Counter()
    started = time.time()
    usable = 0

    for p in rows:
        moves = p.get("moves") or []
        if not p.get("fen") or len(moves) < 2:
            continue
        try:
            board = chess.Board(str(p["fen"]))
            setup = chess.Move.from_uci(str(moves[0]))
            if setup not in board.legal_moves:
                continue
            board.push(setup)
            solver = chess.Move.from_uci(str(moves[1]))
            if solver not in board.legal_moves:
                continue
        except Exception:                                  # noqa: BLE001
            continue
        usable += 1

        try:
            prod = PRODUCTION[theme](board, solver) is not None
        except Exception:                                  # noqa: BLE001
            prod = None
        try:
            ref = REFERENCE[theme](board, solver)
        except Exception as exc:                           # noqa: BLE001
            print("   reference raised %s on %s"
                  % (type(exc).__name__, p["puzzle_id"]))
            ref = None

        # The reference's two judgments, read as two fields for EVERY
        # motif. Before 2026-12-04 the fork branch below inferred
        # `wins_material` from `ref is not None`, because reference_fork
        # answered None whenever the fork won nothing. It no longer does --
        # None means only "no double attack" -- so a fork that exists and
        # wins nothing now lands in the mechanism_only row with the pins
        # and skewers, where it belongs. Any fork figure measured with the
        # old shape has to be re-run, not re-quoted.
        ref_mechanism = bool(ref and ref.get("mechanism_truth"))
        ref_wins = bool(ref and ref.get("wins_material"))

        # Production fires on the motif being present; the 2x2 therefore
        # compares like with like, mechanism against mechanism.
        key = "prod=%s ref_mechanism=%s" % (prod, ref_mechanism)
        cell[key] += 1
        if ref_mechanism:
            consequence["mechanism_true"] += 1
            consequence["wins_material" if ref_wins
                        else "mechanism_only_no_material"] += 1
        if prod:
            # The question that produced the 26.6% claim: of the moves
            # production calls a motif, how many win nothing provable?
            consequence["prod_fires_and_wins" if ref_wins
                        else "prod_fires_and_wins_nothing_provable"] += 1
        if bool(prod) != ref_mechanism and len(disagreements) < 12:
            disagreements.append({
                "puzzle_id": p["puzzle_id"],
                "base_fen": board.fen(),
                "solver_move_san": board.san(solver),
                "production_fires": bool(prod),
                "reference_mechanism": ref_mechanism,
                "reference_wins_material": ref_wins,
                "rating": p.get("rating"),
            })

    elapsed = time.time() - started
    result["motifs"][theme] = {
        "sampled": len(rows),
        "replayable": usable,
        "cells": dict(cell),
        "reference_consequence": dict(consequence),
        "disagreement_examples": disagreements,
        "seconds": round(elapsed, 1),
    }
    print("%-7s n=%-4d %s   (%.0fs)"
          % (theme, usable, dict(cell), elapsed))
    if consequence:
        print("        reference says: %s" % dict(consequence))

with io.open(out_path, "w", encoding="utf-8") as fh:
    json.dump(result, fh, indent=1, ensure_ascii=False)
print()
print("wrote", out_path)
