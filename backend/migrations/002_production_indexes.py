"""
Production indexes for the coaching query paths.
=================================================

Idempotent. Safe to re-run: every index is created only if absent, and all
builds are background so the collections stay readable and writable.

WHY THIS FILE EXISTS
--------------------
These indexes were first created by hand over SSH on 2026-08-29 while
diagnosing a server at load 13.7 on 4 cores. That fixed the running box and
nothing else: a fresh deploy, a restored backup, or a second environment would
have come up without them and quietly gone back to scanning. Committing the
migration is what makes the fix reproducible.

WHAT WAS ACTUALLY SCANNING (measured, not guessed)
--------------------------------------------------
`db.currentOp()` on the live server caught two COLLSCANs:

    op=update   ns=chess_coach.analysis_queue   plan=COLLSCAN
                q: {"game_id": "coach_c7888237-a0f"}
    op=getmore  ns=chess_coach.game_analyses    plan=COLLSCAN   secs_running=46

The first ran on every analysis job, continuously. The second was a 46-second
scan of 13.7k analyses. Both are now IXSCAN, verified with an explain in
queryPlanner mode.

TWO MISTAKES WORTH RECORDING
----------------------------
Both were caught by measuring, not by reading the code back.

1. INDEX ORDER. A first attempt added {schema_version: 1, subtype: 1}. The
   planner ignored it and kept scanning -- correctly. Measured selectivity
   across 430,245 documents:

       schema_version  6 values, two dominant (15: 268,968 | 16: 149,886)
       subtype        29 values, present on only 41,373 docs (9.6%)

   Leading with schema_version indexes nearly the whole collection, which is
   cheaper to skip than to walk. What makes an index useful is the
   SELECTIVITY of its leading field, not how often the field appears in a
   filter. Reordered to lead with `subtype`.

2. PARTIAL FILTER. The reordered index was first built with
   partialFilterExpression {subtype: {$type: "string"}} and was STILL never
   used. The planner cannot prove that an equality match on a string is a
   subset of a $type predicate, so it silently declined the index -- no
   error, just a scan:

       {"subtype": "simple_hang", ...}          -> COLLSCAN
       {"subtype": {"$type": "string"}, ...}    -> IXSCAN

   Same index; only the phrasing differed. {$exists: true} is a form the
   planner CAN reason about, and plain equality now plans IXSCAN.

   The general lesson: creating an index is not the same as the index being
   used. Always confirm with an explain in queryPlanner mode, using the
   filter the application actually sends.
"""

import asyncio
import os

from motor.motor_asyncio import AsyncIOMotorClient

# (collection, keys, name, extra kwargs)
INDEXES = [
    # The analysis worker updates by game_id on every job.
    ("analysis_queue", [("game_id", 1)], "aq_game_id", {}),
    # Stale-job reset sweeps on status + heartbeat.
    ("analysis_queue", [("status", 1), ("last_heartbeat", 1)], "aq_status_heartbeat", {}),
    # Game review looks analyses up by game_id; only user_id was indexed.
    ("game_analyses", [("game_id", 1)], "ga_game_id", {}),
    # Written once per analysed game and read on every refresh, by user and
    # game, with no index at all until 2026-11-07. Not unique: older rows may
    # repeat a pair, and a failed build must not block the rest of this file.
    ("thinking_scores", [("user_id", 1), ("game_id", 1)], "ts_user_game", {}),
    # Swept by user_id whenever an account is deleted.
    ("pwc_session_traces", [("user_id", 1)], "pwc_traces_user", {}),
    ("llm_usage", [("user_id", 1)], "llm_usage_user", {}),
    # Password resets: looked up by the hash, gone an hour after they expire.
    ("password_resets", [("token_hash", 1)], "pr_token_hash", {"unique": True}),
    ("password_resets", [("expires_at", 1)], "pr_expiry", {"expireAfterSeconds": 3600}),
    # Confirm-your-email links: looked up by the account, gone once expired.
    ("email_confirmations", [("user_id", 1)], "ec_user", {}),
    ("email_confirmations", [("expires_at", 1)], "ec_expiry", {"expireAfterSeconds": 0}),
    # Detector and curriculum queries filter by subtype. Partial because only
    # 9.6% of rows carry one -- the rest do not belong in the index.
    # The filter MUST be $exists, not $type: see note 2 above.
    (
        "move_observations",
        [("subtype", 1), ("schema_version", 1)],
        "mo_subtype_schema",
        {"partialFilterExpression": {"subtype": {"$exists": True}}},
    ),
    # 2026-11-11, from the mongod slow-query log over two hours of analysis.
    # Each was a COLLSCAN on every analysed game. Not unique: existing rows may
    # repeat a key, and a failed build must not block the rest of this file.
    # Puzzle extraction checks for a duplicate (fen, best_move_san) per blunder:
    # 362 scans of 75.8k puzzles, ~1.3 s each.
    ("community_puzzles", [("fen", 1), ("best_move_san", 1)], "cp_fen_best_move", {}),
    # Training-position extraction looks each position up by position_id:
    # 103 scans of 56.5k rows.
    ("community_training_positions", [("position_id", 1)], "ctp_position_id", {}),
    # Coaching summary upsert by game and user: 13 scans of 11.8k rows.
    ("coaching_summaries", [("game_id", 1), ("user_id", 1)], "cs_game_user", {}),
    # Profile read and update by user_id: few rows, but large ones, 16 scans.
    ("player_profiles", [("user_id", 1)], "pp_user_id", {}),
    # 2026-11-11, the home page (/api/home/session took 49 s for Mohit). Its
    # board and practice-link reads each walked a whole pool:
    # coach_today_position reads a player's own puzzles by shared_by (78k scanned),
    # and their own coach positions by source_user_id alone, which the existing
    # (pattern_type, source_user_id) index cannot serve (57k scanned, 12.4 s).
    ("community_puzzles", [("shared_by", 1), ("issue_type", 1)], "cp_shared_by_issue", {}),
    ("community_training_positions", [("source_user_id", 1)], "ctp_source_user", {}),
    # The practice-link supply check filters by issue_type first; king_safety is
    # 150 of 78k rows and was found by a full scan.
    ("community_puzzles", [("issue_type", 1), ("approved", 1)], "cp_issue_approved", {}),
    # 2026-11-12, the player file the coach pages read (docs/coach_pages_scope.md):
    # one document per player, read by user_id on every Home load.
    ("player_coach_files", [("user_id", 1)], "pcf_user_id", {"unique": True}),
    ("plan_activity", [("user_id", 1), ("week_start", 1)], "pa_user_week", {}),
    ("player_plan_weeks", [("user_id", 1), ("week_start", 1)], "ppw_user_week", {"unique": True}),
    # 2026-11-17, the two Home lines for every player (docs/home_behaviour_and_clock_scope.md).
    ("home_coach_lines", [("user_id", 1)], "hcl_user_id", {"unique": True}),
    # 2026-11-18, the daily coach plan (docs/daily_coach_plan_scope.md): one
    # document per player per local day, and the puzzle ticks it reads.
    ("daily_plans", [("user_id", 1), ("day", 1)], "dp_user_day", {"unique": True}),
    ("puzzle_attempts", [("user_id", 1), ("topic", 1), ("at", 1)], "pa_user_topic_at", {}),
    # Section 9 of that scope: teaching games, kept once fetched, and each
    # player's next one, prepared off the request.
    ("teaching_games", [("puzzle_id", 1)], "tg_puzzle_id", {"unique": True}),
    ("teaching_game_prep", [("user_id", 1)], "tgp_user_id", {"unique": True}),
    # docs/coaching_intelligence_scope.md, 1a: the server-side exposure record.
    ("coach_pages_visits", [("user_id", 1)], "cpv_user_id", {"unique": True}),
    # Academy children sign in with a username the coach sets; only they have one.
    ("users", [("username", 1)], "users_username", {"unique": True, "sparse": True}),
]

# Created during diagnosis, then measured as unused: schema_version is not
# selective enough to lead an index. Dropped so it stops costing write
# throughput on a 430k collection for nothing.
DROP = [
    ("move_observations", "mo_schema_subtype"),   # wrong leading field
    ("move_observations", "mo_user_schema"),      # redundant with user_id_1_derived_at_-1
]


async def run(db) -> None:
    for coll, name in DROP:
        existing = await db[coll].index_information()
        if name in existing:
            await db[coll].drop_index(name)
            print(f"  dropped {coll}.{name}")

    for coll, keys, name, extra in INDEXES:
        existing = await db[coll].index_information()
        if name in existing:
            print(f"  {name} already present")
            continue
        await db[coll].create_index(keys, name=name, background=True, **extra)
        print(f"  created {coll}.{name}")


async def main() -> None:
    url = os.environ.get("MONGO_URL")
    dbname = os.environ.get("DB_NAME")
    if not url or not dbname:
        raise SystemExit("MONGO_URL and DB_NAME must be set (they live in the backend container)")
    client = AsyncIOMotorClient(url)
    try:
        await run(client[dbname])
        print("done")
    finally:
        client.close()


if __name__ == "__main__":
    asyncio.run(main())
