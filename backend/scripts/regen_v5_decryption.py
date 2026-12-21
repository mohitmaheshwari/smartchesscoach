"""
Re-run V5 decryption on every analyzed game and overwrite the stored
decryption_v5_data. Use after shipping fixes to extract_plan_from_pv,
the vacuous detector, or any other V5 generation logic, so reviewers
(Parth, Mohit) see the CURRENT output of the pipeline instead of stale
data baked in days ago.

Run inside the backend container:
    python scripts/regen_v5_decryption.py                      # all games
    python scripts/regen_v5_decryption.py --limit 20           # first N
    python scripts/regen_v5_decryption.py --user-id <uid>      # one owner
    python scripts/regen_v5_decryption.py --since-days 30      # recent only
    python scripts/regen_v5_decryption.py --dry-run            # no DB writes

Behaviour:
  - Iterates `games` where is_analyzed=true (filters apply on top)
  - Loads pgn from games + move_evaluations from
    game_analyses.stockfish_analysis.move_evaluations
  - Runs generate_game_decryption_v5 fresh
  - Writes the result to game_analyses.decryption_v5_data
  - Updates game_analyses.decryption_v5_regen_at timestamp
  - Skips games the script just regenerated (--skip-recent-hours)
  - Rebuilds game_teaching_plan, which quotes the cards
  - Writes no learning events, and asks for no polish unless --llm-polish is given

What this does NOT refresh: truth_line, player_decryption, decryption_block and
habits_report. They are made from the cards too, and the game page rebuilds
them only when it rebuilds the cards itself. After this script the version is
current, so the page keeps the OLD ones. Opening a game needs no script at all:
routes/coach.py rebuilds a card below V5_COACHING_VERSION by itself.

Skipping logic mirrors batch_voice_regen.py so you can re-run safely
without redoing the whole DB if the script crashed mid-run.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
import time
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Optional

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from dotenv import load_dotenv
load_dotenv(BACKEND_DIR / ".env")

from motor.motor_asyncio import AsyncIOMotorClient

MONGO_URL = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
DB_NAME = os.environ.get("DB_NAME", "chess_coach")


async def main():
    p = argparse.ArgumentParser()
    p.add_argument("--limit", type=int, default=0,
                   help="Process only first N games (0 = all).")
    p.add_argument("--user-id", default=None,
                   help="Only games for this user_id.")
    p.add_argument("--since-days", type=int, default=0,
                   help="Only games imported in the last N days (0 = all).")
    p.add_argument("--skip-recent-hours", type=int, default=0,
                   help="Skip games whose decryption_v5_regen_at is < N hours old.")
    p.add_argument("--dry-run", action="store_true",
                   help="Run V5 generation but don't write anything to MongoDB.")
    p.add_argument("--game-id", default=None,
                   help="Regenerate just this game (overrides other filters).")
    p.add_argument("--llm-polish", action="store_true",
                   help="Call the v67 LLM polish layer during the re-render. "
                        "OFF by default: it makes one network call per mistake "
                        "card, has no timeout, and produced a polished caption "
                        "on 7 of 3,770 stored cards (0.2%). Leaving it on made "
                        "one 42-move game take 47 minutes at 0.7%% CPU -- the "
                        "process was idle, waiting on calls that return "
                        "nothing. Pass this only when measuring the layer "
                        "itself.")
    p.add_argument("--skip-stockfish-candidates", action="store_true",
                   help="Skip the per-mistake Stockfish call that fetches top-3 "
                        "alternative moves. ~20x faster but the 'Better Approach' "
                        "field will only show best_move (no alternatives). Use "
                        "this for bulk backfills when you mostly care about "
                        "template/filter improvements.")
    args = p.parse_args()

    client = AsyncIOMotorClient(MONGO_URL)
    db = client[DB_NAME]

    # Build filter for `games` collection
    flt = {"is_analyzed": True}
    if args.game_id:
        flt = {"game_id": args.game_id}
    else:
        if args.user_id:
            flt["user_id"] = args.user_id
        if args.since_days > 0:
            cutoff = datetime.now(timezone.utc) - timedelta(days=args.since_days)
            flt["imported_at"] = {"$gte": cutoff.isoformat()}

    cursor = db.games.find(flt, {"_id": 0}).sort("imported_at", -1)
    if args.limit > 0:
        cursor = cursor.limit(args.limit)

    if args.limit > 0:
        games = await cursor.to_list(args.limit)
    else:
        # No cap when no --limit was asked for. This used to be
        # `to_list(10000)`, which silently processed 10,000 of the 17,667
        # analyzed games and reported "Found 10000 game(s) to process" as
        # though that were all of them. Worse, the sort above is
        # imported_at DESCENDING, so the 7,667 it dropped were the OLDEST --
        # exactly the stalest captions the re-render exists to refresh.
        # Caught 2026-10-01 mid-run by reading the log's own "Found" line
        # against a count of the collection.
        games = await cursor.to_list(await db.games.count_documents(flt))

    if not games:
        print("No games match the filters.")
        client.close()
        return 0

    print(f"Found {len(games)} game(s) to process.")
    print(f"  dry_run={args.dry_run}  skip_recent_hours={args.skip_recent_hours}")
    print()

    # Lazy import — heavy module
    from services import game_decryption_v5_service as v5_mod
    from services.game_decryption_v5_service import (
        V5_COACHING_VERSION,
        generate_game_decryption_v5,
    )

    # When --skip-stockfish-candidates, monkey-patch _get_stockfish_candidates
    # to a no-op coroutine that returns []. V5 handles empty candidates
    # gracefully — "Better Approach" falls back to best_move only.
    if args.skip_stockfish_candidates:
        async def _noop_candidates(*_a, **_kw):
            return []
        v5_mod._get_stockfish_candidates = _noop_candidates
        print("[INFO] --skip-stockfish-candidates: top-3 alternative-move lookup disabled.")
        print("       Backfill will be ~20x faster but 'Better Approach' won't include alternatives.\n")

    total = len(games)
    n_regenerated = 0
    n_skipped_recent = 0
    n_skipped_no_data = 0
    n_failed = 0
    n_dry = 0

    skip_cutoff: Optional[datetime] = None
    if args.skip_recent_hours > 0:
        skip_cutoff = datetime.now(timezone.utc) - timedelta(hours=args.skip_recent_hours)

    t0 = time.time()
    for i, game in enumerate(games, 1):
        game_id = game.get("game_id")
        user_id = game.get("user_id") or "unknown"
        analysis = await db.game_analyses.find_one({"game_id": game_id}, {"_id": 0})
        if not analysis:
            n_skipped_no_data += 1
            continue

        # Skip if recently regenerated
        if skip_cutoff is not None:
            regen_at = analysis.get("decryption_v5_regen_at")
            if regen_at:
                if isinstance(regen_at, str):
                    try:
                        regen_at = datetime.fromisoformat(regen_at.replace("Z", "+00:00"))
                    except Exception:
                        regen_at = None
                if regen_at and regen_at >= skip_cutoff:
                    n_skipped_recent += 1
                    continue

        pgn = game.get("pgn") or ""
        sf = analysis.get("stockfish_analysis") or {}
        move_evaluations = sf.get("move_evaluations") or []
        user_color = (game.get("user_color") or "white").lower()

        if not pgn or not move_evaluations:
            n_skipped_no_data += 1
            continue

        teaching_plan: dict = {}
        try:
            decryption = await generate_game_decryption_v5(
                pgn=pgn,
                user_color=user_color,
                move_evaluations=move_evaluations,
                user_id=user_id,
                db=db,
                # Without this the generator logs "game_id=None -- authored
                # caption overrides lookup will be silently skipped for every
                # move in this game" and regenerates straight over them. There
                # are 190 authored captions across 29 games, and this script's
                # whole job is to rewrite every analyzed game, so a full run
                # discarded all of them -- hand-written coaching prose like
                # "the whole point of gambiting the f pawn was to push the e
                # pawn, but black misses it" replaced by generated text.
                #
                # Measured on the same 10 games with and without it: passing
                # game_id turns 7-better/9-worse into 12-better/5-worse, so
                # this one argument was the difference between a re-render
                # that improves the corpus and one that damages it.
                game_id=game_id,
                # Default OFF -- see --llm-polish. A re-render reads stored
                # engine truth; it should not be making network calls.
                allow_llm_polish=bool(args.llm_polish),
                # Defaults to ON in the generator: a re-render would count each
                # lesson as shown again and replace the game's event log. The
                # page's own rebuild (routes/coach.py) turns it off too.
                persist_learning_side_effects=False,
                game_teaching_plan_output=teaching_plan,
            )
        except Exception as exc:
            print(f"  [{i}/{total}] {game_id}  FAIL: {exc}")
            n_failed += 1
            continue

        # The generator answers [] when it fails. Never write that over cards.
        if not decryption:
            print(f"  [{i}/{total}] {game_id}  FAIL: no cards came back, old ones kept")
            n_failed += 1
            continue

        if args.dry_run:
            n_dry += 1
            print(f"  [{i}/{total}] {game_id}  (dry, would write {len(decryption)} move records)")
            continue

        try:
            await db.game_analyses.update_one(
                {"game_id": game_id},
                {"$set": {
                    "decryption_v5_data": decryption,
                    "decryption_v5_regen_at": datetime.now(timezone.utc),
                    # Stamp WHAT rendered it, not just when. Without this the
                    # version field is frozen at whatever the worker last
                    # wrote, so a game re-rendered by this script keeps an old
                    # number and nothing can tell whether a stored card matches
                    # current code. That made routes/reviewer.py's
                    # "regenerated with the latest V5 code" filter unanswerable
                    # and sent me measuring staleness off a field this path
                    # does not maintain: 5,831 games carry regen_at and 18,666
                    # of 18,669 sit below the current version, so a
                    # version-keyed queue would have shown 3 games.
                    # It also means routes/coach.py:946 re-rendered these on
                    # every single view, throwing this script's work away each
                    # time.
                    "decryption_v5_version": V5_COACHING_VERSION,
                    # The plan quotes the cards. A plan built from the old
                    # cards must not stay beside new ones: write the new plan,
                    # or take the old one away.
                    **({"game_teaching_plan": teaching_plan} if teaching_plan else {}),
                }, **({} if teaching_plan else {"$unset": {"game_teaching_plan": ""}})},
            )
            n_regenerated += 1
            if i % 5 == 0 or i == total:
                elapsed = time.time() - t0
                rate = i / elapsed if elapsed > 0 else 0
                print(f"  [{i}/{total}] {game_id}  OK  ({len(decryption)} records, {rate:.1f}/s)")
        except Exception as exc:
            print(f"  [{i}/{total}] {game_id}  WRITE-FAIL: {exc}")
            n_failed += 1

    elapsed = time.time() - t0
    print()
    print("=" * 60)
    print(f"Total games examined:        {total}")
    print(f"  regenerated + written:     {n_regenerated}")
    print(f"  dry-run (would write):     {n_dry}")
    print(f"  skipped (recent regen):    {n_skipped_recent}")
    print(f"  skipped (no data/pgn):     {n_skipped_no_data}")
    print(f"  failed:                    {n_failed}")
    print(f"Elapsed:                     {elapsed:.1f}s")
    print("=" * 60)

    client.close()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
