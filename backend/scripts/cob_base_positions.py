"""Counterfactual Opportunity Benchmark, step 1: VERIFIED base positions.

The ruling's first and sharpest constraint: "A puzzle theme is not
automatically a move-level motif label." So before any counterfactual can
be constructed, each base position must have BOTH the motif and its
occurrence point verified -- not merely a theme tag on the puzzle.

Lichess puzzle geometry (verified previously, 500/0): `fen` is the position
before the opponent's setup move, `moves[0]` is that opponent move, and
`moves[1]` is the SOLVER's first move. So the solver faces
board(fen).push(moves[0]), and the motif, if the theme is honest, is
created by moves[1].

This script measures the gap between the tag and the move-level truth, per
motif, using the independent provers that already exist:
    services/fork_puzzle_proof.verify_created_fork
    services/aligned_tactic_puzzle_proof.verify_created_alignment(kind=)

Output: for each motif, the verified base set, and the theme-only residue
that must NOT be treated as ground truth.

Read-only. Writes one JSON file.
"""
import collections
import io
import json
import os
import sys

import chess
from pymongo import MongoClient

sys.path.insert(0, os.getcwd())
from services.fork_puzzle_proof import verify_created_fork  # noqa: E402
from services.aligned_tactic_puzzle_proof import (  # noqa: E402
    verify_created_alignment,
)

# Lichess theme -> (how to prove it at move level)
MOTIFS = {
    "fork": lambda b, m: verify_created_fork(b, m),
    "pin": lambda b, m: verify_created_alignment(b, m, "pin"),
    "skewer": lambda b, m: verify_created_alignment(b, m, "skewer"),
}

def _standing_anchor(board: chess.Board, theme: str) -> str:
    """Was the motif already on the board before the solver moved?

    Distinguishes the two events one Lichess theme covers. Only the
    alignment motifs are separable this way with what exists today; a fork
    has no standing-alignment analogue here, so it reports `unknown` rather
    than borrowing an answer.
    """
    if theme not in ("pin", "skewer"):
        return "unknown"
    try:
        from services.aligned_tactic_puzzle_proof import _ray_alignments
        for side in (board.turn, not board.turn):
            for value in _ray_alignments(board, side).values():
                if value.get("kind") == theme:
                    return "already_standing"
    except Exception:                                          # noqa: BLE001
        return "unknown"
    return "neither"


SAMPLE = int(os.environ.get("SAMPLE", "400"))
uri = os.environ.get("CHESSGURU_RO_URI")
out_path = os.environ.get("OUT", "cob_base.json")
if not uri:
    sys.exit("CHESSGURU_RO_URI must be set")

db = MongoClient(uri, serverSelectionTimeoutMS=30000)["chess_coach"]
pz = db["lichess_puzzles"]

PROJ = {"_id": 0, "puzzle_id": 1, "fen": 1, "moves": 1, "themes": 1,
        "rating": 1, "popularity": 1, "nb_plays": 1}

result = {"measured": "2026-12-04", "sample_per_motif": SAMPLE, "motifs": {}}

for theme, prove in MOTIFS.items():
    total_tagged = pz.count_documents({"themes": theme}, limit=5000000)
    rows = list(pz.find({"themes": theme}, PROJ).limit(SAMPLE))
    verified, theme_only, unusable = [], [], []
    reasons = collections.Counter()
    anchors = collections.Counter()

    for p in rows:
        moves = p.get("moves") or []
        fen = p.get("fen")
        if not fen or len(moves) < 2:
            unusable.append(p["puzzle_id"])
            reasons["fewer than two plies or no fen"] += 1
            continue
        try:
            board = chess.Board(str(fen))
            setup = chess.Move.from_uci(str(moves[0]))
            if setup not in board.legal_moves:
                unusable.append(p["puzzle_id"])
                reasons["setup move illegal in the stored fen"] += 1
                continue
            board.push(setup)
            solver = chess.Move.from_uci(str(moves[1]))
            if solver not in board.legal_moves:
                unusable.append(p["puzzle_id"])
                reasons["solver move illegal after the setup move"] += 1
                continue
        except Exception as exc:                               # noqa: BLE001
            unusable.append(p["puzzle_id"])
            reasons["could not replay: %s" % type(exc).__name__] += 1
            continue

        try:
            proof = prove(board, solver)
        except Exception as exc:                               # noqa: BLE001
            proof = None
            reasons["prover raised: %s" % type(exc).__name__] += 1

        rec = {
            "puzzle_id": p["puzzle_id"],
            # The position the SOLVER actually faces. This, not the stored
            # fen, is the base position for every counterfactual.
            "base_fen": board.fen(),
            "solver_move_uci": solver.uci(),
            "solver_move_san": board.san(solver),
            "rating": p.get("rating"),
            "themes": p.get("themes") or [],
            "line_after": [str(x) for x in moves[1:]],
        }
        if proof:
            rec["anchor"] = "initiation"       # the solver CREATES the motif
            rec["proof"] = {k: str(v)[:120] for k, v in
                            (proof.items() if isinstance(proof, dict) else [])}
            verified.append(rec)
        else:
            # Measured 2026-12-04 and the reason `pin` verifies at only
            # 25.8%: of 400 pin-tagged puzzles, 103 have the solver CREATE
            # the pin and 237 have a pin ALREADY STANDING -- the puzzle is
            # about exploiting it. One Lichess theme, two different events,
            # which is why the ruling says "occurrence OR INITIATION point".
            # They need separate ground truth: "he could have created one
            # and did not" is a different claim from "one was there and he
            # failed to use it", and a benchmark that mixed them would
            # grade a detector against the wrong question.
            rec["anchor"] = _standing_anchor(board, theme)
            theme_only.append(rec)
            anchors[rec["anchor"]] += 1

    result["motifs"][theme] = {
        "tagged_in_corpus": total_tagged,
        "sampled": len(rows),
        "verified_at_move_level": len(verified),
        "theme_only_not_ground_truth": len(theme_only),
        "unusable": len(unusable),
        "unusable_reasons": dict(reasons),
        # The split that matters: one theme, two different events.
        "rejected_by_anchor": dict(anchors),
        "verified_rate": (round(100.0 * len(verified) / max(len(rows), 1), 1)),
        "base_positions": verified,
        "rejected": [r["puzzle_id"] for r in theme_only],
    }
    m = result["motifs"][theme]
    print("%-8s tagged %7d | sampled %4d -> verified %4d (%.1f%%), "
          "theme-only %4d, unusable %3d"
          % (theme, m["tagged_in_corpus"], m["sampled"],
             m["verified_at_move_level"], m["verified_rate"],
             m["theme_only_not_ground_truth"], m["unusable"]))
    for k, v in anchors.most_common():
        print("           not initiation: %-16s %d" % (k, v))
    for k, v in reasons.most_common(3):
        print("           UNUSABLE: %s x%d" % (k, v))

with io.open(out_path, "w", encoding="utf-8") as fh:
    json.dump(result, fh, indent=1, ensure_ascii=False)
print()
print("wrote", out_path)
print("TOTAL verified base positions:",
      sum(m["verified_at_move_level"] for m in result["motifs"].values()))
