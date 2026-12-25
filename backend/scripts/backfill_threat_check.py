"""
Store the threat-call engine facts (services/threat_check.py) on old analyses.

New games get them from the analysis worker. A game analysed before v29 has no
`threat_check` on its move rows, so after a re-derive its threat flags are
simply not judged (never "missed"). This script fills them in, so the re-derive
(scripts/backfill_move_observations.py, schema v29) can call them.

SAFE-BY-DEFAULT:
  - Default = DRY-RUN: counts the rows it would annotate, writes nothing.
  - --apply writes stockfish_analysis.move_evaluations back, one game at a time.
  - Resumable: every student row gets threat_check (facts, or {"none": True}
    when there is no threat), and a game whose rows are all done is skipped.
  - Undo: only the threat_check key is added to each row, nothing else moves:
      db.game_analyses.update_many({}, {"$unset":
          {"stockfish_analysis.move_evaluations.$[].threat_check": ""}})
  - --user-id limits the run to one user; --limit N to N analyses.

Order for a rebuild (each step needs Mohit's OK on prod):
    python scripts/backfill_threat_check.py --user-id <id>            # dry run
    python scripts/backfill_threat_check.py --all --apply --confirm threat-check-v1
    python scripts/backfill_move_observations.py --all --apply --confirm phase8-observations
"""
import argparse
import os
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from pymongo import MongoClient  # noqa: E402

from services.threat_check import annotate_game, needs_facts  # noqa: E402

CONFIRM = "threat-check-v1"


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--apply", action="store_true", help="Write to MongoDB. Default = dry-run.")
    target = p.add_mutually_exclusive_group(required=True)
    target.add_argument("--user-id", default=None)
    target.add_argument("--all", action="store_true", dest="all_users")
    p.add_argument("--limit", type=int, default=0)
    p.add_argument("--confirm", default=None, help=f"Required with --apply: {CONFIRM}")
    args = p.parse_args()
    if args.apply and args.confirm != CONFIRM:
        p.error(f"--apply needs --confirm {CONFIRM}")

    import chess.engine
    from config import ANALYSIS_STOCKFISH_PATH

    db = MongoClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))[
        os.environ.get("DB_NAME", "chess_coach")]
    query = {"user_id": args.user_id} if args.user_id else {}
    games = {g["game_id"]: g.get("user_color") for g in db.games.find(
        query, {"_id": 0, "game_id": 1, "user_color": 1})}
    cursor = db.game_analyses.find(
        {**query, "game_id": {"$in": list(games)}},
        {"_id": 0, "game_id": 1, "user_id": 1, "stockfish_analysis.move_evaluations": 1,
         "stockfish_analysis.opponent_move_evaluations": 1})
    if args.limit:
        cursor = cursor.limit(args.limit)
    seen = annotated_games = rows = 0
    engine = chess.engine.SimpleEngine.popen_uci(ANALYSIS_STOCKFISH_PATH)
    try:
        for analysis in cursor:
            seen += 1
            colour = games.get(analysis["game_id"])
            sa = analysis.get("stockfish_analysis") or {}
            moves = sa.get("move_evaluations") or []
            if colour not in ("white", "black") or not needs_facts(moves, colour):
                continue                  # resumable: a finished game is skipped
            n = annotate_game(moves, sa.get("opponent_move_evaluations") or [], colour, engine)
            rows += n
            annotated_games += 1
            if args.apply:                # also stores the "none" markers, so a rerun skips it
                db.game_analyses.update_one(
                    {"game_id": analysis["game_id"], "user_id": analysis["user_id"]},
                    {"$set": {"stockfish_analysis.move_evaluations": moves}})
    finally:
        engine.quit()
    mode = "APPLIED" if args.apply else "DRY-RUN"
    print(f"{mode}: analyses read {seen}, games annotated {annotated_games}, rows with facts {rows}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
