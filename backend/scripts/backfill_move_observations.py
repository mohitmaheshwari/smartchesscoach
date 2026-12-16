"""
Backfill move_observations across all existing game_analyses.

Phase 3 of the move_observations rollout — see docs/move_observations_scope.md.

This script is SAFE-BY-DEFAULT:
  - Default = DRY-RUN. Prints what it would derive but writes nothing.
  - --apply actually writes to MongoDB.
  - Idempotent — re-running with --apply overwrites by (game_id, move_number)
    so it can be safely re-run after a deriver bug fix.
  - --user-id LIMITS the run to one user (great for testing).
  - --limit N processes only the first N analyses.

After Mohit signs off on docs/move_observations_scope.md:

    # Dry-run on one user first (e.g. Mohit himself)
    python scripts/backfill_move_observations.py --user-id user_8b599930d7ef

    # Dry-run across whole corpus (no DB writes)
    python scripts/backfill_move_observations.py --all

    # Real backfill (the full-corpus selector is mandatory)
    python scripts/backfill_move_observations.py --all --apply \\
        --confirm phase8-observations

Expected runtime on full corpus (~9,572 analyses): ~10-15 min single-thread.
"""
import argparse
import asyncio
from collections import Counter
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from motor.motor_asyncio import AsyncIOMotorClient
from pymongo import UpdateOne
from services.move_observation_deriver import (
    derive_observations_for_game,
    aggregate_user_signals,
    current_deriver_identity,
    SCHEMA_VERSION,
)
from services.destination_safety_detector import FACT_VERSION, QUALITY_ID

COLLECTION = "move_observations"
_CURRENT_FACT_FIELDS = frozenset({
    "version",
    "quality_id",
    "derivation_status",
    "eligible",
    "outcome",
    "fires",
    "reason",
})


def _schema_at_least(value, minimum):
    """Treat malformed historical version values as stale, never as fatal."""
    try:
        return int(value or 0) >= int(minimum)
    except (TypeError, ValueError):
        return False


async def ensure_indexes(db):
    """Create the indexes the scope doc declares."""
    coll = db[COLLECTION]
    await coll.create_index([("user_id", 1), ("derived_at", -1)])
    await coll.create_index([("game_id", 1), ("move_number", 1)], unique=True)
    await coll.create_index([("user_id", 1), ("missed_pattern", 1)])
    await coll.create_index([("user_id", 1), ("concept_used", 1)])
    await coll.create_index([("user_id", 1), ("was_critical_moment", 1)])


def _identity_sha(row):
    return ((row or {}).get("deriver_identity") or {}).get("manifest_sha256")


def classify_destination_safety_observation(existing, derived, *, rewrite_stale_identity=False):
    """Classify storage coverage and the newly-derived decision independently.

    rewrite_stale_identity: a stored row made by a different deriver (its
    deriver_identity hash differs from the one just derived) is rewritten even
    when its schema_version is already current. A deriver fix that keeps
    SCHEMA_VERSION (Milestone 1, 16 Dec) is otherwise invisible to this
    script: every stored row reads "already_current" and nothing is written.
    The row is written whatever the destination-safety decision, because the
    analysis worker writes every derived row too.
    """
    fact = (derived or {}).get("destination_safety_exact") or {}
    if (
        fact.get("version") != FACT_VERSION
        or fact.get("quality_id") != QUALITY_ID
        or not _CURRENT_FACT_FIELDS.issubset(fact)
        or fact.get("derivation_status") not in {"ok", "unavailable"}
    ):
        decision = "invalid"
    elif fact.get("derivation_status") != "ok":
        decision = "invalid"
    elif fact.get("eligible") is True:
        decision = "eligible"
    else:
        decision = "ineligible"

    if not existing:
        storage = "missing"
    else:
        stored_fact = existing.get("destination_safety_exact") or {}
        complete_current = (
            _schema_at_least(existing.get("schema_version"), SCHEMA_VERSION)
            and stored_fact.get("version") == FACT_VERSION
            and stored_fact.get("quality_id") == QUALITY_ID
            and _CURRENT_FACT_FIELDS.issubset(stored_fact)
        )
        if (
            rewrite_stale_identity
            and _identity_sha(existing) != _identity_sha(derived)
        ):
            storage = "stale_identity"
        elif complete_current:
            storage = "already_current"
        elif stored_fact:
            storage = "stale_version"
        else:
            storage = "missing"
    return {
        "storage": storage,
        "decision": decision,
        "write_required": (
            storage == "stale_identity"
            or (decision != "invalid" and storage != "already_current")
        ),
        "fires": bool(fact.get("fires") is True),
    }


async def backfill_one_game(db, game_doc, analysis_doc, apply: bool,
                            rewrite_stale_identity: bool = False):
    """Derive and reconcile one game's stored observations from stored analysis."""
    game_id = game_doc.get("game_id")
    user_id = game_doc.get("user_id")
    user_color = game_doc.get("user_color", "white")
    result = {
        "game_id": game_id,
        "user_id": user_id,
        "game_status": "invalid_or_unowned",
        "derived": 0,
        "writes": 0,
        "fires": 0,
        "eligible_decisions": 0,
        "misses": 0,
        "handled": 0,
        "storage": Counter(),
        "decisions": Counter(),
    }
    if not game_id or not user_id or (
        analysis_doc.get("user_id")
        and analysis_doc.get("user_id") != user_id
    ):
        return result

    sf = analysis_doc.get("stockfish_analysis") or {}
    if not sf.get("move_evaluations"):
        return result

    if rewrite_stale_identity:
        # Resumable: a game whose every stored row the running deriver already
        # made is skipped BEFORE the derive, which is the expensive part
        # (about 6 s a game). A stopped batch can simply be started again.
        current_sha = current_deriver_identity()["manifest_sha256"]
        stored = await db[COLLECTION].find(
            {"game_id": game_id},
            {"_id": 0, "deriver_identity.manifest_sha256": 1},
        ).to_list(length=None)
        if stored and all(_identity_sha(row) == current_sha for row in stored):
            result["storage"]["already_current"] += len(stored)
            result["game_status"] = "already_current"
            return result

    v5 = analysis_doc.get("decryption_v5_data") or None

    # v9: PGN carries %clk annotations; deriver parses them for time signals
    pgn = game_doc.get("pgn")

    obs_list = derive_observations_for_game(
        stockfish_analysis=sf,
        game_id=game_id,
        user_id=user_id,
        user_color=user_color,
        decryption_v5_data=v5,
        derived_at=datetime.now(timezone.utc),
        pgn=pgn,
        opening_deviation=(analysis_doc or {}).get("opening_deviation"),
    )
    if not obs_list:
        return result

    existing_rows = await db[COLLECTION].find(
        {"game_id": game_id},
        {
            "_id": 0,
            "move_number": 1,
            "schema_version": 1,
            "destination_safety_exact": 1,
            "deriver_identity.manifest_sha256": 1,
        },
    ).to_list(length=None)
    existing_by_move = {
        row.get("move_number"): row
        for row in existing_rows
        if row.get("move_number") is not None
    }
    ops = []
    result["derived"] = len(obs_list)
    for obs in obs_list:
        classification = classify_destination_safety_observation(
            existing_by_move.get(obs.get("move_number")),
            obs,
            rewrite_stale_identity=rewrite_stale_identity,
        )
        result["storage"][classification["storage"]] += 1
        result["decisions"][classification["decision"]] += 1
        result["fires"] += int(classification["fires"])
        fact = (obs.get("destination_safety_exact") or {})
        if classification["decision"] == "eligible":
            result["eligible_decisions"] += 1
            if fact.get("outcome") == "miss":
                result["misses"] += 1
            elif fact.get("outcome") == "handled":
                result["handled"] += 1
        if classification["write_required"]:
            ops.append(
                UpdateOne(
                    {"game_id": obs["game_id"], "move_number": obs["move_number"]},
                    {"$set": obs},
                    upsert=True,
                )
            )

    result["writes"] = len(ops)
    if apply and ops:
        await db[COLLECTION].bulk_write(ops, ordered=False)

    storage_states = set(result["storage"])
    if storage_states == {"already_current"}:
        result["game_status"] = "already_current"
    elif storage_states == {"missing"}:
        result["game_status"] = "never_evaluated"
    elif storage_states == {"stale_identity"}:
        result["game_status"] = "stale_identity"
    elif storage_states == {"stale_version"}:
        result["game_status"] = "stale_version"
    else:
        result["game_status"] = "partially_current"
    return result


async def main_async(
    apply: bool,
    user_id: Optional[str],
    limit: int,
    *,
    all_users: bool = False,
    confirm: Optional[str] = None,
    shard: Optional[tuple] = None,
    user_ids: Optional[list] = None,
    rewrite_stale_identity: bool = False,
):
    if apply and not (user_id or all_users or user_ids):
        raise ValueError("--apply requires an explicit --user-id, --user-ids-file or --all selector")
    if apply and confirm != "phase8-observations":
        raise ValueError(
            "--apply requires --confirm phase8-observations"
        )
    mongo_url = os.environ["MONGO_URL"]
    db_name = os.environ.get("DB_NAME", "chess_coach")
    client = AsyncIOMotorClient(mongo_url)
    db = client[db_name]

    if apply:
        await ensure_indexes(db)

    # Find analyses to process
    q = {}
    if user_id:
        q["user_id"] = user_id
    elif user_ids:
        q["user_id"] = {"$in": list(user_ids)}

    projection = {"game_id": 1, "user_id": 1, "stockfish_analysis": 1,
                  "decryption_v5_data": 1}

    # Shard a full-corpus run across processes. Measured 2026-12-04: the
    # derive itself costs 4.7s per game and is pure Python, so it is
    # compute-bound and shards near-linearly -- 32 hours single-threaded
    # for 24,768 analyses, or about 7 with five shards.
    #
    # Sharding by pre-fetching ids, not by streaming the whole collection
    # and skipping: each analysis document averages 411 KB, so N shards
    # each reading everything would move N x 7.4 GB over the tunnel. The
    # id-only projection is tiny by comparison.
    shard_ids = None
    if shard:
        index, count = shard
        id_cursor = db.game_analyses.find(q, {"game_id": 1})
        all_ids = [d.get("game_id") async for d in id_cursor]
        all_ids = sorted(gid for gid in all_ids if gid)
        shard_ids = all_ids[index::count]
        print("shard %d/%d: %d of %d analyses"
              % (index + 1, count, len(shard_ids), len(all_ids)))

    if shard_ids is not None:
        q = dict(q)
        q["game_id"] = {"$in": shard_ids}

    cursor = db.game_analyses.find(q, projection)
    if limit:
        # `--limit` means "the most recently analysed N", so it keeps the
        # sort. A full-corpus run does NOT: there is no index on
        # analyzed_at, which makes it a blocking sort over every matched
        # document -- 24,768 x 411 KB, about 7.4 GB. Measured 2026-12-04:
        # with the sort in place an --all --apply run never returned its
        # first document at all. It printed its header and sat there, and
        # the rows that appeared meanwhile were the server's own analysis
        # workers, not this script. Order is irrelevant when everything is
        # processed, so the sort is simply dropped.
        cursor = cursor.sort("analyzed_at", -1).limit(limit)

    print(f"=== {'APPLY' if apply else 'DRY-RUN'} backfill ===")
    print(f"User filter: {user_id or (f'{len(user_ids)} listed users' if user_ids else '(all)')}")
    print(f"Rewrite stale deriver identity: {bool(rewrite_stale_identity)}")
    print(f"Limit:       {limit or '(no limit)'}")
    print(f"Schema:      v{SCHEMA_VERSION}")
    print()

    total_games = 0
    total_obs = 0
    total_writes = 0
    total_fires = 0
    per_user_obs = Counter()
    storage_counts = Counter()
    decision_counts = Counter()
    game_status_counts = Counter()
    errors = []

    async for analysis in cursor:
        game_id = analysis.get("game_id")
        game = await db.games.find_one(
            {"game_id": game_id},
            {"game_id": 1, "user_id": 1, "user_color": 1, "pgn": 1}
        )
        if not game:
            errors.append(("no-game-doc", game_id))
            game_status_counts["invalid_or_unowned"] += 1
            continue

        try:
            outcome = await backfill_one_game(
                db, game, analysis, apply,
                rewrite_stale_identity=rewrite_stale_identity,
            )
        except Exception as e:
            errors.append((str(e)[:80], game_id))
            game_status_counts["invalid_or_unowned"] += 1
            continue

        total_obs += outcome["derived"]
        total_writes += outcome["writes"]
        total_fires += outcome["fires"]
        total_games += 1
        uid = game.get("user_id", "?")
        per_user_obs[uid] += outcome["derived"]
        storage_counts.update(outcome["storage"])
        decision_counts.update(outcome["decisions"])
        game_status_counts[outcome["game_status"]] += 1

        if total_games % 25 == 0:
            print(
                f"  ... {total_games} games inspected, "
                f"{storage_counts['already_current']:,} current observations, "
                f"{storage_counts['stale_identity']:,} older-deriver observations, "
                f"{total_writes:,} writes required"
            )

    print()
    print(f"=== Done ===")
    print(f"Games processed:        {total_games:,}")
    print(f"Observations inspected: {total_obs:,}")
    print(f"Writes required:        {total_writes:,}")
    print(f"Exact detector fires:   {total_fires:,}")
    print(f"Unique users covered:   {len(per_user_obs):,}")
    print(f"Avg observations/game:  {total_obs/max(total_games,1):.1f}")
    print(f"Errors:                 {len(errors)}")
    for err, gid in errors[:10]:
        print(f"  - [{err}] game={gid}")

    report = {
        "mode": "apply" if apply else "dry_run",
        "full_corpus": bool(all_users and not user_id and not user_ids and not limit),
        "listed_users": len(user_ids or ()),
        "rewrite_stale_identity": bool(rewrite_stale_identity),
        "schema_version": SCHEMA_VERSION,
        "fact_version": FACT_VERSION,
        "quality_id": QUALITY_ID,
        "games_inspected": total_games,
        "observations_inspected": total_obs,
        "writes_required": total_writes,
        "exact_fires": total_fires,
        "users_covered": len(per_user_obs),
        "game_status": dict(sorted(game_status_counts.items())),
        "storage": dict(sorted(storage_counts.items())),
        "decisions": dict(sorted(decision_counts.items())),
        "errors": len(errors),
    }
    print(json.dumps(report, indent=2, sort_keys=True))

    if apply:
        # Spot-check: top 5 users by observation count
        print()
        print("=== Spot-check: top 5 users by observation count ===")
        top = sorted(per_user_obs.items(), key=lambda x: -x[1])[:5]
        for uid, n in top:
            # ids only: a console log must not carry a student's name.
            print(f"  {uid}:  {n:,} observations")
            # Pull their aggregate
            cur = db[COLLECTION].find({"user_id": uid})
            obs_list = await cur.to_list(length=2000)
            agg = aggregate_user_signals(obs_list)
            print(f"     threat_response_rate: {agg.get('threat_response_rate')}")
            print(f"     blunder_punish_rate:  {agg.get('blunder_punish_rate')}")
            print(f"     critical_find_rate:   {agg.get('critical_find_rate')}")
            print(f"     missed_pattern_counts: {agg.get('missed_pattern_counts')}")
            print(f"     concept_used_counts:   {agg.get('concept_used_counts')}")
    client.close()
    return report


def read_user_ids(path):
    """One user_id per line; blank lines and # comments ignored; order kept, no repeats."""
    ids = []
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        uid = line.split("#", 1)[0].strip()
        if uid and uid not in ids:
            ids.append(uid)
    return ids


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--apply", action="store_true", help="Actually write to MongoDB. Default = dry-run.")
    target = p.add_mutually_exclusive_group()
    target.add_argument("--user-id", default=None, help="Limit to one user_id (for testing).")
    target.add_argument("--all", action="store_true", dest="all_users", help="Explicitly select the full corpus (required with --apply).")
    target.add_argument("--user-ids-file", default=None,
                        help="A file of user_ids, one per line (# comments allowed): "
                             "the pilot list for a controlled rebuild.")
    p.add_argument("--rewrite-stale-identity", action="store_true",
                   help="Also rewrite stored rows whose deriver_identity differs from "
                        "the running deriver, even at the current schema_version.")
    p.add_argument("--limit", type=int, default=0, help="Process at most N analyses (0 = no limit).")
    p.add_argument("--shard", default=None,
                   help="Process one slice of the corpus, as i/N "
                        "(1-based), so shards can run in parallel.")
    p.add_argument("--report-json", default=None, help="Optional path for the aggregate JSON report.")
    p.add_argument(
        "--confirm",
        default=None,
        help="Required with --apply: phase8-observations",
    )
    args = p.parse_args()
    shard = None
    if args.shard:
        try:
            index, count = (int(part) for part in str(args.shard).split("/"))
        except ValueError:
            p.error("--shard must look like i/N, e.g. 2/5")
        if not (1 <= index <= count):
            p.error("--shard i must be between 1 and N")
        # Stated 1-based on the command line, 0-based internally, so
        # `--shard 1/5` through `--shard 5/5` covers the corpus exactly
        # once with no overlap and no gap.
        shard = (index - 1, count)
    user_ids = read_user_ids(args.user_ids_file) if args.user_ids_file else None
    if args.user_ids_file and not user_ids:
        p.error("--user-ids-file holds no user_ids")
    report = asyncio.run(
        main_async(
            args.apply,
            args.user_id,
            args.limit,
            all_users=args.all_users,
            confirm=args.confirm,
            shard=shard,
            user_ids=user_ids,
            rewrite_stale_identity=args.rewrite_stale_identity,
        )
    )
    if args.report_json:
        Path(args.report_json).write_text(
            json.dumps(report, indent=2, sort_keys=True) + "\n",
            encoding="utf-8",
        )


if __name__ == "__main__":
    main()
