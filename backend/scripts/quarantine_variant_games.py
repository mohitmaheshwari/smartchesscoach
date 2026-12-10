"""Take stored chess variants out of every student's coaching.

services/standard_chess stops new variant games. This removes the ones stored
before it: the game, everything made from it (analysis, observations, puzzles,
training positions, similar moments...), and then rebuilds what each affected
student sees.

    python scripts/quarantine_variant_games.py                # dry run, writes nothing
    python scripts/quarantine_variant_games.py --apply
    python scripts/quarantine_variant_games.py --undo RUN_ID

Run it inside the backend container AFTER the import guard is deployed. Every
row removed is first copied whole into `variant_games_quarantine` with the run
id, and a row is deleted only once its copy is stored, so --undo can put it
back. --undo restores rows; it does not rebuild the students' pages again.

Not touched, on purpose: games from a set position and odds games (they are
standard chess), the model cost ledger, and old profile history and backups.
"""
import argparse
import asyncio
import os
import re
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.standard_chess import is_variant_game, variant_in_pgn  # noqa: E402

QUARANTINE = "variant_games_quarantine"
BATCH = 200

# A cheap first cut on the database; services.standard_chess decides.
PGN_HINT = re.compile(r"\[(variant|fen)\s", re.I)

# One row belongs to one game. The game itself goes last, so a run that dies
# half way still finds it next time.
DERIVED = [
    ("analysis_queue", "game_id"), ("game_analyses", "game_id"), ("move_observations", "game_id"),
    ("community_puzzles", "source_game_id"), ("community_training_positions", "source_game_id"),
    ("onboarding_puzzles", "source_game_id"), ("similar_moments", "game_id"),
    ("user_pattern_events", "game_id"), ("user_teaching_memory", "game_id"),
    ("thinking_scores", "game_id"), ("coaching_summaries", "game_id"), ("detector_claims", "game_id"),
    ("endgame_move_verdicts", "game_id"), ("game_headlines", "game_id"), ("game_tag_index", "game_id"),
    ("watch_queue", "game_id"), ("watch_sessions", "game_id"), ("watch_prepared", "game_id"),
]
GAMES = ("games", "game_id")

# Whole rows kept per student that quote a game. They are rebuilt on the next read.
STUDENT_CACHES = ["coaching_cache", "home_coach_lines"]


def mentions(value, ids) -> bool:
    """Does any text inside `value` name one of these games? Other ids start with the game's: '<game id>_m12'."""
    if isinstance(value, dict):
        return any(mentions(v, ids) for v in value.values())
    if isinstance(value, (list, tuple)):
        return any(mentions(v, ids) for v in value)
    if isinstance(value, str):
        return any(value.startswith(game_id) for game_id in ids)
    return False


def clean_opening(opening):
    """'From Position - Benoni Defense' -> 'Benoni Defense'; '... - None' -> None.
    Returns (changed, value)."""
    prefix = "From Position - "
    if not isinstance(opening, str) or not opening.startswith(prefix):
        return False, opening
    rest = opening[len(prefix):].strip()
    return True, None if rest in ("", "None", "Unknown") else rest


async def find_variant_games(db):
    found = []
    async for game in db.games.find({"pgn": {"$regex": PGN_HINT}}, {"_id": 0, "game_id": 1, "user_id": 1, "pgn": 1}):
        if game.get("game_id") and is_variant_game(game):
            found.append({**game, "variant": variant_in_pgn(game["pgn"])})
    return found


async def remove_rows(db, run_id, name, query) -> int:
    """Copy, then delete exactly the rows that were copied."""
    rows = await db[name].find(query).to_list(None)
    for start in range(0, len(rows), BATCH):
        part = rows[start:start + BATCH]
        await db[QUARANTINE].insert_many(
            [{"run_id": run_id, "collection": name, "doc": row, "at": datetime.now(timezone.utc)} for row in part])
        await db[name].delete_many({"_id": {"$in": [row["_id"] for row in part]}})
    return len(rows)


async def undo(db, run_id) -> int:
    restored = skipped = 0
    async for kept in db[QUARANTINE].find({"run_id": run_id, "restored_at": None}):
        name, doc = kept["collection"], kept["doc"]
        if kept.get("kind") == "events":
            await db[name].update_one({"_id": doc["_id"]}, {"$push": {"events": {"$each": doc["events"]}}})
        elif kept.get("kind") == "opening":
            await db[name].update_one({"game_id": doc["game_id"]}, {"$set": {"opening": doc["opening"]}})
        else:
            try:
                await db[name].insert_one(doc)
            except Exception as err:  # noqa: BLE001 - a rebuilt row now holds this place
                skipped += 1
                print(f"  not restored, {name}: {type(err).__name__}")
                continue
        await db[QUARANTINE].update_one({"_id": kept["_id"]}, {"$set": {"restored_at": datetime.now(timezone.utc)}})
        restored += 1
    print(f"restored {restored} rows, {skipped} left as they are now")
    return restored


async def rebuild_students(db, users) -> list:
    from services.pattern_decay_service import refresh_user_pattern_decay
    from services.player_coach_file import build_and_store
    from services.user_opening_profile import compute_opening_profile, persist_opening_profile

    async def openings(user_id):
        await persist_opening_profile(db, await compute_opening_profile(db, user_id))

    failed = []
    for user_id in users:
        for label, job in (("pattern decay", lambda u: refresh_user_pattern_decay(db, u)),
                           ("coach file", lambda u: build_and_store(db, u)),
                           ("opening profile", openings)):
            try:
                await job(user_id)
            except Exception as err:  # noqa: BLE001 - one student must not stop the rest
                failed.append((user_id[-6:], label, f"{type(err).__name__}: {err}"[:120]))
    return failed


async def run(db, apply: bool) -> dict:
    run_id = datetime.now(timezone.utc).strftime("variants-%Y%m%d-%H%M%S")
    games = await find_variant_games(db)
    ids = sorted({g["game_id"] for g in games})
    users = sorted({g["user_id"] for g in games if g.get("user_id")})
    idset = set(ids)
    print(f"{'APPLY ' + run_id if apply else 'DRY RUN, nothing is written'}\n")
    print(f"variant games: {len(ids)}, students: {len(users)}")
    for name, n in Counter(g["variant"] for g in games).most_common():
        print(f"  {n:4d}  {name}")

    counts = {}
    for name, field in DERIVED + [GAMES]:
        query = {field: {"$in": ids}}
        counts[name] = (await remove_rows(db, run_id, name, query) if apply
                        else await db[name].count_documents(query)) if ids else 0

    for name in STUDENT_CACHES:
        rows = [r["_id"] async for r in db[name].find({"user_id": {"$in": users}}) if mentions(r, idset)
                or name == "home_coach_lines"]
        query = {"_id": {"$in": rows}}
        counts[name] = await remove_rows(db, run_id, name, query) if apply and rows else len(rows)

    # A plan week locks its exercises for seven days, so a week that quotes a
    # variant has to go for the rebuild to choose new ones. Past weeks are the
    # student's record and stay.
    newest: dict = {}
    async for row in db.player_plan_weeks.find({"user_id": {"$in": users}}).sort("week_start", -1):
        newest.setdefault(row["user_id"], row)
    weeks = [r["_id"] for r in newest.values() if mentions(r, idset)]
    counts["player_plan_weeks (current)"] = (
        await remove_rows(db, run_id, "player_plan_weeks", {"_id": {"$in": weeks}}) if apply and weeks else len(weeks))

    # Learning evidence: drop the events read from a variant, keep the session.
    pulled = 0
    async for session in db.learning_sessions.find({"user_id": {"$in": users}}, {"_id": 1, "events": 1}):
        bad = [e for e in session.get("events") or [] if mentions((e or {}).get("lesson_result"), idset)]
        pulled += len(bad)
        if apply and bad:
            await db[QUARANTINE].insert_one({"run_id": run_id, "collection": "learning_sessions", "kind": "events",
                                             "doc": {"_id": session["_id"], "events": bad}})
            for event in bad:
                await db.learning_sessions.update_one({"_id": session["_id"]}, {"$pull": {"events": event}})
    counts["learning_sessions events"] = pulled

    # Set positions stay, but "From Position - None" is not an opening.
    relabel = 0
    async for game in db.games.find({"opening": {"$regex": "^From Position - "}}, {"_id": 0, "game_id": 1, "opening": 1}):
        changed, value = clean_opening(game["opening"])
        if not changed:
            continue
        relabel += 1
        if apply:
            await db[QUARANTINE].insert_one({"run_id": run_id, "collection": "games", "kind": "opening",
                                             "doc": {"game_id": game["game_id"], "opening": game["opening"]}})
            await db.games.update_one({"game_id": game["game_id"]}, {"$set": {"opening": value}})
    counts["games relabelled"] = relabel

    print(f"\n{'removed' if apply else 'would remove'}:")
    for name, n in counts.items():
        if n:
            print(f"  {n:5d}  {name}")
    if apply:
        failed = await rebuild_students(db, users)
        print(f"\nrebuilt {len(users)} students, {len(failed)} steps failed")
        for row in failed:
            print("  ", *row)
        print(f"\nundo with: python scripts/quarantine_variant_games.py --undo {run_id}")
    return {"run_id": run_id, "ids": ids, "users": users, "counts": counts}


async def main() -> int:
    parser = argparse.ArgumentParser()
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--apply", action="store_true")
    group.add_argument("--undo", metavar="RUN_ID")
    args = parser.parse_args()

    from motor.motor_asyncio import AsyncIOMotorClient
    db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    if args.undo:
        await undo(db, args.undo)
    else:
        await run(db, args.apply)
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
