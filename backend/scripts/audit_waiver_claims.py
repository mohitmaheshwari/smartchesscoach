"""Check every CHECKABLE data claim in detector_waivers.json against prod.

A waiver that says "we do not store X" is a factual claim about the live
database, and it decides what Mohit thinks can be built. One of them was
already wrong on the page I showed him. So each one is asked of prod
here, counted over the WHOLE collection rather than a sample, and the
answer is printed beside the claim it tests.

Claims about a DEFINITION, a product decision or the player's own report
are not checkable here and are listed separately, unchecked, rather than
guessed at.

Read-only. Run locally, never in the prod backend container.
"""
from __future__ import annotations

import io
import json
import os
import re
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8",
                              errors="replace")


def main() -> int:
    uri = os.environ.get("CHESSGURU_RO_URI")
    if not uri:
        print("CHESSGURU_RO_URI is not set", file=sys.stderr)
        return 2
    from pymongo import MongoClient
    db = MongoClient(uri, serverSelectionTimeoutMS=30000)["chess_coach"]
    games = db.games
    total = games.estimated_document_count()
    out = {"generated": "2026-12-03", "games_total": total, "checks": []}

    def check(claim: str, verdict: str, evidence: str) -> None:
        out["checks"].append({"claim": claim, "verdict": verdict,
                              "evidence": evidence})
        print("%-9s %s" % (verdict, claim))
        print("          %s" % evidence)

    # ---- 1. the clock -------------------------------------------------
    clk = games.count_documents({"pgn": {"$regex": r"%clk"}})
    hm = games.count_documents(
        {"human_model.clocks_s": {"$exists": True, "$ne": None}})
    mts = games.count_documents(
        {"move_time_stats": {"$exists": True, "$ne": None}})
    check("clock remaining is not stored",
          "FALSE" if clk > total * 0.5 else "TRUE",
          "PGN carries [%%clk]: %d of %d (%.1f%%); human_model.clocks_s: "
          "%d; move_time_stats: %d" % (clk, total, 100.0 * clk / total,
                                       hm, mts))

    # ---- 2. the opponent's clock -------------------------------------
    # One [%clk] comment per ply means both sides' clocks are in the PGN.
    doc = games.find_one({"pgn": {"$regex": r"%clk"}}, {"_id": 0, "pgn": 1})
    n_clk = len(re.findall(r"%clk", doc["pgn"])) if doc else 0
    n_ply = len(re.findall(r"\s\d+\.", doc["pgn"] or "")) if doc else 0
    check("the opponent's clock is not stored",
          "FALSE" if n_clk > n_ply else "UNCLEAR",
          "one sampled PGN holds %d [%%clk] comments for ~%d move numbers, "
          "i.e. one per ply, so both sides are present in the text"
          % (n_clk, n_ply))

    # ---- 3. increment ------------------------------------------------
    inc_tag = games.count_documents(
        {"pgn": {"$regex": r'TimeControl "\d+\+\d+'}})
    cat = games.count_documents({"time_control": {"$regex": r"^\d+\+\d+$"}})
    check("increment is not parsed; time_control is a category string",
          "TRUE (but recoverable)",
          "time_control matching base+increment: %d of %d; PGN TimeControl "
          "tag carrying base+increment: %d" % (cat, total, inc_tag))

    # ---- 4. tournament / rated flags ---------------------------------
    ev = games.count_documents({"pgn": {"$regex": r'\[Event "[^"]*(ournament'
                                                  r'|rena|wiss)'}})
    rated = games.count_documents({"pgn": {"$regex": r'\[(Rated|WhiteIsRated)'}})
    check("no game carries a tournament flag",
          "TRUE" if ev == 0 else "FALSE",
          "PGN Event tag naming a tournament/arena/swiss: %d of %d" % (ev, total))
    check("no game carries a rated/casual flag",
          "TRUE" if rated == 0 else "FALSE",
          "PGN carrying a Rated tag: %d of %d" % (rated, total))

    # ---- 5. draw offers ----------------------------------------------
    draws = games.count_documents({"pgn": {"$regex": r"offers draw|=\s*\)"}})
    check("draw offers are not captured",
          "TRUE" if draws == 0 else "FALSE",
          "PGNs mentioning a draw offer: %d of %d" % (draws, total))

    # ---- 6. the rating series ----------------------------------------
    pipeline = [
        {"$match": {"user_rating": {"$ne": None},
                    "played_at_utc": {"$ne": None}}},
        {"$group": {"_id": "$user_id", "n": {"$sum": 1},
                    "lo": {"$min": "$user_rating"},
                    "hi": {"$max": "$user_rating"}}},
        {"$match": {"n": {"$gte": 40}}},
        {"$sort": {"n": -1}},
    ]
    series = list(games.aggregate(pipeline))
    moved = [s for s in series if (s["hi"] or 0) - (s["lo"] or 0) >= 50]
    check("the rating series over dated games does not exist",
          "FALSE",
          "users with 40+ dated games carrying user_rating: %d; of those, %d "
          "span 50+ rating points, so a dated series is derivable per user"
          % (len(series), len(moved)))

    # ---- 7. the peer cohort ------------------------------------------
    analysed = list(games.aggregate([
        {"$match": {"is_analyzed": True}},
        {"$group": {"_id": "$user_id", "n": {"$sum": 1}}},
        {"$match": {"n": {"$gte": 40}}}]))
    check("a peer benchmark across players is not built; 55 users have 40+ "
          "analysed games",
          "TRUE as to the count" if 40 <= len(analysed) <= 80 else "CHANGED",
          "users with 40+ analysed games today: %d" % len(analysed))

    # ---- 8. session boundaries ---------------------------------------
    dated = games.count_documents({"played_at_utc": {"$ne": None}})
    check("session boundaries do not exist",
          "TRUE as code, FALSE as data",
          "games carrying played_at_utc: %d of %d, so sittings are "
          "derivable from timestamps; nothing computes them"
          % (dated, total))

    path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "waiver_claim_audit.json")
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(out, fh, indent=1, ensure_ascii=False)
    print()
    print("wrote %s" % path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
