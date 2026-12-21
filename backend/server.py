"""
Smart Chess Coach API — Main Application
=========================================

This is the app shell. All endpoint logic lives in routes/*.py files.
This file handles: app creation, database setup, background tasks, CORS, and route registration.
"""

from fastapi import FastAPI, APIRouter
from contextlib import asynccontextmanager
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import logging
import asyncio
from pathlib import Path
from datetime import datetime, timezone, timedelta

# Import centralized config
from config import (
    BACKGROUND_SYNC_INTERVAL_SECONDS, QUICK_SYNC_INTERVAL_SECONDS,
    LICHESS_LIVE_WATCH_ENABLED, LICHESS_LIVE_WATCH_INTERVAL_SECONDS
)

# Import journey service for background sync
from journey_service import run_background_sync

# Import LLM service
from llm_service import call_llm, call_tts, get_provider_mode

# Import helpers that need to be injected into mission routes
from helpers.drill_helpers import extract_drill_positions, get_sample_drill_positions

# Import mission services for injection
from mission_generation_service import (
    generate_daily_mission,
    start_mission,
    complete_mission as complete_mission_service,
    PATTERN_FOCUS_MAP,
)
from reflect_constants import RewardEventType
from reward_message_service import get_reward_message

# Import coaching system initialization
from services.coaching_model import initialize_coaching_system

# ==================== SETUP ====================

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

# MongoDB connection
mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

# LLM Key
OPENAI_API_KEY = os.environ.get('OPENAI_API_KEY', '')

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)
logger.info(f"Using LLM provider: {get_provider_mode()}")

# ==================== BACKGROUND TASKS ====================

_background_sync_task = None
_quick_sync_task = None
_analysis_queue_fallback_task = None

_sync_lock = asyncio.Lock()
_sync_status = {
    "last_sync_at": None,
    "next_sync_at": None,
    "is_syncing": False,
    "games_found_last_sync": 0
}


async def background_sync_loop():
    """Periodic background task to sync games for all users (every 6 hours)."""
    while True:
        try:
            logger.info("Starting background game sync...")
            synced_count = await run_background_sync(db)
            logger.info(f"Background sync completed: {synced_count} games synced")
        except Exception as e:
            logger.error(f"Background sync error: {e}")
        await asyncio.sleep(BACKGROUND_SYNC_INTERVAL_SECONDS)


def focus_outcome_render_enabled() -> bool:
    """Whether a measured outcome may reach the user.

    Default OFF. With it off the loop still measures every active focus and
    records what it *would* have said in `focus_outcome_shadow`, but never
    calls `close_focus`, so no focus document changes and nothing renders.

    Why the loop runs before anyone sees it: no focus has ever completed a
    cycle, so there is no history to choose a terminal-state rule from. The
    open question -- how many extensions, or how many days, before we tell
    someone "we could not gather enough comparable games" -- should be
    answered from the distribution of daily verdicts, not guessed. Shadow
    mode is how that distribution gets collected without putting a first-ever
    verdict in front of a user. On 2026-09-16 the live split was 4 improved,
    6 regressed, 4 stuck, 11 pending and 17 no-data out of 42, so the modal
    honest message today is "worse or still gathering" -- not a sentence to
    lead with before the diagnosis itself is personal.
    """
    return os.environ.get("FOCUS_OUTCOME_RENDER_ENABLED", "").lower() in (
        "1", "true", "yes", "on",
    )


def _lock_is_due(lock, now: datetime, now_iso: str) -> bool:
    """Has this focus's lock expired?

    `locked_until` is a BSON date on most rows and an ISO string on the rest,
    and Motor hands back BSON dates as NAIVE datetimes. Comparing one of
    those against an aware `now` raises TypeError, and inside the loop's
    per-focus try/except that surfaces as a logged warning and a silently
    skipped focus -- the shadow would collect nothing while looking healthy.
    A naive/aware mismatch has already broken a deploy on this codebase once.
    """
    if not lock:
        return False
    if isinstance(lock, datetime):
        if lock.tzinfo is None:
            lock = lock.replace(tzinfo=timezone.utc)
        return lock <= now
    return str(lock) <= now_iso


async def _record_shadow_outcome(f, outcome, now, is_due) -> None:
    """One row per focus per day: what the loop would have said, unrendered.

    Upserted on (focus_id, observed_on) so a restart or a second pass in the
    same day overwrites rather than inflating the distribution.
    """
    started = f.get("started_at")
    days_in = None
    if isinstance(started, datetime):
        days_in = (now - (started if started.tzinfo
                          else started.replace(tzinfo=timezone.utc))).days
    metric = outcome.get("current_metric") or {}
    await db["focus_outcome_shadow"].update_one(
        {"focus_id": str(f.get("_id")), "observed_on": now.date().isoformat()},
        {"$set": {
            "schema_version": 1,
            "focus_id": str(f.get("_id")),
            "user_id": f.get("user_id"),
            "topic_key": f.get("topic_key"),
            "cycle_version": f.get("cycle_version"),
            "observed_at": now,
            "observed_on": now.date().isoformat(),
            "days_into_focus": days_in,
            "is_due": is_due,
            "resolution": outcome.get("resolution"),
            "next_action": outcome.get("action"),
            "delta_pct": outcome.get("delta_pct"),
            "n_games_since_start": (outcome.get("n_games_since_start")
                                    or metric.get("n_games_since_start")),
            "n_decisions": metric.get("n_decisions"),
            "metric_name": metric.get("name"),
            "metric_value": metric.get("value"),
        }},
        upsert=True,
    )


async def focus_outcome_loop():
    """2026-07-03: Runs daily to check every active focus whose locked_until
    has arrived. Fires check_focus_outcome → close_focus which writes
    resolution=improved/regressed/stuck to the focus doc. HomePage banners
    key off this.

    2026-09-17: when `FOCUS_OUTCOME_RENDER_ENABLED` is off (the default) the
    loop measures EVERY active weakness focus on each pass, not only those
    whose lock has expired, and writes the verdict to `focus_outcome_shadow`
    instead of closing the focus. Evaluating only due focuses would have
    produced no data for a fortnight -- on 2026-09-17 every active lock was
    still in the future, the nearest 2 days out. Nothing user-visible changes
    in this mode.
    """
    from services.primary_weakness_picker import check_focus_outcome, close_focus, COLLECTION
    from datetime import datetime, timezone

    await asyncio.sleep(300)  # wait 5 min after startup before first pass
    while True:
        try:
            render = focus_outcome_render_enabled()
            now = datetime.now(timezone.utc)
            now_iso = now.isoformat()
            n_processed = 0
            n_improved = 0
            n_regressed = 0
            n_stuck = 0
            n_shadowed = 0
            # `type` was added to this collection after the first focuses
            # were written, so an equality match on it silently skips every
            # legacy row -- 8 of the 53 active focuses on production, which
            # could therefore never be measured or closed at all. Two $or
            # clauses cannot share one object, hence the explicit $and.
            type_clause = {"$or": [{"type": {"$exists": False}},
                                   {"type": "weakness"}]}
            # THE SELECTOR STAYS WIDE IN BOTH MODES, and the due check gates
            # only the close. It used to gate the selector too, so enabling
            # render would have stopped measuring the 27 focuses whose lock
            # has not expired -- they would have gone dark at exactly the
            # moment the measurement started being used. Closing early is the
            # thing that must not happen; measuring early costs nothing.
            # `_lock_is_due` below is the single due test. The Mongo
            # equivalent is gone rather than left unused: `locked_until` is a
            # BSON date on some rows and an ISO string on others, so there
            # were two ways to ask the same question and only one of them
            # handled both types.
            selector = {"status": "active", "$and": [type_clause]}

            async for f in db[COLLECTION].find(selector):
                try:
                    outcome = await check_focus_outcome(db, f)
                    is_due = _lock_is_due(f.get("locked_until"), now, now_iso)
                    # THE DAILY OBSERVATION IS RECORDED IN BOTH MODES. This
                    # used to be the shadow's *alternative* to closing, so
                    # turning render on would have silently ended the series.
                    # That series is 21 consecutive days deep and is the only
                    # per-focus history that exists anywhere -- it is what a
                    # progress chain reads to say "then, then, now", and a
                    # closure alone gives one point, not a trajectory.
                    await _record_shadow_outcome(f, outcome, now, is_due)
                    n_shadowed += 1
                    if not render or not is_due:
                        continue
                    await close_focus(db, f, outcome)
                    if outcome.get("resolution") == "improved":
                        n_improved += 1
                    elif outcome.get("resolution") == "regressed":
                        n_regressed += 1
                    elif outcome.get("resolution") == "stuck":
                        n_stuck += 1
                    n_processed += 1
                except Exception as e:
                    logger.warning(f"focus_outcome_loop: error on {f.get('user_id')}: {e}")
            # ONE LINE, AND IT HAS TO BE TRUE IN BOTH MODES. `n_shadowed`
            # now counts every focus measured, in render mode too, so the old
            # message would have printed "nothing rendered; the flag is off"
            # while the flag was on. A log that lies is worse than no log --
            # that exact shape cost real time today, in a deploy script that
            # reported the docroot untouched while deleting it.
            if render:
                logger.info(
                    f"focus_outcome_loop: measured {n_shadowed}, closed "
                    f"{n_processed} due (improved={n_improved} "
                    f"regressed={n_regressed} stuck={n_stuck}); "
                    f"{n_shadowed - n_processed} not due yet"
                )
            elif n_shadowed:
                logger.info(
                    f"focus_outcome_loop: measured {n_shadowed} in shadow "
                    f"(nothing closed; FOCUS_OUTCOME_RENDER_ENABLED is off)"
                )
        except Exception as e:
            logger.error(f"focus_outcome_loop error: {e}")
        # Run once every 6 hours
        await asyncio.sleep(6 * 3600)


async def quick_sync_loop():
    """Real-time game monitoring — checks for new games every 5 minutes."""
    global _sync_status, _sync_lock
    from journey_service import sync_user_games

    async with _sync_lock:
        _sync_status["next_sync_at"] = (datetime.now(timezone.utc) + timedelta(seconds=60)).isoformat()
    await asyncio.sleep(60)

    while True:
        try:
            async with _sync_lock:
                _sync_status["is_syncing"] = True
                _sync_status["last_sync_at"] = datetime.now(timezone.utc).isoformat()
            logger.info("Quick sync: Checking for new games...")

            # `{"$ne": None, "$ne": ""}` is one dict with a duplicate key, so
            # Python keeps only the last pair and the None test is silently
            # dropped: the filter then matched every user whose username field
            # was None. Measured on prod 2026-11-25 -- it selected 136 of 139
            # users, 66 of whom had no username at all, and the 100-row cap
            # below was then filled with 84 useless rows, pushing 8 of the 24
            # real lichess users out of the 5-minute loop and onto the 6-hour
            # one. That is where the multi-hour import lags came from.
            # `$nin` is the form run_background_sync already uses
            # (journey_service.py:1662); keep the two identical.
            users = await db.users.find({
                "$or": [
                    {"chess_com_username": {"$nin": [None, ""]}},
                    {"chesscom_username": {"$nin": [None, ""]}},
                    {"lichess_username": {"$nin": [None, ""]}}
                ]
            }, {"_id": 0}).to_list(1000)

            total_synced = 0
            for user_doc in users:
                try:
                    count = await sync_user_games(db, user_doc["user_id"], user_doc)
                    total_synced += count
                except Exception as e:
                    logger.error(f"Quick sync error for user {user_doc['user_id']}: {e}")

            async with _sync_lock:
                _sync_status["games_found_last_sync"] = total_synced
                _sync_status["is_syncing"] = False

            if total_synced > 0:
                logger.info(f"Quick sync: Found and queued {total_synced} new games")
            else:
                logger.debug("Quick sync: No new games found")

        except Exception as e:
            logger.error(f"Quick sync loop error: {e}")
            async with _sync_lock:
                _sync_status["is_syncing"] = False

        async with _sync_lock:
            _sync_status["next_sync_at"] = (datetime.now(timezone.utc) + timedelta(seconds=QUICK_SYNC_INTERVAL_SECONDS)).isoformat()

        await asyncio.sleep(QUICK_SYNC_INTERVAL_SECONDS)


def analysis_queue_fallback_enabled() -> bool:
    """Whether this web process may analyse games itself. Default OFF.

    It was a safety net from before the dedicated workers, and it yields only
    while a job shows as processing, so every worker crash invited it in. It
    then ran Stockfish and the post-game steps inside the website: 18 games in
    the 24 hours to 2026-11-07, at about twenty minutes each, and the same
    memory fault that killed the workers killed the site six times that day.
    Set ANALYSIS_QUEUE_FALLBACK_ENABLED=1 only on a machine with no workers.
    """
    return os.environ.get("ANALYSIS_QUEUE_FALLBACK_ENABLED", "").lower() in (
        "1", "true", "yes", "on",
    )


def _run_analysis_queue_fallback_cycle():
    """Fallback queue processor — keeps queued games moving if dedicated worker is down."""
    from analysis_worker import claim_next_job, cleanup_stuck_jobs, ensure_stockfish_installed, get_database, process_job

    if not ensure_stockfish_installed():
        logger.debug("Analysis queue fallback: Stockfish unavailable locally (skipping background game analysis loop).")
        return

    sync_db = get_database()
    cleanup_stuck_jobs(sync_db)

    processing_count = sync_db.analysis_queue.count_documents({"status": "processing"})
    if processing_count > 0:
        return

    job = claim_next_job(sync_db)
    if not job:
        return

    logger.info(f"Fallback queue processor claimed game {job.get('game_id')}")
    process_job(sync_db, job)


async def analysis_queue_fallback_loop():
    """Keep the analysis queue moving even when no separate worker process is running."""
    await asyncio.sleep(15)
    while True:
        try:
            await asyncio.to_thread(_run_analysis_queue_fallback_cycle)
        except Exception as e:
            logger.error(f"Analysis queue fallback loop error: {e}")
        await asyncio.sleep(15)


# ==================== LIFESPAN ====================

async def daily_digest_loop():
    """Post-game digest emails (docs/activation_scope.md). Fires once per UTC
    day at DIGEST_SEND_HOUR_UTC (default 02:00 UTC = 07:30 IST), after the
    overnight sync/analysis has done its work. Mode via DIGEST_EMAILS_MODE
    (dry|pilot|live) read at send time — flip in .env, no rebuild."""
    import os as _os
    last_sent_date = None
    while True:
        try:
            now = datetime.now(timezone.utc)
            send_hour = int(_os.environ.get("DIGEST_SEND_HOUR_UTC", "2"))
            if now.hour == send_hour and last_sent_date != now.date():
                from services.digest_email_service import run_daily_digest
                result = await run_daily_digest(db)
                logger.info(f"[digest] daily run: {result}")

                # Diagnostic pool health check (2026-08-05 residency review):
                # the diagnostic silently degrades to a lower-quality legacy
                # fallback if this ever drops below routes/diagnostic.py's
                # V2_POOL_MIN -- don't wait for a user to notice a broken
                # "Find the best move in undefined" screen.
                try:
                    from routes.diagnostic import V2_POOL_MIN
                    pool_count = await db.diagnostic_pool.count_documents({})
                    if pool_count < V2_POOL_MIN:
                        logger.error(
                            f"[HEALTH-CHECK] diagnostic_pool has {pool_count} docs, "
                            f"below V2_POOL_MIN={V2_POOL_MIN} -- diagnostic will "
                            f"silently fall back to the legacy, non-concept-aware "
                            f"flow. Re-run scripts/build_diagnostic_pool.py."
                        )
                except Exception as _pool_check_err:
                    logger.warning(f"[HEALTH-CHECK] diagnostic_pool check failed: {_pool_check_err}")

                last_sent_date = now.date()
        except Exception as e:
            logger.error(f"daily_digest_loop error: {e}")
        await asyncio.sleep(1200)


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _background_sync_task, _quick_sync_task, _analysis_queue_fallback_task

    # Initialize coaching system (creates collections and seeds training plans)
    try:
        await initialize_coaching_system(db)
    except Exception as e:
        logger.error(f"Error initializing coaching system: {e}")

    try:
        from services.game_review_validation_service import ensure_validation_indexes
        await ensure_validation_indexes(db)
    except Exception as e:
        logger.error(f"Error initializing Game Review validation indexes: {e}")

    try:
        from services.why_queue import ensure_indexes as ensure_why_queue_indexes
        await ensure_why_queue_indexes(db)
    except Exception as e:
        logger.error(f"Error initializing Why queue indexes: {e}")

    # The human-move opponent loads Maia once, in the background, only when
    # someone has it (docs/coaching_intelligence_scope.md, 1c).
    try:
        from coach_play import human_opponent as _human_opponent
        if os.environ.get(_human_opponent.FLAG_ENV, "").strip():
            app.state.human_opponent_warmup = asyncio.create_task(asyncio.to_thread(_human_opponent.warm))
    except Exception as e:
        logger.error(f"Human opponent warm-up not started: {e}")

    try:
        from services.coach_selected_review_service import (
            ensure_review_prescription_indexes,
        )
        await ensure_review_prescription_indexes(db)
    except Exception as e:
        logger.error(f"Error initializing Game Review prescription indexes: {e}")

    try:
        from services.game_tags import ensure_game_tag_indexes
        await ensure_game_tag_indexes(db)
    except Exception as e:
        logger.error(f"Error initializing game tag indexes: {e}")

    try:
        from services.coach_today_position import ensure_answer_indexes
        await ensure_answer_indexes(db)
    except Exception as e:
        logger.error(f"Error initializing home answer indexes: {e}")

    try:
        from services.diagnostic_reader import ensure_probe_indexes
        await ensure_probe_indexes(db)
    except Exception as e:
        logger.error(f"Error initializing probe answer indexes: {e}")

    # The coach's memory: one topic document per (student, topic). The unique
    # index must exist before the first write, or two concurrent first writes
    # make two documents.
    try:
        from services.coaching_relationship import ensure_indexes as ensure_coaching_topic_indexes
        await ensure_coaching_topic_indexes(db)
    except Exception as e:
        logger.error(f"Error initializing coaching topic indexes: {e}")

    _background_sync_task = asyncio.create_task(background_sync_loop())
    logger.info("Background sync scheduler started (6 hour interval)")

    # A deploy mid-game must not drop the guard: rebuild the in-process set of
    # players still in a live Lichess game from the durable rows, or the very
    # next request could serve one of them an evaluation.
    # If the load fails, the guard must fail CLOSED: it goes to the unknown
    # state (no fast path; each engine request checks the durable row, and any
    # doubt refuses), and a retry loop runs until the rows are read.
    from services import live_play_guard as _live_play_guard
    try:
        _still_playing = await _live_play_guard.load_live_players_from_db(db)
        if _still_playing:
            logger.warning(
                "Live play guard: %d player(s) mid-Lichess-game across this restart",
                _still_playing,
            )
    except Exception as e:
        logger.error(f"Live play guard: startup load failed: {e}")
        _live_play_guard._mark_state_unknown(f"startup raised: {e}")
    if _live_play_guard.state_unknown():
        asyncio.create_task(
            _live_play_guard.keep_loading_until_known(lambda: db)
        )

    # The guard above is only half of it. Rebuilding the set of blocked players
    # without rebuilding the GAMES leaves them locked out of the site AND
    # unable to move or resign: every one of those routes reads the in-process
    # `_GAMES`, which the restart emptied. Pick the streams back up so the
    # board, the moves and Resign all work across a deploy. Never fatal: a
    # failure here leaves exactly the behaviour we had before.
    try:
        from services import lichess_board_play as _live_play
        asyncio.create_task(_live_play.resume_live_games(db))
    except Exception as e:
        logger.error(f"Live play: could not start the resume of live games: {e}")

    asyncio.create_task(daily_digest_loop())
    logger.info("Daily digest scheduler started (mode=%s)" % os.environ.get("DIGEST_EMAILS_MODE", "dry"))

    _quick_sync_task = asyncio.create_task(quick_sync_loop())
    logger.info("Quick sync started (5 minute interval)")

    # Closes the detection half of "play -> review". quick_sync above finds a
    # finished game within 5 minutes; this notices it in seconds by watching
    # Lichess's free users/status endpoint, then fires that same sync. It never
    # imports anything itself and needs no OAuth scope.
    if LICHESS_LIVE_WATCH_ENABLED:
        from services.lichess_live_watch import live_watch_loop
        _lichess_live_watch_task = asyncio.create_task(
            live_watch_loop(db, LICHESS_LIVE_WATCH_INTERVAL_SECONDS)
        )
        logger.info(
            "Lichess live watch started (%ss interval)",
            LICHESS_LIVE_WATCH_INTERVAL_SECONDS,
        )
    else:
        logger.info("Lichess live watch disabled by LICHESS_LIVE_WATCH_ENABLED")

    if analysis_queue_fallback_enabled():
        _analysis_queue_fallback_task = asyncio.create_task(analysis_queue_fallback_loop())
    logger.info("Analysis queue fallback processor started")

    # 2026-07-03: Focus-outcome check runs every 6h to fire improved/regressed
    # resolutions so HomePage banners have live source of truth.
    try:
        from routes.academy import ensure_indexes as ensure_academy_indexes
        await ensure_academy_indexes(db)
    except Exception as e:
        logger.error(f"Error initializing academy indexes: {e}")
    from routes.academy import academy_week_loop
    asyncio.create_task(academy_week_loop())
    logger.info("Academy week builder started (2 hour interval)")

    _focus_outcome_task = asyncio.create_task(focus_outcome_loop())
    logger.info("Focus-outcome scheduler started (6 hour interval)")

    yield

    for task in [_background_sync_task, _quick_sync_task, _analysis_queue_fallback_task]:
        if task:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass

    client.close()
    logger.info("Application shutdown complete")


# ==================== APP CREATION ====================

app = FastAPI(
    title="Smart Chess Coach API",
    description="AI-Powered Chess Learning Platform with Stockfish Analysis and Personalized Coaching",
    version="1.0.0",
    lifespan=lifespan,
)

api_router = APIRouter(prefix="/api")


# ==================== ROOT ROUTES ====================

@api_router.get("/")
async def root():
    return {"message": "Smart Chess Coach API", "status": "running"}

# Flags whose state changes what a user is served. Listed explicitly
# rather than dumping os.environ, so a new secret can never leak here by
# being added to the environment.
_HEALTH_REPORTED_FLAGS = (
    "VERIFIED_CAPTIONS",
    "DISTILLED_CAPTIONS_ENABLED",
    "PERSONALIZED_GAME_REVIEW_COACH_ENABLED",
    "PERSONALIZED_GAME_REVIEW_QUALITY_V2_ENABLED",
    "PERSONAL_IMPROVEMENT_CYCLE_ENABLED",
    "PERSONAL_CURRICULUM_ENABLED",
    "COMPLETE_COACHING_SYSTEM_V1_ENABLED",
    "COACHING_CONTEXT_V1_ENABLED",
    "DETECTOR_QUALITY_GATE_ENFORCED",
    "MASTERY_STRICT_EVIDENCE",
    "PWC_SKILL_GATE_ENABLED",
    "PWC_UNIFIED_EXPERIENCE_V1_ENABLED",
    "PWC_GAP_ENRICHMENT",
)


@api_router.get("/health")
async def health():
    """Build identity, so it is always provable which code a user was served.

    Every field here is either a build argument or a module constant — this
    handler must stay free of DB work so it can be polled during a deploy.
    Secrets are never included: only the flag names in
    `_HEALTH_REPORTED_FLAGS` are read, and only their on/off state.
    """
    # Imported lazily: a failure to resolve a version must degrade this
    # endpoint to "unknown", never take the health check itself down.
    try:
        from services.game_decryption_v5_service import V5_COACHING_VERSION
        v5_version = V5_COACHING_VERSION
    except Exception:
        v5_version = None

    try:
        from analysis_worker import (
            ANALYSIS_ENGINE_VERSION,
            ANALYSIS_PIPELINE_VERSION,
        )
        worker_version = ANALYSIS_PIPELINE_VERSION
        engine_version = ANALYSIS_ENGINE_VERSION
    except Exception:
        worker_version = None
        engine_version = None

    return {
        "status": "healthy",
        "database": "connected",
        # 2026-08-07: plumbed so verify_deployment.py's commit-match check
        # can confirm the deployed container is actually the commit we
        # think we shipped. "unknown" until the image is built with
        # --build-arg GIT_COMMIT=$(git rev-parse HEAD) — see Dockerfile.
        "git_commit": os.environ.get("GIT_COMMIT", "unknown"),
        "build_timestamp": os.environ.get("BUILD_TIMESTAMP", "unknown"),
        "api_version": app.version,
        "worker_version": worker_version or "unknown",
        "engine_version": engine_version or "unknown",
        "v5_caption_version": v5_version if v5_version is not None else "unknown",
        "feature_flags": {
            name: os.environ.get(name)
            for name in _HEALTH_REPORTED_FLAGS
            if os.environ.get(name) is not None
        },
    }


app.include_router(api_router)


# ==================== REGISTER ALL ROUTE MODULES ====================

# --- Existing route modules (already extracted) ---
from routes import auth as auth_routes
from routes import waitlist as waitlist_routes
from routes import feedback as feedback_routes
from routes import games as games_routes
from routes import lab as lab_routes
from routes import reflect as reflect_routes
from routes import coaching_conversation as coaching_conversation_routes
from routes import concept_test as concept_test_routes
from routes import calculation_test as calculation_test_routes
from routes import motif_drill as motif_drill_routes
from routes import training as training_routes
from routes import coach as coach_routes
from routes import coach_play as coach_play_routes
from routes import journey as journey_routes
from routes import cognitive as cognitive_routes
from routes import behavioral as behavioral_routes
from routes import notifications as notifications_routes
from routes import missions as missions_routes
from routes import daily_fix as daily_fix_routes
from routes import settings as settings_routes
from routes import openings as openings_routes
from routes import admin_openings as admin_openings_routes
# All 523 detector catalogue rows: built, allowed to speak, and measured.
# Added 2026-12-05: "222 built, 12 that may speak" had never been visible
# anywhere a person could look.
from routes import admin_detector_catalogue as admin_detector_catalogue_routes
from routes import streak as streak_routes

# --- NEW route modules (extracted in this refactor) ---
from routes import voice as voice_routes
from routes import gamification as gamification_routes
from routes import admin as admin_routes
from routes import move_evaluation as move_evaluation_routes
from routes import caption_authoring as caption_authoring_routes
from routes import thinking as thinking_routes
from routes import home as home_routes
from routes import interactive as interactive_routes
from routes import analysis as analysis_routes
from routes import player as player_routes
from routes import training_advanced as training_advanced_routes
from routes import coach_advanced as coach_advanced_routes
from routes import coaching as coaching_routes
from routes import coaching_patterns as coaching_patterns_routes
from routes import oauth as oauth_routes
from routes import public_seo as public_seo_routes
from routes import billing as billing_routes
from routes import reviewer as reviewer_routes
from routes import diagnostic as diagnostic_routes
from routes import reply_check as reply_check_routes
from routes import product_events as product_events_routes
from routes import micro_assessment as micro_assessment_routes
from routes import behavior_study as behavior_study_routes
from routes import live_play as live_play_routes  # Play vs Human (Lichess)
from routes import line_board as line_board_routes
from routes import coach_watch as coach_watch_routes
from routes import academy_games as academy_games_routes


# ==================== INJECT DEPENDENCIES ====================

# Existing modules
auth_routes.set_db(db)
waitlist_routes.set_db(db)
feedback_routes.set_db(db)
games_routes.set_db(db)
lab_routes.set_db(db)
lab_routes.set_llm(call_llm)
reflect_routes.set_db(db)
coaching_conversation_routes.set_db(db)
concept_test_routes.set_db(db)
calculation_test_routes.set_db(db)
motif_drill_routes.set_db(db)
training_routes.set_db(db)
coach_routes.set_db(db)
coach_routes.set_llm(call_llm)
journey_routes.set_db(db)
journey_routes.set_sync_status(_sync_status, QUICK_SYNC_INTERVAL_SECONDS)
cognitive_routes.set_db(db)
behavioral_routes.set_db(db)
notifications_routes.set_db(db)
missions_routes.set_db(db)
daily_fix_routes.set_db(db)
missions_routes.set_mission_services(
    generate_daily_mission_fn=generate_daily_mission,
    start_mission_fn=start_mission,
    complete_mission_fn=complete_mission_service,
    extract_drill_positions_fn=extract_drill_positions,
    get_sample_drill_positions_fn=get_sample_drill_positions,
    pattern_focus_map=PATTERN_FOCUS_MAP,
    reward_event_type=RewardEventType,
    get_reward_message_fn=get_reward_message
)
settings_routes.set_db(db)
openings_routes.set_db(db)
openings_routes.set_llm(call_llm)
admin_openings_routes.set_db(db)
coach_play_routes.set_db(db)
coach_play_routes.set_llm(call_llm)
streak_routes.set_db(db)

# New modules
voice_routes.set_db(db)
voice_routes.set_tts(call_tts)
gamification_routes.set_db(db)
admin_routes.set_db(db)
thinking_routes.set_db(db)
home_routes.set_db(db)
interactive_routes.set_db(db)
interactive_routes.set_llm(call_llm)
analysis_routes.set_db(db)
analysis_routes.set_llm(call_llm)
player_routes.set_db(db)
player_routes.set_llm(call_llm)
training_advanced_routes.set_db(db)
training_advanced_routes.set_llm(call_llm)
coach_advanced_routes.set_db(db)
coach_advanced_routes.set_llm(call_llm)
coaching_routes.set_db(db)
coaching_patterns_routes.set_db(db)
oauth_routes.init_db(db)
billing_routes.set_db(db)
reviewer_routes.set_db(db)
diagnostic_routes.set_db(db)
product_events_routes.set_db(db)
micro_assessment_routes.set_db(db)
behavior_study_routes.set_db(db)
live_play_routes.set_db(db)


# ==================== REGISTER ROUTERS ====================

# Existing route modules
app.include_router(auth_routes.router, prefix="/api")
app.include_router(waitlist_routes.router, prefix="/api")
app.include_router(feedback_routes.router, prefix="/api")
app.include_router(games_routes.router, prefix="/api")
app.include_router(lab_routes.router, prefix="/api")
app.include_router(reflect_routes.router, prefix="/api")
app.include_router(coaching_conversation_routes.router, prefix="/api")
app.include_router(concept_test_routes.router, prefix="/api")
app.include_router(calculation_test_routes.router, prefix="/api")
app.include_router(motif_drill_routes.router, prefix="/api")
app.include_router(training_routes.router, prefix="/api")
app.include_router(coach_routes.router, prefix="/api")
app.include_router(journey_routes.router, prefix="/api")
app.include_router(cognitive_routes.router, prefix="/api")
app.include_router(behavioral_routes.router, prefix="/api")
app.include_router(notifications_routes.router, prefix="/api")
app.include_router(missions_routes.router, prefix="/api")
app.include_router(daily_fix_routes.router, prefix="/api")
app.include_router(settings_routes.router, prefix="/api")
app.include_router(openings_routes.router, prefix="/api")
app.include_router(admin_openings_routes.router, prefix="/api")
app.include_router(admin_detector_catalogue_routes.router, prefix="/api")
app.include_router(coach_play_routes.router, prefix="/api")
# Play vs Human. Every path under /coach/play/live is in the live-play guard's
# allowlist, which is why it keeps working while a Lichess game is live.
app.include_router(live_play_routes.router, prefix="/api")
app.include_router(streak_routes.router, prefix="/api")

# New route modules
app.include_router(voice_routes.router, prefix="/api")
app.include_router(gamification_routes.router, prefix="/api")
app.include_router(admin_routes.router, prefix="/api")
# Coach-reason capture for positional predicate authoring. Admin-only; the
# reasons are authoring input and are never shown to players.
from routes import admin_positional_reasons as admin_positional_reason_routes  # noqa: E402
admin_positional_reason_routes.set_db(db)
app.include_router(admin_positional_reason_routes.router, prefix="/api")
# Read what a shadow detector would actually say, and rule on it. Pre-launch,
# a claim nobody can see is a claim nobody can fix -- see the module docstring.
from routes import admin_detector_review as admin_detector_review_routes  # noqa: E402
admin_detector_review_routes.set_db(db)
app.include_router(admin_detector_review_routes.router, prefix="/api")

# The fourth geometry-gaps queue: Claude's reason for each silent position,
# with what the board said when it was tested. Same gate, same page.
from routes import admin_claude_reasons as admin_claude_reason_routes  # noqa: E402
admin_claude_reason_routes.set_db(db)
app.include_router(admin_claude_reason_routes.router, prefix="/api")
# The fifth queue: a coach says whether a real-game move showed the lesson's
# idea. Evidence only -- the shadow ledger is never written. See
# docs/phase1_lesson_evidence_review_scope.md.
from routes import admin_lesson_evidence as admin_lesson_evidence_routes  # noqa: E402
admin_lesson_evidence_routes.set_db(db)
app.include_router(admin_lesson_evidence_routes.router, prefix="/api")
# Academy pilot: academies, batches, children with parent consent, the weekly
# parent report and Win it back homework. See docs/academy_pilot_scope.md.
from routes import academy as academy_routes  # noqa: E402
academy_routes.set_db(db)
app.include_router(academy_routes.router, prefix="/api")
# First Steps for a signed-in student who is new to chess (/welcome). Shares
# the academy's class sessions and grading; see routes/first_steps.py.
from routes import first_steps as first_steps_routes  # noqa: E402
app.include_router(first_steps_routes.router, prefix="/api")
# The coach plan: costliest problem, the child's tap reflection, one rule.
# docs/coach_assistant_plan_scope.md (signed 2026-11-09).
from routes import academy_coach_plan as academy_plan_routes  # noqa: E402
app.include_router(academy_plan_routes.router, prefix="/api")
# Stockfish's move beside the move a human of that rating would actually
# play. Read-only: Maia2 runs on Mohit's machine and writes the collection,
# because the model needs ~800 MB resident and this box has none to spare
# until mongodb is capped and matrimonial moves off.
from routes import admin_maia_review as admin_maia_review_routes  # noqa: E402
admin_maia_review_routes.set_db(db)
app.include_router(admin_maia_review_routes.router, prefix="/api")
# Read the reasoning engine's own account of its work -- the eight steps, every
# question it asked, and what became of each answer. Read-only; the steps come
# from the engine so the page cannot drift from it. See
# docs/reasoning_trace_admin_scope.md.
from routes import admin_reasoning_trace as admin_reasoning_trace_routes  # noqa: E402
admin_reasoning_trace_routes.set_db(db)
app.include_router(admin_reasoning_trace_routes.router, prefix="/api")
# What the LLM is costing, by day, surface and user. Nothing was recorded
# before services/llm_usage.py: both provider calls received a `usage`
# object and dropped it, so the page reports only from the day the recorder
# shipped and says so. Prices live in data/llm_prices.json and are applied
# at read time, so a correction fixes history too.
from routes import admin_llm_cost as admin_llm_cost_routes  # noqa: E402
admin_llm_cost_routes.set_db(db)
app.include_router(admin_llm_cost_routes.router, prefix="/api")
caption_authoring_routes.set_db(db)
app.include_router(caption_authoring_routes.router, prefix="/api")
app.include_router(thinking_routes.router, prefix="/api")
app.include_router(home_routes.router, prefix="/api")
# Home 2: the owner's second Home, for trying the coach's talk.
from routes import home_two as home_two_routes  # noqa: E402
home_two_routes.set_db(db)
app.include_router(home_two_routes.router, prefix="/api")
# Home 3: Home 1's day and plan with Home 2's conversation, page-2 gate only.
from routes import home_three as home_three_routes  # noqa: E402
home_three_routes.set_db(db)
app.include_router(home_three_routes.router, prefix="/api")
# My Coach: the classroom page (HOME_AND_MY_COACH scope, piece 3), page-2 gate.
from routes import my_coach as my_coach_routes  # noqa: E402
my_coach_routes.set_db(db)
app.include_router(my_coach_routes.router, prefix="/api")
# The Home dashboard (HOME_AND_MY_COACH scope, piece 5), page-2 gate.
from routes import home_dashboard as home_dashboard_routes  # noqa: E402
home_dashboard_routes.set_db(db)
app.include_router(home_dashboard_routes.router, prefix="/api")
# The coach's memory of the student: what to talk about next, and what happened.
from routes import coach_relationship as coach_relationship_routes  # noqa: E402
coach_relationship_routes.set_db(db)
app.include_router(coach_relationship_routes.router, prefix="/api")
# Progress 2: the owner's second Progress, the coach's story of one student.
from routes import progress_two as progress_two_routes  # noqa: E402
progress_two_routes.set_db(db)
app.include_router(progress_two_routes.router, prefix="/api")
# Lessons built for one idea each (Milestone 6): Checks first.
from routes import lessons as lessons_routes  # noqa: E402
lessons_routes.set_db(db)
app.include_router(lessons_routes.router, prefix="/api")
app.include_router(interactive_routes.router, prefix="/api")
app.include_router(analysis_routes.router, prefix="/api")

# Move evaluation routes (Stockfish-based teaching captions)
move_evaluation_routes.set_db(db)
app.include_router(move_evaluation_routes.router, prefix="/api")
app.include_router(player_routes.router, prefix="/api")
app.include_router(training_advanced_routes.router, prefix="/api")
app.include_router(coach_advanced_routes.router, prefix="/api")
app.include_router(coaching_routes.router, prefix="/api")
app.include_router(oauth_routes.router, prefix="/api")
app.include_router(public_seo_routes.router, prefix="/api")
app.include_router(billing_routes.router, prefix="/api")
app.include_router(reviewer_routes.router, prefix="/api")
app.include_router(diagnostic_routes.router, prefix="/api")
reply_check_routes.set_db(db)
app.include_router(reply_check_routes.router, prefix="/api")
# docs/play_any_line_scope.md: play any line on the review board.
line_board_routes.set_db(db)
app.include_router(line_board_routes.router, prefix="/api")
# docs/coach_session_engine_scope.md: watch the game with the coach.
coach_watch_routes.set_db(db)
app.include_router(coach_watch_routes.router, prefix="/api")
academy_games_routes.set_db(db)
app.include_router(academy_games_routes.router, prefix="/api")
# Product events land in our own collection. Every track() call in the
# frontend was a no-op before this: posthog is never initialised.
app.include_router(
    product_events_routes.router, prefix="/api/analytics"
)
# The micro-assessment. Gated by MICRO_ASSESSMENT_ENABLED and, per
# user, by feature_flags.micro_assessment.enabled, so a limited pilot
# cohort is a flag grant rather than a deploy.
app.include_router(micro_assessment_routes.router, prefix="/api")
app.include_router(behavior_study_routes.router, prefix="/api")
app.include_router(coaching_patterns_routes.router, prefix="/api")

# Who sees a page 2. One server-side decision for every page-2 surface
# (Home 2 today; Progress 2 and the rest next), so three sessions cannot
# drift into three different answers. See services/page_two.py.
from routes import page_two as page_two_routes  # noqa: E402
app.include_router(page_two_routes.router, prefix="/api")


# ==================== CORS ====================

FRONTEND_URL = os.environ.get('FRONTEND_URL', 'https://chessguru.ai')

ALLOWED_ORIGINS = [
    FRONTEND_URL,
    "https://chessguru.ai",
    "https://www.chessguru.ai",
    "http://localhost:3000",
    "http://localhost:3001",
    "http://127.0.0.1:3000",
    "http://127.0.0.1:3001",
]

# The allowlist above was built and then ignored: allow_origins=["*"] with
# allow_credentials=True meant production echoed ANY Origin back with
# Access-Control-Allow-Credentials: true, so any website could make
# credentialed cross-origin requests to the API and read the responses.
# Verified live against https://evil.example before this fix.
#
# Note the browser rule this restores: "*" and credentials are mutually
# exclusive by spec, so the wildcard was not merely permissive, it defeated
# the point of the allowlist entirely.
# Nothing engine-derived may be served while a user is in a live Lichess game
# (docs/play_through_lichess_scope.md). Default-deny above the whole route
# table, because 163 endpoints can put a client-supplied position in front of
# the engine and guarding them one by one would miss the 164th.
#
# Added BEFORE CORSMiddleware on purpose. add_middleware prepends, so the last
# one added is outermost: CORS must wrap this, or our 403 reaches the browser
# as an opaque CORS failure instead of the sentence explaining why.
from services.live_play_guard import (  # noqa: E402
    LivePlayGuardMiddleware,
    set_db_provider as _set_live_play_db_provider,
)

_set_live_play_db_provider(lambda: db)
app.add_middleware(LivePlayGuardMiddleware)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Requested-With"],
)
