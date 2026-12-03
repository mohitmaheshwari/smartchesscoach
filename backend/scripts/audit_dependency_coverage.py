"""Measure, on real stored moves, which dependency tokens prod can already serve.

The 308-row pack declares Q "to build", OPP "currently absent in stored
engine rows" and DIFF "new/research". One stored move_evaluation turned
out to carry `candidates`, `opp_replies` and a human-policy distribution,
so those three declarations are wrong on at least one row. Coverage over
many rows is what decides whether a detector can rely on them, so it is
counted here rather than argued.

Tight projection only: a game_analyses document can be ~300 KB and must
never be pulled whole.

Read-only. Run locally, never in the prod backend container.
"""
from __future__ import annotations

import collections
import io
import json
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8",
                              errors="replace")

LIMIT = int(os.environ.get("GAMES", "2500"))

# Only the fields each token needs, nothing else.
FIELDS = [
    "is_opponent_move",
    "candidates",            # Q  -- alternative candidate scores
    "opp_replies",           # OPP -- opponent reply evaluated
    "human_policy_top_pct",  # DIFF -- human move probability
    "human_policy_reason",
    "human_policy_top_cp_loss",
    "eval_before", "cp_loss", "best_move_uci", "move_uci",
    "pv_after_best", "mate_info", "is_critical",
]


def main() -> int:
    uri = os.environ.get("CHESSGURU_RO_URI")
    if not uri:
        print("CHESSGURU_RO_URI is not set", file=sys.stderr)
        return 2
    from pymongo import MongoClient
    db = MongoClient(uri, serverSelectionTimeoutMS=30000)["chess_coach"]

    proj = {"_id": 0}
    for f in FIELDS:
        proj["stockfish_analysis.move_evaluations." + f] = 1

    seen_games = 0
    ours = 0
    have = collections.Counter()
    cand_n = collections.Counter()
    opp_n = collections.Counter()
    hp_reason = collections.Counter()

    cur = db.game_analyses.find({}, proj).limit(LIMIT)
    for doc in cur:
        mes = ((doc.get("stockfish_analysis") or {}).get("move_evaluations")
               or [])
        if not mes:
            continue
        seen_games += 1
        for m in mes:
            if m.get("is_opponent_move"):
                continue
            ours += 1
            c = m.get("candidates") or []
            o = m.get("opp_replies") or []
            cand_n[min(len(c), 6)] += 1
            opp_n[min(len(o), 6)] += 1
            if len(c) >= 2:
                have["Q: 2+ scored candidates"] += 1
            if c and all(("eval_cp" in x) for x in c):
                have["Q: every candidate carries eval_cp"] += 1
            if o:
                have["OPP: opponent reply evaluated"] += 1
            if o and all(x.get("move_uci") for x in o):
                have["OPP: reply keyed by UCI"] += 1
            if m.get("human_policy_top_pct") is not None:
                have["DIFF: human_policy_top_pct present"] += 1
            if m.get("human_policy_top_cp_loss") is not None:
                have["DIFF: human_policy_top_cp_loss present"] += 1
            hp_reason[m.get("human_policy_reason") or "(none)"] += 1
            if m.get("pv_after_best"):
                have["line: pv_after_best present"] += 1
            if m.get("mate_info") is not None:
                have["MATE: mate_info present"] += 1

    print("games read %d   our-side moves %d" % (seen_games, ours))
    print()
    print("dependency material actually stored, as a share of our-side moves:")
    for k, v in sorted(have.items(), key=lambda kv: -kv[1]):
        print("  %-42s %7d  %5.1f%%" % (k, v, 100.0 * v / max(ours, 1)))
    print()
    print("candidates per move (0..6+): %s"
          % {k: v for k, v in sorted(cand_n.items())})
    print("opp_replies per move (0..6+): %s"
          % {k: v for k, v in sorted(opp_n.items())})
    print()
    print("human_policy_reason breakdown (why Maia did or did not answer):")
    for k, v in hp_reason.most_common(10):
        print("  %-28s %7d  %5.1f%%" % (k, v, 100.0 * v / max(ours, 1)))

    out = {"generated": "2026-12-03", "games": seen_games, "our_moves": ours,
           "have": dict(have), "candidates_hist": dict(cand_n),
           "opp_replies_hist": dict(opp_n),
           "human_policy_reason": dict(hp_reason)}
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "dep_coverage.json")
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(out, fh, indent=1, ensure_ascii=False)
    print()
    print("wrote %s" % path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
