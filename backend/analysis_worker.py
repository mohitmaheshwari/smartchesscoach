"""
Analysis Worker - Separate Process for Stockfish Analysis

This worker runs independently from the web server and processes
game analysis jobs from the MongoDB queue.

Architecture:
┌──────────────┐       ┌──────────────┐       ┌──────────────┐
│  Web Server  │──────▶│  MongoDB     │──────▶│   Worker     │
│  (fast API)  │ queue │  (queue)     │ poll  │  (Stockfish) │
└──────────────┘       └──────────────┘       └──────────────┘

Benefits:
- Web server never blocks on Stockfish
- Can run multiple workers for parallelism
- Scales independently from web traffic
- Failed analyses don't crash the web server

Usage:
    python analysis_worker.py

Environment:
    MONGO_URL - MongoDB connection string
    DB_NAME - Database name
"""

import os
import sys
import time
import signal
import logging
import traceback
import threading
from contextlib import contextmanager
from datetime import datetime, timezone, timedelta
from pymongo import MongoClient
from dotenv import load_dotenv

# Load environment
load_dotenv()

# Add parent directory to path for imports
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from stockfish_service import analyze_game_with_stockfish
from services.trap_scanner import scan_pgn_for_traps, TRAP_SCANNER_VERSION
from services.user_opening_profile import (
    compute_opening_profile, persist_opening_profile,
)
from services.opening_deviation import (
    detect_opening_deviation, OPENING_DEVIATION_VERSION,
)
from services.llm_caption import captions_wanted
from services.coach_game_queue import go_through_one
from services.rating_resolver import resolve_game_user_rating
from config import STOCKFISH_DEPTH
from analysis.intent_recognition_service import recognize_intent, get_game_phase
from analysis.intent_quality_calibrator import calibrate_with_forcing_context, build_full_intent_explanation

# Focus Lock compliance (Step 9)
from coach_state.focus_lock_service import (
    calculate_compliance,
    update_lock_after_game,
    calculate_compliance_trend,
    focus_lock_from_db,
    focus_lock_to_db,
    should_trigger_deep_session,
    create_cycle_log,
    create_focus_lock,
)

# Module Trigger Service (Step 10)
from coach_state.module_trigger_service import (
    detect_module_for_game,
    check_auto_lock_condition,
    create_injection_record,
    get_focus_lock_lesson_for_module,
)

# Configure logging with more detail
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - [%(funcName)s:%(lineno)d] %(message)s'
)
logger = logging.getLogger('analysis_worker')

# Configuration
POLL_INTERVAL = 2  # Seconds between queue checks
# Set on a worker kept free for urgent games: it takes only rows at or above
# this priority (services/first_game.FIRST_GAME_PRIORITY is 100). 0 = takes all.
MIN_PRIORITY = int(os.getenv("ANALYSIS_MIN_PRIORITY", "0") or 0)
MAX_RETRIES = 3    # Max retries for failed analysis
def _worker_id() -> str:
    """Which worker, in a way that distinguishes two of them.

    This was `worker-{os.getpid()}`, and inside a container the main
    process is PID 1 -- so every replica reported `worker-1`. Five jobs
    across two containers all claimed to be the same worker, and when one
    game came back with no captions there was no way to tell which
    container had run it. That cost hours on 2026-10-23.

    The hostname is the container id under Docker, so the pair is unique
    and `docker logs <that id>` is the next step instead of a guess.
    """
    import socket
    try:
        host = socket.gethostname() or "nohost"
    except Exception:
        host = "nohost"
    return f"worker-{host}-{os.getpid()}"


WORKER_ID = _worker_id()

# Single source for the two identifiers stamped onto every analysis and
# reported by /api/health. `engine_version` used to be a bare "P2.4"
# literal at the write site, so the deployed value could not be read back
# without grepping the source of the running container.
ANALYSIS_ENGINE_VERSION = "P2.4"  # Step 6: Intent Recognition Layer
ANALYSIS_PIPELINE_VERSION = "P2.4"
JOB_TIMEOUT_MINUTES = 10
FAILED_RETRY_COOLDOWN_MINUTES = 20  # don't auto-retry a failure until it's this old (avoids tight loops on a live-bugged path)
FAILED_RETRY_BATCH = 25             # cap auto-retries per sweep (avoids thundering herd on a large backlog)
# Error substrings that mean the game will ALWAYS fail — never auto-retry these.
PERMANENT_FAILURE_MARKERS = ("too few moves", "no pgn", "no moves", "retry_exhausted", "max retries")
HEARTBEAT_INTERVAL = 30  # Seconds between heartbeat updates
# A job still beating after this long is wedged, not slow. The beat stops so
# the reaper can take it back. Games take 5-25 minutes on the shared box.
JOB_HARD_LIMIT_MINUTES = 60

# Graceful shutdown flag
shutdown_requested = False
last_heartbeat = time.time()


def _queue_error_payload(message: str) -> dict:
    now = datetime.now(timezone.utc)
    return {
        "last_error": message[:500],
        "last_error_at": now,
        "updated_at": now,
    }


def _opp_rating_for(game: dict, opp_color: str):
    """The opponent's rating, off the game document first.

    The enrichment falls back to the PGN's WhiteElo/BlackElo, and this
    morning that cost an afternoon: 108 of 200 of Mohit's games carry no
    Elo header at all, including every one of the three most recent, while
    `white_rating` / `black_rating` are present on 72.1% of them. Passing
    the better source in means the policy provider is not refused with
    `missing_measured_rating` on games we do have a rating for.

    Returns None when nothing is known, which the enrichment already
    handles by abstaining rather than guessing.
    """
    keys = (("white_rating", "black_rating")
            if str(opp_color).lower() == "white"
            else ("black_rating", "white_rating"))
    for key in (keys[0], "opponent_rating"):
        try:
            value = int(game.get(key) or 0)
        except (TypeError, ValueError):
            continue
        if value > 0:
            return value
    return None


def mover_is_user(move: dict, user_color, default: bool = True) -> bool:
    """Whose move this is, read off the board rather than off a flag.

    Not `is_opponent_move`: 130 of Mohit's games keep BOTH sides inside
    move_evaluations with the opponent's entries unflagged -- the field is
    missing entirely -- and every Play-with-Coach game has that shape.
    Trusting the flag there addresses the reader wrongly, as if they had  # allow-noncentral-caption
    played their opponent's move.

    Latent rather than shipped: the caption writer has never run on a PWC
    game (0 captions across 1,158 user moves in 120 of them, against 100 on
    imported games), so no wrong attribution has reached a screen. Deriving
    the mover means none will when it does.

    Not move-number parity either. In the user-only storage shape a black
    player's own moves are numbered 1, 2, 3..., so parity rejects half of
    them. The side to move in `fen_before` is true in every shape.

    `default` is used only when there is no readable FEN, and is the
    caller's own expectation for the list it is walking.
    """
    parts = (move.get("fen_before") or "").split()
    if len(parts) < 2 or parts[1] not in ("w", "b"):
        return default
    return (parts[1] == "w") == (str(user_color or "white").lower() == "white")


def calculate_turning_point_sync(move_evals, user_color, user_rating):
    """
    Calculate the true turning point of the game.
    
    Logic: Find the move with LARGEST EVAL DROP where opponent played accurately after.
    This identifies "the move that lost the game" rather than frustration blunders.
    """
    if not move_evals:
        return None
    
    def user_eval(eval_val, color):
        """Convert eval to user's perspective"""
        if eval_val is None:
            return 0
        return eval_val if color == "white" else -eval_val
    
    def is_user_move(move_num, user_clr):
        """Check if this move number belongs to user"""
        if user_clr == "white":
            return move_num % 2 == 1
        return move_num % 2 == 0
    
    turning_point_candidates = []
    
    for i, m in enumerate(move_evals):
        move_num = m.get("move_number", i + 1)
        
        if not is_user_move(move_num, user_color):
            continue
        
        eval_before = user_eval(m.get("eval_before"), user_color)
        eval_after = user_eval(m.get("eval_after"), user_color)
        cp_loss = abs(m.get("cp_loss", 0))
        eval_drop = eval_before - eval_after
        
        if cp_loss < 150:
            continue
        
        remaining_moves = move_evals[i + 1:]
        if not remaining_moves:
            continue
        
        # Check opponent's play in next 5 moves
        opponent_moves_checked = 0
        opponent_mistakes_immediate = 0
        max_user_recovery = eval_after
        
        for future_m in remaining_moves:
            future_move_num = future_m.get("move_number", 0)
            future_cp_loss = abs(future_m.get("cp_loss", 0))
            future_eval = user_eval(future_m.get("eval_after"), user_color)
            
            if future_eval > max_user_recovery:
                max_user_recovery = future_eval
            
            if not is_user_move(future_move_num, user_color):
                opponent_moves_checked += 1
                if future_cp_loss >= 100:
                    opponent_mistakes_immediate += 1
                if opponent_moves_checked >= 5:
                    break
        
        never_recovered = max_user_recovery < -150
        opponent_played_well_after = opponent_mistakes_immediate <= 1
        
        if never_recovered and opponent_played_well_after:
            # Categorize the turning point
            threat = m.get("threat", "")
            threat_lower = threat.lower() if threat else ""
            
            # Determine category
            category = "positional_mistake"
            category_label = "Positional Mistake"
            pattern_name = "Strategic Error"
            
            if "fork" in threat_lower:
                category, category_label, pattern_name = "tactical_blindness", "Tactical Blindness", "Fork"
            elif "pin" in threat_lower:
                category, category_label, pattern_name = "tactical_blindness", "Tactical Blindness", "Pin"
            elif "battery" in threat_lower or ("queen" in threat_lower and "bishop" in threat_lower):
                category, category_label, pattern_name = "piece_coordination", "Piece Coordination", "Queen + Bishop Battery"
            elif "mate" in threat_lower or "checkmate" in threat_lower:
                category, category_label, pattern_name = "king_safety", "King Safety Neglect", "Mate Threat"
            elif "hanging" in threat_lower or "undefended" in threat_lower:
                category, category_label, pattern_name = "one_move_blunder", "One-Move Blunder", "Hanging Piece"
            elif "back rank" in threat_lower:
                category, category_label, pattern_name = "king_safety", "King Safety Neglect", "Back Rank Weakness"
            elif cp_loss >= 400:
                category, category_label, pattern_name = "one_move_blunder", "One-Move Blunder", "Major Oversight"
            
            turning_point_candidates.append({
                "move_number": move_num,
                "move": m.get("move"),
                "best_move": m.get("best_move"),
                "eval_before": m.get("eval_before"),
                "eval_after": m.get("eval_after"),
                "cp_loss": cp_loss,
                "eval_drop": eval_drop,
                "fen_before": m.get("fen_before"),
                "threat": threat,
                "category": category,
                "category_label": category_label,
                "pattern_name": pattern_name,
                "training_focus": {
                    "tactical_blindness": "tactics",
                    "threat_ignorance": "threat_awareness",
                    "piece_coordination": "piece_coordination",
                    "king_safety": "king_safety",
                    "one_move_blunder": "blunder_check",
                    "positional_mistake": "positional"
                }.get(category, "general")
            })
    
    if turning_point_candidates:
        return max(turning_point_candidates, key=lambda x: x["eval_drop"])
    
    return None


def signal_handler(signum, frame):
    """Handle shutdown signals gracefully"""
    global shutdown_requested
    logger.info(f"Received signal {signum}, shutting down gracefully...")
    shutdown_requested = True


def ensure_stockfish_installed():
    """
    Check if Stockfish is installed, and install it if not.
    Returns True if Stockfish is available, False otherwise.
    """
    from config import STOCKFISH_PATH
    import shutil
    
    # Check if stockfish exists at configured path or system PATH
    if STOCKFISH_PATH and os.path.exists(STOCKFISH_PATH):
        logger.info(f"Stockfish found at {STOCKFISH_PATH}")
        return True
    
    found_bin = shutil.which("stockfish") or shutil.which("stockfish.exe")
    if found_bin:
        logger.info(f"Stockfish found at {found_bin}")
        return True

    if os.name == 'nt':
        return False
    
    # Stockfish not found - try to install it
    logger.warning("Stockfish not found. Attempting to install...")
    
    try:
        import subprocess
        
        # Update apt and install stockfish
        logger.info("Running: apt-get update && apt-get install -y stockfish")
        result = subprocess.run(
            ['sudo', 'apt-get', 'update'],
            capture_output=True,
            text=True,
            timeout=60
        )
        
        if result.returncode != 0:
            logger.error(f"apt-get update failed: {result.stderr}")
            return False
        
        result = subprocess.run(
            ['sudo', 'apt-get', 'install', '-y', 'stockfish'],
            capture_output=True,
            text=True,
            timeout=120
        )
        
        if result.returncode == 0:
            logger.info("Stockfish installed successfully!")
            return True
        else:
            logger.error(f"Failed to install Stockfish: {result.stderr}")
            return False
            
    except subprocess.TimeoutExpired:
        logger.error("Timeout while installing Stockfish")
        return False
    except Exception as e:
        logger.error(f"Error installing Stockfish: {e}")
        return False


def _not_before(moment, start) -> bool:
    """moment >= start, for times Mongo hands back without a zone."""
    if not (isinstance(moment, datetime) and isinstance(start, datetime)):
        return False
    return moment.replace(tzinfo=None) >= start.replace(tzinfo=None)


def cleanup_stuck_jobs(db):
    """
    Find and reset jobs that have been stuck in 'processing' state for too long.
    This handles cases where the worker crashed mid-analysis.
    """
    timeout_threshold = datetime.now(timezone.utc) - timedelta(minutes=JOB_TIMEOUT_MINUTES)
    
    # Find stuck jobs
    stuck_jobs = db.analysis_queue.find({
        "status": "processing",
        "$or": [
            {"last_heartbeat": {"$lt": timeout_threshold}},
            {
                "last_heartbeat": {"$exists": False},
                "started_at": {"$lt": timeout_threshold}
            }
        ]
    })
    
    stuck_count = 0
    for job in stuck_jobs:
        game_id = job.get("game_id")
        # Write back by _id, NOT by game_id. `analysis_queue` is not unique on
        # game_id, and when a game has two rows this loop read the stuck one
        # and then updated whichever matched first -- usually the other one.
        # Measured 2026-10-20 on game 56b6c294: one row pending with
        # retry_count 7623, beside the row actually stuck since 02:45 with no
        # retry_count at all. The reaper had been "resetting" the wrong row
        # once per worker start for long enough to count past seven thousand,
        # the real row was never touched, and deploy check 6 therefore failed
        # on a stale heartbeat that no restart could clear.
        job_selector = {"_id": job["_id"]}
        started_at = job.get("started_at")
        retry_count = job.get("retry_count", 0)
        worker_id = job.get("worker_id", "unknown")
        
        logger.warning(f"Found stuck job: {game_id} (worker: {worker_id}, started: {started_at}, retries: {retry_count})")

        # The worker died, but after it had published the review. Reading the
        # game again would change grades under a student who may have the page
        # open. Publication has to be THIS run's: a game sent back on purpose
        # carries an older analysis and still needs its new one.
        game = db.games.find_one(
            {"game_id": game_id}, {"_id": 0, "is_analyzed": 1, "analyzed_at": 1}) or {}
        if game.get("is_analyzed") and _not_before(game.get("analyzed_at"), started_at):
            db.analysis_queue.update_one(job_selector, {"$set": {
                "status": "completed",
                "completed_at": game["analyzed_at"],
                "retrying": False,
                "reset_reason": "worker stopped after publishing; not read again",
                "updated_at": datetime.now(timezone.utc),
            }})
            stuck_count += 1
            continue

        if retry_count >= MAX_RETRIES:
            # Mark as permanently failed
            db.analysis_queue.update_one(
                job_selector,
                {
                    "$set": {
                        "status": "failed",
                        "failed_at": datetime.now(timezone.utc),
                        "failure_reason": "retry_exhausted_timeout",
                        "retrying": False,
                        **_queue_error_payload(
                            f"Timed out after {JOB_TIMEOUT_MINUTES} minutes while processing (max retries exceeded)"
                        )
                    }
                }
            )
            db.games.update_one(
                {"game_id": game_id},
                {"$set": {
                    "analysis_status": "failed",
                    "analysis_error": f"Timed out after {JOB_TIMEOUT_MINUTES} minutes while processing"
                }}
            )
            logger.error(f"Job {game_id} permanently failed after {MAX_RETRIES} retries")
        else:
            # Reset to pending for retry
            db.analysis_queue.update_one(
                job_selector,
                {
                    "$set": {
                        "status": "pending",
                        "started_at": None,
                        "last_heartbeat": None,
                        "worker_id": None,
                        "last_reset_at": datetime.now(timezone.utc),
                        "reset_reason": f"Timeout after {JOB_TIMEOUT_MINUTES} min (attempt {retry_count + 1})",
                        "retrying": True,
                        "last_retry_at": datetime.now(timezone.utc),
                        **_queue_error_payload(
                            f"Analysis worker timed out after {JOB_TIMEOUT_MINUTES} minutes. Retrying attempt {retry_count + 1} of {MAX_RETRIES}."
                        )
                    },
                    "$inc": {"retry_count": 1}
                }
            )
            db.games.update_one(
                {"game_id": game_id},
                {"$set": {"analysis_status": "retrying", "analysis_error": None}}
            )
            logger.info(f"Reset stuck job {game_id} for retry (attempt {retry_count + 1}/{MAX_RETRIES})")
        
        stuck_count += 1
    
    if stuck_count > 0:
        logger.info(f"Cleaned up {stuck_count} stuck jobs")

    # ── Auto-retry FAILED jobs that hit a TRANSIENT error ──────────────
    # A code exception marks the job status="failed" immediately; the stuck-job
    # reaper above only sees status="processing", so exception-failed jobs never
    # retry and silently strand forever (this is exactly what stranded ~200 games
    # in the 'str'.get regression). Retry transient failures up to MAX_RETRIES;
    # NEVER retry permanent ones (too-few-moves / no-pgn — they'll always fail).
    retry_cutoff = datetime.now(timezone.utc) - timedelta(minutes=FAILED_RETRY_COOLDOWN_MINUTES)
    requeued = 0
    # Cooldown is filtered in the Mongo query (Mongo compares datetimes tz-safely,
    # avoiding naive-vs-aware errors); a missing failed_at counts as old enough.
    #
    # The cap is on retries MADE, not on rows READ. This was
    # `.find(...).limit(FAILED_RETRY_BATCH)`, and the skip rules below need the
    # game, which the query cannot see. Production on 2026-11-09 had 449 failed
    # rows; the first 25 in scan order all belonged to games another job had
    # since analysed, so every pass read those same 25, skipped them all, and
    # the 396 unanalysed games behind them -- 367 from one outage on
    # 2026-08-28/29 -- were never retried.
    candidates = list(db.analysis_queue.find({
        "status": "failed",
        "retry_count": {"$lt": MAX_RETRIES},
        "$or": [{"failed_at": {"$lt": retry_cutoff}}, {"failed_at": {"$exists": False}}],
    }, {"_id": 1, "game_id": 1, "retry_count": 1, "error": 1, "failure_reason": 1}))
    game_ids = list({j.get("game_id") for j in candidates if j.get("game_id")})
    games_by_id = {}
    if game_ids:
        # One read for every candidate, and the PGN reduced to "has one" so
        # a sweep does not pull every failed game's full text each minute.
        for g in db.games.aggregate([
            {"$match": {"game_id": {"$in": game_ids}}},
            {"$project": {"_id": 0, "game_id": 1, "is_analyzed": 1, "analysis_error": 1,
                          "pgn": {"$gt": [{"$strLenCP": {"$ifNull": ["$pgn", ""]}}, 0]}}},
        ]):
            games_by_id[g["game_id"]] = g
    for job in candidates:
        if requeued >= FAILED_RETRY_BATCH:
            break
        game_id = job.get("game_id")
        if not game_id:
            continue
        # Only retry if the game still needs analysis and has a PGN to work from.
        g = games_by_id.get(game_id)
        if not g or g.get("is_analyzed") or not g.get("pgn"):
            continue
        err_l = (str(g.get("analysis_error") or "") + " " + str(job.get("error") or job.get("failure_reason") or "")).lower()
        if any(m in err_l for m in PERMANENT_FAILURE_MARKERS):
            continue  # permanent failure — retrying is pointless
        # By _id, for the same reason as the stuck-job reaper above: this read
        # a FAILED row from a cursor, and a game_id selector can land the
        # write on a different row of the same game. When it does, the failed
        # row keeps its low retry_count, so it is re-found on every pass and
        # the increment piles onto whichever row matched first. Production
        # carried one at retry_count 960,608 beside two failed rows untouched
        # since July -- a retry loop that never retried anything and never
        # stopped counting.
        db.analysis_queue.update_one(
            {"_id": job["_id"]},
            {"$set": {"status": "pending", "started_at": None, "last_heartbeat": None,
                      "worker_id": None, "retrying": True, "last_retry_at": datetime.now(timezone.utc),
                      "reset_reason": f"auto-retry transient failure (attempt {job.get('retry_count', 0) + 1}/{MAX_RETRIES})"},
             "$inc": {"retry_count": 1}}
        )
        db.games.update_one({"game_id": game_id},
                            {"$set": {"analysis_status": "retrying", "analysis_error": None}})
        requeued += 1
    if requeued:
        logger.info(f"Auto-retried {requeued} transient-failed jobs (attempt-capped at {MAX_RETRIES})")


def get_database():
    """Connect to MongoDB"""
    mongo_url = os.environ.get('MONGO_URL')
    db_name = os.environ.get('DB_NAME', 'chess_coach')
    
    if not mongo_url:
        raise ValueError("MONGO_URL environment variable not set")
    
    client = MongoClient(mongo_url)
    db = client[db_name]
    # The worker is a separate process, so server.py's wiring does not
    # reach it -- and it is the biggest LLM spender in the product, one
    # caption call per faulted move. Without this its calls record nowhere
    # and the cost page shows a fraction of the bill.
    try:
        from services import llm_usage
        llm_usage.set_db(db)
    except Exception as exc:
        logger.warning("[llm_usage] worker not wired for cost "
                       "recording: %r", exc)
    return db


def update_job_heartbeat(db, game_id):
    """Update job heartbeat to indicate worker is still alive"""
    global last_heartbeat
    current_time = time.time()
    
    if current_time - last_heartbeat >= HEARTBEAT_INTERVAL:
        # Scoped to THIS worker's row. claim_next_job filters on
        # status="pending" only, with no uniqueness on game_id, so two rows
        # for one game can both be claimed and both sit in "processing". A
        # selector of game_id alone then refreshes whichever matched first --
        # possibly another worker's row -- leaving this worker's row to go
        # stale while it is still working, which the reaper then resets
        # underneath it. A worker holds at most one processing row at a time,
        # so worker_id makes this unambiguous.
        db.analysis_queue.update_one(
            {"game_id": game_id, "status": "processing",
             "worker_id": WORKER_ID},
            {"$set": {
                "last_heartbeat": datetime.now(timezone.utc),
                "updated_at": datetime.now(timezone.utc)
            }}
        )
        last_heartbeat = current_time
        logger.debug(f"Updated heartbeat for {game_id}")


def _beat_until(db, game_id, stop: threading.Event) -> None:
    deadline = time.time() + JOB_HARD_LIMIT_MINUTES * 60
    while not stop.wait(HEARTBEAT_INTERVAL) and time.time() < deadline:
        try:
            now = datetime.now(timezone.utc)
            db.analysis_queue.update_one(
                {"game_id": game_id, "status": "processing", "worker_id": WORKER_ID},
                {"$set": {"last_heartbeat": now, "updated_at": now}},
            )
        except Exception as exc:
            logger.warning(f"Heartbeat for {game_id} failed: {exc}")


@contextmanager
def job_heartbeat(db, game_id):
    """Beat for as long as this process is alive and working on the job.

    The only other beats sat at four points inside process_job, none of them
    during the Stockfish pass or the steps after it, so a healthy game over
    ten minutes looked dead. The reaper handed it to a second worker while the
    first carried on: 569611dc ran on two workers at once on 2026-11-07. With a
    beat from its own thread, a silent job now means a dead process.
    """
    stop = threading.Event()
    thread = threading.Thread(target=_beat_until, args=(db, game_id, stop),
                              name=f"heartbeat-{game_id}", daemon=True)
    thread.start()
    try:
        yield
    finally:
        stop.set()
        thread.join(timeout=5)


def claim_next_job(db):
    """
    Atomically claim the next pending job from the queue.
    Uses findOneAndUpdate to prevent race conditions with multiple workers.
    
    Returns:
        The job document if found, None otherwise
    """
    from services.first_game import EXPRESS_HOLD_FIELD
    job = db.analysis_queue.find_one_and_update(
        {
            "status": "pending",
            # The express worker takes only first games. Every other worker
            # leaves a first game alone while it is held for the express
            # worker (services/first_game.express_hold), then may take it.
            **({"priority": {"$gte": MIN_PRIORITY}} if MIN_PRIORITY else
               {"$nor": [{EXPRESS_HOLD_FIELD: {"$gt": datetime.now(timezone.utc)}}]}),
            # Optional: Add retry logic for failed jobs
            "$or": [
                {"retry_count": {"$exists": False}},
                {"retry_count": {"$lt": MAX_RETRIES}}
            ]
        },
        {
            "$set": {
                "status": "processing",
                "worker_id": WORKER_ID,
                "started_at": datetime.now(timezone.utc),
                "last_heartbeat": datetime.now(timezone.utc),
                "retrying": False,
                "updated_at": datetime.now(timezone.utc)
            }
        },
        # 2026-06-06: priority-first, then FIFO. Live games (freshly
        # finished, enqueued by the import path) get priority=10 so they
        # jump ahead of bulk re-analysis jobs (priority=0 or missing).
        # MongoDB sorts missing fields as null; with priority DESC, null
        # sorts LAST — so legacy/bulk jobs without a priority field fall
        # behind explicit high-priority live games. Within the same
        # priority, oldest-first (queued_at ASC) preserves fairness.
        # Prevents the "900 bulk jobs block a game I just played" problem.
        sort=[("priority", -1), ("queued_at", 1)],
        return_document=True
    )
    return job


def _calc_trend_sync(recent: list, historical: list) -> str:
    """Returns one of 'improving' | 'regressing' | 'stuck'.

    REVISED after the per-claim verifier found 15/45 users where the
    blunder-only trend disagreed with the accuracy-delta trend by 1.5+
    percentage points. Root cause: a user can keep the same blunder count
    while making more good moves, or vice versa — blunder count alone
    misses the broader skill move.

    v2: vote across BOTH signals (blunders-per-game AND accuracy):
      - If both say improving → improving (high confidence)
      - If both say regressing → regressing
      - If they disagree → return whichever shows the bigger relative move
      - Otherwise → stuck
    """
    if len(recent) < 3:
        return "stuck"

    def _avg(games, key, default=0.0):
        if not games:
            return default
        vals = [g.get(key, default) or default for g in games]
        return sum(vals) / len(vals)

    if not historical:
        mid = len(recent) // 2
        older_set, newer_set = recent[mid:], recent[:mid]
    else:
        older_set, newer_set = historical, recent

    # Signal 1: blunders/game (lower = better)
    bl_older = _avg(older_set, "blunders")
    bl_newer = _avg(newer_set, "blunders")
    bl_delta = bl_newer - bl_older  # negative = improving

    # Signal 2: accuracy (higher = better) — only some game entries carry it
    acc_older = _avg([g for g in older_set if g.get("accuracy")], "accuracy")
    acc_newer = _avg([g for g in newer_set if g.get("accuracy")], "accuracy")
    acc_delta = acc_newer - acc_older  # positive = improving

    # Classify each signal
    bl_says = "improving" if bl_delta < -0.2 else ("regressing" if bl_delta > 0.2 else "stuck")
    if acc_older > 0 and acc_newer > 0:
        acc_says = "improving" if acc_delta > 1.5 else ("regressing" if acc_delta < -1.5 else "stuck")
    else:
        acc_says = None

    # Combine: agreement is strongest signal; disagreement picks bigger move
    if acc_says is None:
        return bl_says
    if bl_says == acc_says:
        return bl_says
    # Disagree — accuracy is the more reliable signal for "skill change"
    return acc_says


# Map the 9 cognitive_gap values (set by the analyzer per-move) to the
# (category, subcategory) pairs the player_profile schema expects.
# Anything unknown falls back to a magnitude-only label so we never silently
# drop a blunder. See WEAKNESS_CATEGORIES in player_profile_service.py.
_COGNITIVE_GAP_TO_WEAKNESS = {
    "piece_safety":       ("tactical",            "one_move_blunders"),
    "missed_tactic":      ("tactical",            "fork_misses"),
    "tactical_oversight": ("tactical",            "discovered_attack_misses"),
    "calculation_depth":  ("tactical",            "removal_of_defender_misses"),
    "king_safety":        ("king_safety",         "ignoring_king_safety_threats"),
    "pawn_structure":     ("strategic",           "pawn_structure_damage"),
    "piece_activity":     ("strategic",           "poor_piece_activity"),
    "opening_knowledge":  ("opening_principles",  "neglecting_development"),
    "endgame_technique":  ("endgame_fundamentals","king_activity_neglect"),
}


def cognitive_gap_to_weakness(cog_gap, cp_loss: int, eval_type: str):
    """Return (category, subcategory) for a single bad move, or None to skip.

    Priority:
      1) Use the per-move cognitive_gap label if the analyzer set it.
      2) Otherwise, fall back to a magnitude-only label so the user still
         gets credit (badly) for the move.
    """
    if cog_gap and cog_gap in _COGNITIVE_GAP_TO_WEAKNESS:
        cat, sub = _COGNITIVE_GAP_TO_WEAKNESS[cog_gap]
        return {"category": cat, "subcategory": sub, "source": "cognitive_gap"}

    # Fallback: only magnitude
    if eval_type == "blunder" and cp_loss > 600:
        return {"category": "tactical", "subcategory": "discovered_attack_misses",
                "source": "magnitude_severe"}
    if eval_type in ("blunder", "mistake"):
        return {"category": "tactical", "subcategory": "one_move_blunders",
                "source": "magnitude"}
    return None


def update_player_profile_sync(db, user_id: str, game_id: str, blunders: int, mistakes: int, best_moves: int, move_evaluations: list):
    """
    Synchronous version of profile update for the analysis worker.
    Updates player stats and recalculates top weaknesses.
    """
    try:
        current_time = datetime.now(timezone.utc)
        
        profile = db.player_profiles.find_one({"user_id": user_id})
        if not profile:
            logger.warning(f"No profile found for user {user_id} - skipping profile update")
            return
        
        # Update game counts
        games_analyzed = profile.get("games_analyzed_count", 0) + 1
        total_blunders = profile.get("total_blunders", 0) + blunders
        total_mistakes = profile.get("total_mistakes", 0) + mistakes
        total_best_moves = profile.get("total_best_moves", 0) + best_moves
        
        # Extract weaknesses from move evaluations.
        # Primary signal: per-move `cognitive_gap` tag (9 distinct categories).
        # Falls back to magnitude-only labels for moves without a gap.
        # See cognitive_gap_to_weakness() below for the mapping.
        identified_weaknesses = []
        for m in move_evaluations:
            eval_type = m.get("evaluation")
            cp_loss = m.get("cp_loss", 0)
            cog_gap = m.get("cognitive_gap")

            if eval_type not in ("blunder", "mistake"):
                continue  # skip best/good/inaccuracy moves

            mapped = cognitive_gap_to_weakness(cog_gap, cp_loss, eval_type)
            if mapped:
                identified_weaknesses.append(mapped)
        
        # Update weakness tracking
        current_weaknesses = profile.get("top_weaknesses", [])
        
        # Count new weaknesses
        weakness_counts = {}
        for w in identified_weaknesses:
            key = f"{w['category']}:{w['subcategory']}"
            weakness_counts[key] = weakness_counts.get(key, 0) + 1
        
        # Update existing weaknesses or add new ones
        for key, count in weakness_counts.items():
            category, subcategory = key.split(":")
            found = False
            for w in current_weaknesses:
                if w.get("category") == category and w.get("subcategory") == subcategory:
                    w["occurrence_count"] = w.get("occurrence_count", 0) + count
                    w["last_occurrence"] = current_time.isoformat()
                    # Recalculate decayed score
                    w["decayed_score"] = round(w["occurrence_count"] * 1.0, 2)  # Simple score for now
                    found = True
                    break
            
            if not found:
                current_weaknesses.append({
                    "category": category,
                    "subcategory": subcategory,
                    "occurrence_count": count,
                    "first_occurrence": current_time.isoformat(),
                    "last_occurrence": current_time.isoformat(),
                    "decayed_score": round(count * 1.0, 2)
                })
        
        # Sort by decayed score
        current_weaknesses.sort(key=lambda x: x.get("decayed_score", 0), reverse=True)
        
        # Keep top 10
        top_weaknesses = current_weaknesses[:10]

        # Two-sided motif profile (fork; pin/skewer to follow) — incremental merge of
        # THIS game's tallies, both sides via the verified detector. Raw totals stored;
        # verdict applied at read time. docs/motif_profile_scope.md
        motif_profile = profile.get("motif_profile")
        motif_recognition = profile.get("motif_recognition")
        motif_anticipation = profile.get("motif_anticipation")
        try:
            from services.motif_profile_service import (
                compute_game_motifs, merge_motifs,
                compute_game_recognition, merge_recognition,
                compute_game_anticipation, merge_anticipation,
            )
            motif_profile = merge_motifs(
                motif_profile, compute_game_motifs(move_evaluations, game_id=game_id))
            # Per-opportunity recognition (offense), stored per-game with the game date so
            # the read endpoint can window to last-N-days. docs/motif_recognition_card_scope.md
            game_doc = db.games.find_one({"game_id": game_id}, {"_id": 0, "date_played": 1}) or {}
            motif_recognition = merge_recognition(
                motif_recognition, game_id, game_doc.get("date_played"),
                compute_game_recognition(move_evaluations))
            # DEFENSE anticipation (the mirror, Skill 3 — do you see motifs coming?).
            motif_anticipation = merge_anticipation(
                motif_anticipation, game_id, game_doc.get("date_played"),
                compute_game_anticipation(move_evaluations))
        except Exception as _motif_err:
            logger.warning(f"motif profile update failed for {user_id}: {_motif_err}")

        # Coordination / prophylaxis gap rollup (docs/coaching_pattern_detectors_scope.md).
        # The per-move tags above (coordination_gap/coordination_confidence,
        # prophylaxis_gap/prophylaxis_confidence on each move_eval) were always
        # being written -- but nothing ever rolled them up into the
        # player_profiles.coordination_gap / .prophylaxis_gap summary shape
        # routes/coaching_patterns.py actually reads, so those 2 of the Lab
        # page's 5 pattern cards silently showed "no gap" for every user, every
        # time. Fixed 2026-08-03. Incremental merge, same style as motif_profile
        # above -- raw counts accumulate across games, confidence is a
        # count-weighted running average so one game can't swing it wildly.
        try:
            from collections import Counter as _Counter

            prior_coord = profile.get("coordination_gap") or {}
            prior_proph = profile.get("prophylaxis_gap") or {}

            game_coord = [
                (m.get("coordination_confidence", 0.0), m.get("coordination_gap"))
                for m in move_evaluations if m.get("coordination_gap")
            ]
            game_proph_confs = [
                m.get("prophylaxis_confidence", 0.0) for m in move_evaluations if m.get("prophylaxis_gap")
            ]

            prior_coord_count = int(prior_coord.get("example_count", 0) or 0)
            coord_count = prior_coord_count + len(game_coord)
            if game_coord:
                new_avg = sum(c for c, _ in game_coord) / len(game_coord)
                prior_conf = float(prior_coord.get("confidence", 0.0) or 0.0)
                blended = (
                    (prior_conf * prior_coord_count + new_avg * len(game_coord)) / coord_count
                    if prior_coord_count else new_avg
                )
                gap_type = _Counter(t for _, t in game_coord).most_common(1)[0][0]
                coordination_gap = {
                    "has_gap": coord_count >= 3,  # conservative floor, avoids single-instance noise
                    "gap_type": gap_type,
                    "confidence": round(blended, 2),
                    "example_count": coord_count,
                }
            else:
                coordination_gap = {**prior_coord, "example_count": coord_count} if prior_coord else {"has_gap": False}

            prior_proph_count = int(prior_proph.get("reactive_count", 0) or 0)
            proph_count = prior_proph_count + len(game_proph_confs)
            if game_proph_confs:
                new_avg = sum(game_proph_confs) / len(game_proph_confs)
                prior_conf = float(prior_proph.get("confidence", 0.0) or 0.0)
                blended = (
                    (prior_conf * prior_proph_count + new_avg * len(game_proph_confs)) / proph_count
                    if prior_proph_count else new_avg
                )
                # Simple 2-point trend (this game's rate vs the cumulative rate
                # before it) -- only once there's enough prior data to compare
                # against; thin data stays "unknown" rather than a fake signal.
                trend = "unknown"
                prior_games_with_data = int(prior_proph.get("_games_with_data", 0) or 0)
                if prior_games_with_data >= 2:
                    prior_rate = prior_proph_count / prior_games_with_data
                    this_rate = len(game_proph_confs)
                    if this_rate > prior_rate * 1.2:
                        trend = "increasing"
                    elif this_rate < prior_rate * 0.8:
                        trend = "decreasing"
                    else:
                        trend = "stable"
                prophylaxis_gap = {
                    "has_gap": proph_count >= 3,
                    "reactive_count": proph_count,
                    "confidence": round(blended, 2),
                    "trend": trend,
                    "_games_with_data": prior_games_with_data + 1,
                }
            else:
                prophylaxis_gap = {**prior_proph, "reactive_count": proph_count} if prior_proph else {"has_gap": False}
        except Exception as _pattern_rollup_err:
            logger.warning(f"coordination/prophylaxis gap rollup failed for {user_id}: {_pattern_rollup_err}")
            coordination_gap = profile.get("coordination_gap") or {"has_gap": False}
            prophylaxis_gap = profile.get("prophylaxis_gap") or {"has_gap": False}

        # Compute improvement_trend from blunders-per-game over last N games.
        # This was previously calculated only by an async path that the worker
        # didn't call — so 0/55 profiles had it. Now it's computed inline.
        recent_perf = profile.get("recent_performance", [])
        this_game_perf = {
            "game_id": game_id,
            "blunders": blunders,
            "mistakes": mistakes,
            "best_moves": best_moves,
            "date": current_time.isoformat(),
        }
        recent_perf.insert(0, this_game_perf)
        recent_perf = recent_perf[:10]  # keep last 10
        historical_perf = profile.get("historical_performance", [])
        if profile.get("recent_performance") and len(profile["recent_performance"]) >= 10:
            # roll the 11th-oldest out of recent into historical
            historical_perf = ([profile["recent_performance"][9]] + historical_perf)[:20]

        improvement_trend = _calc_trend_sync(recent_perf, historical_perf)

        # Compute rolling average_accuracy from per-game stockfish accuracies.
        # We don't keep a per-user accuracy history field, so derive from the
        # last 20 game_analyses for this user.
        recent_acc_cur = db.game_analyses.find(
            {"user_id": user_id, "stockfish_analysis.accuracy": {"$exists": True}},
            {"stockfish_analysis.accuracy": 1}
        ).sort("analyzed_at", -1).limit(20)
        accs = []
        for a in recent_acc_cur:
            v = (a.get("stockfish_analysis") or {}).get("accuracy")
            if isinstance(v, (int, float)) and v > 0:
                accs.append(float(v))
        average_accuracy = round(sum(accs) / len(accs), 1) if accs else None

        # Update profile
        update_doc = {
            "games_analyzed_count": games_analyzed,
            "total_blunders": total_blunders,
            "total_mistakes": total_mistakes,
            "total_best_moves": total_best_moves,
            "top_weaknesses": top_weaknesses,
            "motif_profile": motif_profile,
            "motif_recognition": motif_recognition,
            "motif_anticipation": motif_anticipation,
            "coordination_gap": coordination_gap,
            "prophylaxis_gap": prophylaxis_gap,
            "recent_performance": recent_perf,
            "historical_performance": historical_perf,
            "improvement_trend": improvement_trend,
            "last_updated": current_time.isoformat(),
        }
        if average_accuracy is not None:
            update_doc["average_accuracy"] = average_accuracy
        db.player_profiles.update_one({"user_id": user_id}, {"$set": update_doc}, upsert=True)
        
        logger.info(f"Updated profile for {user_id}: {games_analyzed} games, {len(identified_weaknesses)} new weaknesses tracked")
        
    except Exception as e:
        logger.error(f"Failed to update profile for {user_id}: {e}")


def update_player_identity_sync(db, user_id: str, game_result: str, moves_analysis: list, rating_after: int = None):
    """
    Synchronous version of PlayerIdentity update for the analysis worker.
    Updates the player identity document which powers the Deep Memory / Coach Memory tab.
    
    NOTE: Uses 'player_identities' collection (plural) to match PlayerIdentityService.COLLECTION
    """
    try:
        from services.player_identity import BlunderType, GamePhase as IdentityGamePhase
        
        current_time = datetime.now(timezone.utc)
        
        # Use player_identities (plural) - this is what PlayerIdentityService uses
        COLLECTION = "player_identities"
        
        # Get or create identity document
        identity = db[COLLECTION].find_one({"user_id": user_id})
        
        if not identity:
            # Create new identity
            identity = {
                "user_id": user_id,
                "games_analyzed": 0,
                "total_wins": 0,
                "total_losses": 0,
                "total_draws": 0,
                "consecutive_wins": 0,
                "consecutive_losses": 0,
                "current_rating": rating_after or 1200,
                "peak_rating": rating_after or 1200,
                "style_profile": {
                    "primary_style": "developing",
                    "confidence": 0.0,
                    "tactical_tendency": 0.5,
                    "positional_tendency": 0.5,
                    "aggressive_tendency": 0.5,
                    "defensive_tendency": 0.5
                },
                "blunder_taxonomy": {
                    "by_type": {},
                    "by_phase": {},
                    "most_common_type": None,
                    "worst_phase": None,
                    "trend": "unknown"
                },
                "created_at": current_time.isoformat(),
                "updated_at": current_time.isoformat()
            }
            db[COLLECTION].insert_one(identity)
        
        # Update basic stats
        games_analyzed = identity.get("games_analyzed", 0) + 1
        
        # Update win/loss/draw counts
        total_wins = identity.get("total_wins", 0)
        total_losses = identity.get("total_losses", 0)
        total_draws = identity.get("total_draws", 0)
        consecutive_wins = identity.get("consecutive_wins", 0)
        consecutive_losses = identity.get("consecutive_losses", 0)
        
        if game_result == "win" or "1-0" in game_result:
            total_wins += 1
            consecutive_wins += 1
            consecutive_losses = 0
        elif game_result == "loss" or "0-1" in game_result:
            total_losses += 1
            consecutive_losses += 1
            consecutive_wins = 0
        else:
            total_draws += 1
            consecutive_wins = 0
            consecutive_losses = 0
        
        # Analyze blunders
        blunder_by_type = identity.get("blunder_taxonomy", {}).get("by_type", {})
        blunder_by_phase = identity.get("blunder_taxonomy", {}).get("by_phase", {})
        
        for move in moves_analysis:
            cp_loss = move.get("cp_loss", 0)
            if cp_loss >= 100:  # Mistake or blunder
                # Classify phase
                move_num = move.get("move_number", 1)
                if move_num <= 12:
                    phase = "opening"
                elif move_num <= 30:
                    phase = "middlegame"
                else:
                    phase = "endgame"
                
                blunder_by_phase[phase] = blunder_by_phase.get(phase, 0) + 1
                
                # Classify type based on cp_loss
                if cp_loss >= 300:
                    blunder_type = "tactical_oversight"
                elif cp_loss >= 200:
                    blunder_type = "calculation_error"
                else:
                    blunder_type = "positional_error"
                
                blunder_by_type[blunder_type] = blunder_by_type.get(blunder_type, 0) + 1
        
        # Find most common blunder type and worst phase
        most_common_type = max(blunder_by_type.keys(), key=lambda k: blunder_by_type[k]) if blunder_by_type else None
        worst_phase = max(blunder_by_phase.keys(), key=lambda k: blunder_by_phase[k]) if blunder_by_phase else None
        
        # Update rating
        current_rating = identity.get("current_rating", 1200)
        peak_rating = identity.get("peak_rating", 1200)
        if rating_after:
            current_rating = rating_after
            if rating_after > peak_rating:
                peak_rating = rating_after
        
        # Calculate style confidence based on games analyzed
        style_confidence = min(0.9, games_analyzed / 50)
        
        # Update the document
        db[COLLECTION].update_one(
            {"user_id": user_id},
            {"$set": {
                "games_analyzed": games_analyzed,
                "total_wins": total_wins,
                "total_losses": total_losses,
                "total_draws": total_draws,
                "consecutive_wins": consecutive_wins,
                "consecutive_losses": consecutive_losses,
                "current_rating": current_rating,
                "peak_rating": peak_rating,
                "style_profile.confidence": style_confidence,
                "blunder_taxonomy.by_type": blunder_by_type,
                "blunder_taxonomy.by_phase": blunder_by_phase,
                "blunder_taxonomy.most_common_type": most_common_type,
                "blunder_taxonomy.worst_phase": worst_phase,
                "updated_at": current_time.isoformat()
            }}
        )
        
        logger.info(f"[IDENTITY] Updated player identity for {user_id}: {games_analyzed} games, {consecutive_losses} consecutive losses")
        
    except Exception as e:
        logger.error(f"[IDENTITY] Failed to update identity for {user_id}: {e}")
        traceback.print_exc()


def user_move_count(pgn: str, user_color) -> int:
    """How many moves the user actually made in this game.

    The short-game check below compares the analysis against THIS, not against
    a fixed floor. A game can be short and complete: on 2026-11-04/05 all six
    "failed" jobs were real games of 0-7 plies (abandoned daily games, a
    resignation, a mate in four), and in every one the analysis had covered
    every move the user made. They were marked failed anyway, and the deploy
    gate read them as a spike.
    """
    import io
    import chess
    import chess.pgn

    game = chess.pgn.read_game(io.StringIO(pgn or ""))
    if game is None:
        return 0
    want = chess.WHITE if str(user_color or "white").lower() == "white" else chess.BLACK
    board = game.board()
    count = 0
    for move in game.mainline_moves():
        if board.turn == want:
            count += 1
        board.push(move)
    return count


def mark_job_skipped(db, game_id, reason):
    """A terminal state for a game with nothing to analyse. Not a failure."""
    logger.info(f"[SKIP] {game_id}: {reason}")
    now = datetime.now(timezone.utc)
    db.analysis_queue.update_one(
        {"game_id": game_id},
        {"$set": {
            "status": "skipped",
            "skipped_at": now,
            "skip_reason": reason,
            "retrying": False,
        }},
    )
    db.games.update_one(
        {"game_id": game_id},
        {"$set": {"analysis_status": "skipped", "analysis_error": None}},
    )


def process_job(db, job):
    """Process one job, keeping its queue row alive while it runs."""
    with job_heartbeat(db, job.get("game_id")):
        return _process_job(db, job)


def _process_job(db, job):
    """
    Process a single analysis job.
    
    Args:
        db: MongoDB database connection
        job: The job document from analysis_queue
    
    Returns:
        True if successful, False otherwise
    """
    game_id = job.get("game_id")
    user_id = job.get("user_id")
    retry_count = job.get("retry_count", 0)
    
    logger.info(f"[START] Processing game {game_id} for user {user_id} (attempt {retry_count + 1}/{MAX_RETRIES})")
    # A new student sits watching this. The clock from claiming the row to the
    # moment is_analyzed lets the page open IS their wait, so it is recorded.
    job_started = time.time()
    
    try:
        # Get the game data
        game = db.games.find_one({"game_id": game_id})
        
        if not game:
            logger.error(f"[ERROR] Game {game_id} not found in database")
            mark_job_failed(db, game_id, "Game not found")
            return False
        
        pgn = game.get("pgn")
        if not pgn:
            logger.error(f"[ERROR] Game {game_id} has no PGN data")
            mark_job_failed(db, game_id, "No PGN data")
            return False
        
        user_color = game.get("user_color", "white")

        # Every queued game passes here, so this is the one place a variant
        # stored before the import refused them can still be stopped.
        from services.standard_chess import variant_in_pgn
        if variant_in_pgn(pgn):
            mark_job_skipped(db, game_id, "variant")
            return True

        # Nothing the user played means nothing to coach and nothing broken.
        expected_user_moves = user_move_count(pgn, user_color)
        if expected_user_moves == 0:
            mark_job_skipped(db, game_id, "no_user_moves")
            return True

        # Preserve exact game-time provenance separately from the coaching
        # fallback. A missing rating remains unknown in storage/corpus queries.
        game_rating = resolve_game_user_rating(game)
        exact_user_rating = game_rating["rating"]
        user_rating = exact_user_rating or 1200
        if exact_user_rating is not None and (
            game.get("user_rating") != exact_user_rating
            or game.get("user_rating_source") != game_rating["source"]
        ):
            db.games.update_one(
                {"game_id": game_id},
                {"$set": {
                    "user_rating": exact_user_rating,
                    "user_rating_source": game_rating["source"],
                }},
            )
        
        # Update game status to show it's being processed
        db.games.update_one(
            {"game_id": game_id},
            {"$set": {"analysis_status": "processing", "analysis_error": None}}
        )
        
        # A new student is watching the waiting page, and the full read below
        # is the wait. Before it, a quick look finds their worst-looking moves
        # and a full-depth search proves them (services/first_moment.py); the
        # page shows that one moment while the rest is read, and the review
        # later opens on the same move. Scope FAST_FIRST_WORDS, change 2.
        from services.first_game import FIRST_GAME_PRIORITY
        early_moment = None
        moment_at = None
        if (job.get("priority") or 0) >= FIRST_GAME_PRIORITY:
            try:
                from services.first_moment import publish_quick
                early_moment = publish_quick(db, game)
                moment_at = time.time() - job_started
                logger.info("[first-moment] %s: %s at %.1fs",
                            game_id,
                            "shown" if early_moment else "nothing provable among the checked moves",
                            moment_at)
            except Exception as _fm_err:
                # The student waits for the finished page, as before.
                logger.warning(f"[first-moment] {game_id}: {_fm_err}")

        # Run Stockfish analysis (this is the slow part!)
        logger.info(f"[STOCKFISH] Starting analysis for {game_id} (depth={STOCKFISH_DEPTH})...")
        start_time = time.time()
        
        try:
            stockfish_result = analyze_game_with_stockfish(
                pgn,
                user_color=user_color,
                depth=STOCKFISH_DEPTH,
            )
        except Exception as sf_error:
            logger.error(f"[STOCKFISH ERROR] {game_id}: {sf_error}")
            logger.error(traceback.format_exc())
            mark_job_failed(db, game_id, f"Stockfish error: {str(sf_error)[:200]}")
            return False
        
        elapsed = time.time() - start_time
        logger.info(f"[STOCKFISH] Completed for {game_id} in {elapsed:.1f}s")
        
        # Update heartbeat after long operation
        update_job_heartbeat(db, game_id)
        
        if not stockfish_result or not stockfish_result.get("success"):
            error_msg = stockfish_result.get("error", "Unknown error") if stockfish_result else "Analysis returned None"
            logger.error(f"[VALIDATION] Stockfish analysis failed for {game_id}: {error_msg}")
            mark_job_failed(db, game_id, error_msg)
            return False
        
        # Extract stats
        sf_stats = stockfish_result.get("user_stats", {})
        move_evaluations = stockfish_result.get("moves", [])
        
        # VALIDATION: Ensure analysis is complete and valid
        accuracy = sf_stats.get("accuracy", 0)
        total_moves = len(move_evaluations)
        blunders = sf_stats.get("blunders", 0)
        mistakes = sf_stats.get("mistakes", 0)
        best_moves = sf_stats.get("best_moves", 0)
        
        # Check if analysis appears valid
        is_valid_analysis = True
        validation_error = None
        
        # Under five moves is only suspicious when the game had more: a short
        # game whose every user move was analysed is complete, not broken.
        if total_moves < 5 and total_moves < expected_user_moves:
            is_valid_analysis = False
            validation_error = f"Too few moves analyzed ({total_moves})"
        elif accuracy == 0 and blunders == 0 and mistakes == 0 and best_moves == 0:
            # All zeros is suspicious - likely failed analysis
            is_valid_analysis = False
            validation_error = "Analysis returned all zeros - likely incomplete"
        
        if not is_valid_analysis:
            logger.error(f"[VALIDATION] Failed for {game_id}: {validation_error}")
            mark_job_failed(db, game_id, validation_error)
            return False
        
        logger.info(f"[VALIDATION] Passed for {game_id}: {total_moves} moves, {accuracy}% accuracy, {blunders} blunders")

        
        # =========================================================================
        # PHASE 2: BEHAVIORAL INTERPRETATION (NEW)
        # Run AFTER Stockfish to identify coaching-relevant patterns
        # =========================================================================
        logger.info(f"[INTERPRET] Starting behavioral interpretation for {game_id}...")
        
        try:
            # Shared enrichment — merges cognitive_gap + criticality back onto
            # move_evaluations in place. Same helper the coach-session promotion
            # uses, so both paths produce identical gap tags (one source of
            # truth — see docs/pwc_live_analysis_reuse_scope.md).
            from analysis_interpreter import enrich_with_cognitive_gaps

            move_evaluations, interpretation_summary = enrich_with_cognitive_gaps(
                move_evaluations,
                user_color=user_color,
            )

            critical_count = interpretation_summary.get("critical_moves", 0)
            primary_issue = interpretation_summary.get("primary_issue", "none")

            logger.info(f"[INTERPRET] Completed: {critical_count} critical moves, primary issue: {primary_issue}")

        except Exception as interp_error:
            # Non-fatal - continue without interpretation
            logger.warning(f"[INTERPRET] Failed (non-fatal): {interp_error}")
            interpretation_summary = {}

        # ━━━━━━━━━━ PATTERN DETECTORS (NEW) ━━━━━━━━━━
        # Wire: coordination, prophylaxis, opening deviations
        # Non-fatal: detector errors don't block game analysis
        try:
            from services.coordination_detector import detect_coordination_gap
            from services.prophylaxis_detector import detect_prophylaxis_gap

            for i, move_eval in enumerate(move_evaluations):
                fen_before = move_eval.get("fen_before", "")
                fen_after = move_eval.get("fen_after", "")

                # Coordination gap detector
                coord_result = detect_coordination_gap(move_eval, fen_before, fen_after)
                if coord_result:
                    confidence, gap_type = coord_result
                    move_eval["coordination_gap"] = gap_type
                    move_eval["coordination_confidence"] = confidence

                # Prophylaxis gap detector
                proph_result = detect_prophylaxis_gap(move_eval, fen_before, fen_after)
                if proph_result:
                    confidence, gap_type = proph_result
                    move_eval["prophylaxis_gap"] = gap_type
                    move_eval["prophylaxis_confidence"] = confidence

            logger.info(f"[PATTERNS] Coordination/Prophylaxis detectors completed")

        except Exception as pattern_error:
            # Non-fatal - continue without pattern detection
            logger.warning(f"[PATTERNS] Detection failed (non-fatal): {pattern_error}")

        # Add 15-category move classification (engine-hard fundamentals)
        try:
            from services.move_classification_service import enrich_move_with_classification
            move_evaluations = [
                enrich_move_with_classification(m, user_color)
                for m in move_evaluations
            ]
            logger.info(f"[CLASSIFICATION] Added 15-category move types for {game_id}")
        except Exception as class_error:
            logger.warning(f"[CLASSIFICATION] Failed (non-fatal): {class_error}")

        # =========================================================================
        # LLM CAPTIONS — written once, here, from the engine's own facts.
        #
        # Mohit 2026-10-22: "the answer for caption is LLM based, now", and
        # earlier: "the LLM would be only responsible for text generation,
        # every detail would come from our engine... no new call per position
        # for a template".
        #
        # So the call happens ONCE per faulted move at analysis time and the
        # text is stored. Nothing calls a model when a page renders.
        #
        # Facts come from services.move_purposes, which is pure and takes the
        # stored position and lines. Every square, piece and move in the output
        # must appear in those facts or llm_caption.validate refuses it.
        #
        # A refusal is NOT silence: `llm_caption` stays None and the
        # deterministic caption the V5 layer already produces is untouched.
        # Coverage is first-class and a mediocre true sentence beats nothing.
        #
        # Arrows are not involved: they are drawn from pv_after_played by the
        # caption layer and nothing here writes to it.
        # =========================================================================
        #
        # Only while the page shows them. It has not since 2026-11-13, so by
        # default this step does not run.
        if captions_wanted():
            try:
                import asyncio as _aio
                from services.llm_caption import build_facts, write_caption
                from services.v5_llm_polish import (
                    llm_may_write as _polish_gate)
                from services.move_purposes import purposes_for, threat_check

                # 40, not 100. Mohit opened a card reading only "Opponent's
                # c3 is an inaccuracy. Play c6." and asked why the engine did
                # not say why. It had never been asked: that card is 42cp and
                # this filter was 100, so every small-loss card -- and the
                # review page shows plenty -- kept its bare deterministic
                # text. The renderer cards moves well below 100; the caption
                # writer has to reach the same ones.
                _LLM_MIN_CP = 40
                # Both sides. An opponent card is taught from the READER's
                # side -- what the weak move failed to do and what it means
                # for them -- which is a different prompt, so each move
                # carries whose it is. Mohit, on a card that advised him what
                # the OPPONENT should have played: "it should tell why c3 is
                # an inaccuracy from them... that is the real teaching".
                _opp_evals = ((stockfish_result.get("opponent_moves") or [])
                              if isinstance(stockfish_result, dict) else [])

                def _mover_is_user(_m, _default=True):
                    return mover_is_user(_m, user_color, _default)

                _flagged = [
                    (m, _mover_is_user(m, True)) for m in move_evaluations
                    if int(m.get("cp_loss") or 0) >= _LLM_MIN_CP
                    and m.get("fen_before") and m.get("best_move")
                ] + [
                    (m, _mover_is_user(m, False)) for m in _opp_evals
                    if int(m.get("cp_loss") or 0) >= _LLM_MIN_CP
                    and m.get("fen_before") and m.get("best_move")
                ]

                # PLAN moves: not faults, but they set something up. The
                # fact layer has only ever looked at mistakes, so a move
                # like a4 -- about 5cp, preparing b4 to hit a bishop on c5
                # -- got a generic "pushing a pawn to take more room".
                #
                # Mohit: "it's a simple pattern and a great teaching,
                # general rule for a4... i can't really author everywhere."
                # So the shapes live in a four-row table in move_purposes
                # and apply to every game without per-opening authoring.
                #
                # Narrow on purpose. `purposes_for` answers "why was this
                # worse than the engine's move" and most of its facts
                # describe what the BETTER move achieves, which is nonsense
                # on a move that IS best -- so these go through
                # `plan_purposes_for`, which carries the plan family only.
                #
                # Measured at 1.5% of games, so this adds well under one
                # caption call per game.
                # What the coach knows about the PLAYER, gathered ONCE for
                # the game. The arrow already shows what happened; this is
                # how long they took over it, whether the weakness is live
                # or fading, and whether they have trained the pattern.
                #
                # Mohit: "where is the teaching and the memory of player...
                # game review should also consider the time taken to make
                # that move, why he made that move?"
                #
                # Measured before building: time is on 69.4% of moves and
                # the MEDIAN blunder of 200cp+ took 7 seconds, so half are
                # played in under seven. 93% of user+gap pairs recur, which
                # is why the repeat signal is the decay state and never a
                # count -- this product shows no failure scoreboard.
                from services import reader_context as _rctx
                try:
                    # game_id is what lets the context say "we flagged this
                    # in an earlier game": the pattern history has to
                    # exclude the game being analysed, or every card would
                    # claim it had seen itself before.
                    _reader = _rctx.gather(db, user_id, move_evaluations,
                                           game_id=game_id)
                except Exception as _rc_err:
                    logger.warning("[LLM_CAPTION] reader context "
                                   "unavailable: %r", _rc_err)
                    _reader = {}

                # ONE face. The worker no longer chooses a detector set --
                # it hands the move over and takes what comes back.
                #
                # Non-faulted moves used to reach only the named-shape
                # table, so a good move got nothing. The same detectors
                # aimed at the PLAYED move find facts on 62.4% of 5,879
                # non-faulted moves, which is the difference between the
                # framework writing 22% of a page and about 68%.
                from services import framework as _fw
                _plans = []
                for _m, _is_user in (
                        [(m, _mover_is_user(m, True))
                         for m in move_evaluations]
                        + [(m, _mover_is_user(m, False))
                           for m in _opp_evals]):
                    if (int(_m.get("cp_loss") or 0) >= _LLM_MIN_CP
                            and _m.get("best_move")):
                        continue          # a fault already has its own card
                    # A fault with NO best_move has no card at all: the
                    # flagged list above requires one. Derived opponent
                    # records (scripts/derive_opponent_moves.py) are exactly
                    # that shape, and the framework still reads what their
                    # move DID off the board. Silence is the worse answer,
                    # so they come through here instead of nowhere.
                    if not _m.get("fen_before"):
                        continue
                    _f = _fw.facts_for_move(_m)
                    # NOTABLE, not merely non-empty. 63% of good moves have
                    # facts and only 23% are worth a sentence; the rest say
                    # "you developed a piece", which at 12.6 a game is the
                    # filler this path exists to remove. The face decides,
                    # not the worker.
                    if _f.notable:
                        _plans.append((_m, _is_user, _f.all))
                if _plans:
                    logger.info("[LLM_CAPTION] %s: %d good/plan move(s) "
                                "besides the faults", game_id,
                                len(_plans))

                # Grade each move the way the review card will, BEFORE
                # writing. Until 2026-11-11 every 40cp+ move got a fault
                # sentence while the card graded by the player's level
                # filter, so a card badged Good read "Bc5 misses that
                # chance" (574 of 10,557 user cards in 300 reviews). The
                # card re-checks at render (framework.decide), since the
                # rating can move between now and then; this keeps the
                # writer from spending a call on the wrong sentence.
                from services.severity import (
                    classify_severity, is_fault_grade, level_softened,
                    min_cp_explain_for_rating)
                try:
                    _prof = db.player_profiles.find_one(
                        {"user_id": user_id},
                        {"_id": 0, "estimated_elo": 1, "current_rating": 1}) or {}
                    _min_cp_explain = min_cp_explain_for_rating(
                        _prof.get("estimated_elo") or _prof.get("current_rating")
                        or 1200)
                except Exception:
                    _min_cp_explain = 100

                def _card_grade(mv, is_user):
                    cp = int(mv.get("cp_loss") or 0)
                    _sign = 1 if user_color == "white" else -1
                    _ea, _eb = mv.get("eval_after"), mv.get("eval_before")
                    tier = classify_severity(
                        cp, mover_is_user=bool(is_user),
                        user_post_eval_cp=(_ea * _sign if is_user and _ea is not None else None),
                        user_pre_eval_cp=(_eb * _sign if is_user and _eb is not None else None),
                    ).user_facing_tier
                    _best = str(mv.get("best_move") or "").strip().rstrip("!?+#")
                    _played = str(mv.get("move") or "").strip().rstrip("!?+#")
                    if _best and _best == _played:
                        return "good" if is_user else "context"
                    if is_user:
                        tier = level_softened(tier, cp, _min_cp_explain)
                    return tier

                async def _write_all():
                    # Bounded: a long game has ~20 faulted moves and an
                    # unbounded fan-out would open twenty sockets at once.
                    # Wider for a new student's first game: they are
                    # watching the screen, and it is one game.
                    from services.first_game import FIRST_GAME_PRIORITY
                    sem = _aio.Semaphore(
                        12 if (job.get("priority") or 0) >= FIRST_GAME_PRIORITY
                        else 4)

                    async def _one_plan(triple):
                        mv, is_user, pp = triple
                        async with sem:
                            facts = build_facts(
                                str(mv.get("move") or ""),
                                None, pp, mover_is_user=is_user,
                                punishment_line=list(
                                    mv.get("eval_line_played") or []),
                                reader=_rctx.for_move(_reader, mv))
                            res = await write_caption(
                                facts, rating=user_rating)
                            mv["llm_caption"] = res.get("caption")
                            mv["llm_caption_refused"] = res.get("refused")
                            mv["llm_caption_facts"] = pp
                            mv["llm_caption_kind"] = "plan"

                    async def _one(pair):
                        mv, is_user = pair
                        async with sem:
                            # The model is only let near the cards it is
                            # measurably good at. Verified on the 100
                            # llm_captions already stored in production --
                            # a path this gate was NOT fitted on, since it
                            # came off the render path's 316 cards:
                            #
                            #   gate would ADMIT   n=68   clean 96%
                            #   gate would REFUSE  n=32   clean 66%
                            #
                            # 10 of the 14 violations are
                            # `free_when_defended`: the model calling a
                            # defended piece undefended. Invented board
                            # fact is the one failure a better prompt
                            # cannot reach, so it is gated.
                            #
                            # Fault cards only. The plan/good-move path
                            # above has no better move, so "quiet" is
                            # undefined there and it stays unmeasured
                            # rather than being refused wholesale.
                            if not _polish_gate(
                                    best_move_san=str(mv.get("best_move") or ""),
                                    fen_before=mv.get("fen_before"),
                                    cp_loss=mv.get("cp_loss")):
                                return
                            # The same one face as the good moves above.
                            ps = _fw.facts_for_move(mv).all
                            grade = _card_grade(mv, is_user)
                            mv["llm_caption_grade"] = grade
                            if not is_fault_grade(grade):
                                if not is_user:
                                    # A fine opponent move: no "they
                                    # missed" sentence and no call.
                                    return
                                # A good move with a slightly better one:
                                # say it is fine, then what the better
                                # move does. Never a fault sentence.
                                facts = build_facts(
                                    str(mv.get("move") or ""),
                                    str(mv.get("best_move") or ""), ps,
                                    mover_is_user=True,
                                    move_was_good=True)
                                res = await write_caption(
                                    facts, rating=user_rating)
                                mv["llm_caption"] = res.get("caption")
                                mv["llm_caption_refused"] = res.get("refused")
                                mv["llm_caption_facts"] = ps
                                mv["llm_caption_kind"] = "good_alt"
                                return
                            mv["llm_caption_kind"] = "fault"
                            facts = build_facts(
                                str(mv.get("move") or ""),
                                str(mv.get("best_move") or ""), ps,
                                mover_is_user=is_user,
                                severity=mv.get("evaluation"),
                                threat=threat_check(
                                    mv["fen_before"],
                                    str(mv.get("move") or ""),
                                    mv.get("threat")),
                                punishment_line=list(
                                    mv.get("pv_after_played") or []),
                                opp_reply_is_clear=mv.get("opp_reply_is_clear"),
                                best_is_only_move=mv.get("best_is_only_move"),
                                reader=_rctx.for_move(_reader, mv))
                            res = await write_caption(facts, rating=user_rating)
                            mv["llm_caption"] = res.get("caption")
                            mv["llm_caption_refused"] = res.get("refused")
                            mv["llm_caption_facts"] = ps
                    await _aio.gather(
                        *[_one(m) for m in _flagged],
                        *[_one_plan(t) for t in _plans],
                        return_exceptions=True)

                # Label every caption call with whose game it is. This is
                # the product's biggest LLM spender -- one call per faulted
                # move -- and until now nothing recorded what any call cost,
                # so per-user spend had no answer. The context propagates
                # into the tasks _write_all fans out with gather.
                from llm_service import usage_context as _usage_ctx
                with _usage_ctx(surface="game_review_caption",
                                user_id=user_id, game_id=game_id):
                    _aio.run(_write_all())
                _ok = sum(1 for m, _ in _flagged if m.get("llm_caption"))
                _no = sum(1 for m, _ in _flagged
                          if m.get("llm_caption_refused"))
                _silent = len(_flagged) - _ok - _no
                logger.info(
                    "[LLM_CAPTION] %s: wrote %d of %d faulted moves "
                    "(%d refused, %d neither)",
                    game_id, _ok, len(_flagged), _no, _silent)
                # On the queue row, so a game that comes back without
                # captions says so without reading container logs. One of
                # five games on 2026-10-23 had 47 faulted moves and no
                # captions, and the row claimed plain success -- the counts
                # were only recoverable by re-deriving them from the
                # analysis document.
                #
                # `neither` is the number that matters: a move with no
                # caption AND no refusal means the task raised and
                # gather(return_exceptions=True) ate it.
                try:
                    db.analysis_queue.update_one(
                        {"game_id": game_id},
                        {"$set": {
                            "captions_written": _ok,
                            "captions_refused": _no,
                            "captions_neither": _silent,
                            "captions_faulted_moves": len(_flagged),
                            "captions_plan_moves": len(_plans),
                        }})
                except Exception:
                    pass
            except Exception as _llm_exc:
                logger.warning(
                    "[LLM_CAPTION] %s failed (non-fatal): %r",
                    game_id, _llm_exc)

        # Update heartbeat after interpretation
        update_job_heartbeat(db, game_id)
        
        # =========================================================================
        # PHASE 3: INTENT RECOGNITION (Step 6 - Runtime integration, no DB persist)
        # Detects player intent and calibrates quality with human coach judgment
        # =========================================================================
        logger.info(f"[INTENT] Starting intent recognition for {game_id}...")
        
        try:
            import chess
            import json
            
            intent_enriched_count = 0
            for i, move_eval in enumerate(move_evaluations):
                # Only process user moves with errors (learning moments)
                #
                # THIS PHASE IS DEAD, and deliberately left so. `is_user_move`
                # is not a field move_evaluations carry -- nothing in the
                # stockfish/analysis path emits it; the field is
                # `is_opponent_move`. Measured 2026-12-08: 33 of 33 games
                # processed that day logged "[INTENT] Completed: 0 moves
                # enriched" in both prod workers, and the intent_* fields
                # this loop writes are on 0 of 25,456 stored analyses.
                #
                # Not switched to `is_opponent_move` on purpose: nothing
                # outside backend/analysis/intent_*.py reads intent_type,
                # intent_sentence or intent_quality, so turning it on buys
                # per-move cost and no student-visible coaching. Name a
                # reader first, then flip the field.
                if not move_eval.get("is_user_move", False):
                    continue
                
                # Skip moves without meaningful cp_loss
                cp_loss = move_eval.get("cp_loss", 0)
                if cp_loss < 30:  # Only process moves with some loss
                    continue
                
                fen_before = move_eval.get("fen_before", "")
                move_uci = move_eval.get("move_uci", "")
                best_move_uci = move_eval.get("engine_best_move", "")
                eval_before = move_eval.get("score_before", 0)
                eval_after = move_eval.get("score_after", 0)
                
                # Detect game phase
                try:
                    board = chess.Board(fen_before)
                    phase = get_game_phase(board)
                    
                    # Get piece type for special rules (e.g., queen early)
                    move = chess.Move.from_uci(move_uci) if move_uci else None
                    piece = board.piece_at(move.from_square) if move else None
                    piece_type = None
                    if piece:
                        piece_type = {
                            chess.PAWN: "pawn",
                            chess.KNIGHT: "knight",
                            chess.BISHOP: "bishop",
                            chess.ROOK: "rook",
                            chess.QUEEN: "queen",
                            chess.KING: "king"
                        }.get(piece.piece_type)
                except (ValueError, AttributeError):
                    phase = "middlegame"
                    piece_type = None
                
                # Get opponent PV for threat detection
                opponent_pv = None
                if i > 0:
                    prev_eval = move_evaluations[i - 1]
                    opponent_pv = prev_eval.get("engine_pv", [])
                
                # Step 1: Recognize intent (deterministic)
                intent_result = recognize_intent(
                    fen_before=fen_before,
                    move_uci=move_uci,
                    best_move_uci=best_move_uci,
                    eval_before=eval_before,
                    eval_after=eval_after,
                    player_color_str=user_color,
                    pv_after_best=opponent_pv,
                    cognitive_gap=move_eval.get("cognitive_gap")
                )
                
                # Step 2: Calibrate quality with human coach judgment
                calibrated = calibrate_with_forcing_context(
                    intent_type=intent_result.intent_type,
                    cp_loss=cp_loss,
                    eval_before=eval_before,
                    user_color=user_color,
                    phase=phase,
                    move_uci=move_uci,
                    best_move_uci=best_move_uci,
                    board_fen=fen_before
                )
                
                # Step 3: Build full explanation sentence
                intent_sentence = build_full_intent_explanation(
                    intent_description=intent_result.intent_description,
                    calibrated_quality=calibrated.calibrated_quality,
                    intent_type=intent_result.intent_type,
                    pressure=calibrated.pressure,
                    phase=phase,
                    piece_type=piece_type
                )
                
                # Attach intent fields to move evaluation (will be persisted with analysis doc)
                move_eval["intent_type"] = intent_result.intent_type
                move_eval["intent_confidence"] = intent_result.intent_confidence
                move_eval["intent_quality"] = calibrated.calibrated_quality
                move_eval["intent_description"] = intent_result.intent_description
                move_eval["intent_sentence"] = intent_sentence
                move_eval["intent_pressure"] = calibrated.pressure
                move_eval["intent_timing_score"] = calibrated.timing_score
                
                intent_enriched_count += 1
                
                # Log structured JSON for debugging (user's archetype testing)
                logger.info(f"[INTENT] Move {move_eval.get('move_number', i)}: " + json.dumps({
                    "move_uci": move_uci,
                    "cp_loss": cp_loss,
                    "phase": phase,
                    "piece_type": piece_type,
                    "intent_type": intent_result.intent_type,
                    "calibrated_quality": calibrated.calibrated_quality,
                    "pressure": calibrated.pressure,
                    "timing_score": calibrated.timing_score,
                    "intent_sentence": intent_sentence
                }))
            
            logger.info(f"[INTENT] Completed: {intent_enriched_count} moves enriched with intent recognition")
            
        except Exception as intent_error:
            # Non-fatal - continue without intent recognition
            logger.warning(f"[INTENT] Failed (non-fatal): {intent_error}")
            logger.exception("Intent recognition error details:")
        
        # Update heartbeat after intent recognition
        update_job_heartbeat(db, game_id)

        # =========================================================================
        # PHASE 4: CCT DISCIPLINE (Checks, Captures, Threats)
        # Tags every USER move with whether it was a forcing move,
        # whether forcing options were available, and whether the
        # engine's best was forcing. Aggregate goes on the game record
        # so coaching surfaces can reward forcing-move discipline as a
        # strength, not just penalize the missed killer.
        # =========================================================================
        cct_aggregate = {}
        held_initiative_summary = {"count": 0, "best_segment": None}
        held_initiative_segments = []
        try:
            from services.cct_detector import (
                tag_moves_with_cct,
                compute_cct_aggregate,
                detect_held_initiative_segments,
                summarize_held_initiative,
            )

            # Build best-move-by-ply list from the Stockfish output
            # (move_evaluations covers both sides; we want each ply).
            best_san_by_ply = []
            for me in move_evaluations:
                # move_evaluations may use 'best_move_san' or 'best_move' depending on path
                best_san_by_ply.append(
                    me.get("best_move_san") or me.get("best_move") or None
                )

            tagged_user_moves = tag_moves_with_cct(
                pgn, user_color=user_color, best_moves_san=best_san_by_ply
            )

            # Merge CCT tags back into move_evaluations matched by ply.
            # Tagged moves are user-only — pull them onto the right
            # entries in move_evaluations.
            tagged_by_ply = {t["ply"]: t for t in tagged_user_moves}
            for i, me in enumerate(move_evaluations):
                t = tagged_by_ply.get(i)
                if not t:
                    continue
                me["cct_is_check"] = t.get("is_check", False)
                me["cct_is_capture"] = t.get("is_capture", False)
                me["cct_creates_threat"] = t.get("creates_threat", False)
                me["cct_forcing"] = t.get("forcing", False)
                me["cct_had_forcing_options"] = t.get("had_forcing_options", False)
                me["cct_best_was_forcing"] = t.get("best_was_forcing", False)
                me["cct_played_forcing_when_best_was_forcing"] = t.get(
                    "played_forcing_when_best_was_forcing", False
                )

            cct_aggregate = compute_cct_aggregate(tagged_user_moves)

            # Phase 3: held-initiative-after-miss detection.
            # Surfaces moments where the user missed THE best forcing
            # move but kept the discipline and didn't collapse — the
            # pattern that today's analyzer treats only as a blunder.
            held_initiative_segments = detect_held_initiative_segments(
                tagged_user_moves, move_evaluations
            )
            held_initiative_summary = summarize_held_initiative(
                held_initiative_segments
            )

            logger.info(
                f"[CCT] {game_id}: score={cct_aggregate.get('cct_score')} "
                f"correct={cct_aggregate.get('cct_correct')}/"
                f"{cct_aggregate.get('cct_decisions')}, "
                f"max_streak={cct_aggregate.get('cct_max_streak')}, "
                f"held_initiative_segments={held_initiative_summary['count']}"
            )

        except Exception as cct_error:
            # Non-fatal — CCT tags are additive, no fallback needed
            logger.warning(f"[CCT] Failed (non-fatal): {cct_error}")

        # Update heartbeat after CCT pass
        update_job_heartbeat(db, game_id)

        # Human Chess Runtime: enrich the already-produced analysis only.
        # No Stockfish rerun. Exact tablebase truth and human-policy priors are
        # optional, fail-closed fields consumed later by the canonical V5 path.
        try:
            from services.human_chess_analysis_enrichment import (
                enrich_move_evaluations_with_human_chess,
            )
            move_evaluations, _human_chess_summary = (
                enrich_move_evaluations_with_human_chess(
                    move_evaluations,
                    pgn=pgn,
                    user_color=user_color,
                    user_rating=exact_user_rating,
                    opponent_rating=_opp_rating_for(
                        game,
                        "black" if str(user_color).lower() == "white"
                        else "white"),
                )
            )
            # ...and the OPPONENT's moves, which is where this matters most.
            #
            # Mohit, when told they were excluded: "Opponent moves get no
            # Maia2, why???" There was no reason. The enrichment is already
            # colour-generic -- `_user_positions(game, user_color)` collects
            # whichever side is to move and the opponent's rating comes from
            # the matching PGN header -- so "user" really means "the side
            # these rows belong to". It only ever got called once.
            #
            # And it is the half that started this: the whole point is that
            # the engine answers Nxh3+ with Kh2 while 70% of 1200s take the
            # knight and lose it. That prediction is about THEIR reply.
            _opp_rows = (stockfish_result.get("opponent_moves") or []) \
                if isinstance(stockfish_result, dict) else []
            if _opp_rows:
                _opp_color = "black" if str(user_color).lower() == "white" \
                    else "white"
                _opp_rating = _opp_rating_for(game, _opp_color)
                _opp_rows, _opp_summary = (
                    enrich_move_evaluations_with_human_chess(
                        _opp_rows,
                        pgn=pgn,
                        user_color=_opp_color,
                        user_rating=_opp_rating,
                        opponent_rating=exact_user_rating,
                    )
                )
                if isinstance(stockfish_result, dict):
                    stockfish_result["opponent_moves"] = _opp_rows
                for _k in ("exact_evidence", "human_policy_evidence",
                           "position_mismatch"):
                    _human_chess_summary[_k] = (
                        _human_chess_summary.get(_k, 0)
                        + _opp_summary.get(_k, 0))
            logger.info(
                "[HUMAN_CHESS] %s exact=%s human=%s mismatches=%s disabled=%s",
                game_id,
                _human_chess_summary["exact_evidence"],
                _human_chess_summary["human_policy_evidence"],
                _human_chess_summary["position_mismatch"],
                _human_chess_summary.get("disabled", 0),
            )
        except Exception as _human_chess_error:
            logger.warning(
                "[HUMAN_CHESS] enrichment failed closed (non-fatal): %s",
                _human_chess_error,
            )

        # Threat calls (services/threat_check.py): the engine facts behind
        # responded_to_threat / ignored_opponent_threat, stored on each of the
        # student's move rows here, where the engine already is, so the deriver
        # and any later re-derive read them without one. Never fails the
        # analysis: a row without them is simply not judged.
        try:
            from config import ANALYSIS_STOCKFISH_PATH as _threat_sf_path
            from services.threat_check import annotate_game as _threat_annotate
            from stockfish_service import StockfishEngine as _ThreatEngine

            with _ThreatEngine(path=_threat_sf_path) as _threat_engine:
                _threat_rows = _threat_annotate(
                    move_evaluations,
                    (stockfish_result.get("opponent_moves") or [])
                    if isinstance(stockfish_result, dict) else [],
                    user_color,
                    _threat_engine.engine,
                )
            logger.info("[THREAT_CHECK] %s rows=%s", game_id, _threat_rows)
        except Exception as _threat_error:                       # noqa: BLE001
            logger.warning("[THREAT_CHECK] %s skipped (non-fatal): %s",
                           game_id, str(_threat_error)[:200])

        # Create/update analysis record
        analysis_doc = {
            "game_id": game_id,
            "user_id": user_id,
            "stockfish_analysis": {
                "accuracy": sf_stats.get("accuracy", 0),
                "blunders": sf_stats.get("blunders", 0),
                "mistakes": sf_stats.get("mistakes", 0),
                "inaccuracies": sf_stats.get("inaccuracies", 0),
                "best_moves": sf_stats.get("best_moves", 0),
                "excellent_moves": sf_stats.get("excellent_moves", 0),
                "brilliant_moves": sf_stats.get("brilliant_moves", 0),
                "sacrifices": sf_stats.get("sacrifices", 0),
                "avg_cp_loss": sf_stats.get("avg_cp_loss", 0),
                "move_evaluations": move_evaluations,
                # 2026-06-06: opponent mistake/blunder detail (best_move + PV).
                # Separate from move_evaluations (user-only) so downstream
                # user-move consumers are untouched. The V5 caption layer
                # merges this into its eval_lookup so opp captions can
                # explain WHY (missed capture / mate / bad trade).
                "opponent_move_evaluations": stockfish_result.get("opponent_moves", []),
            },
            # NEW: Behavioral interpretation summary
            "interpretation": interpretation_summary if interpretation_summary else {},
            # NEW: CCT discipline aggregate (Checks/Captures/Threats).
            # Empty dict when computation failed; coaching surfaces
            # treat that as "no signal" and stay silent.
            "cct": cct_aggregate,
            # NEW: Held-initiative-after-miss segments. Each entry
            # names the missed-best ply, the missed move, and the
            # forcing-move window that followed. Used by game review
            # narrative to say "you missed Qh7 mate but kept giving
            # checks until Rxe1 landed" instead of just penalizing
            # the missed mate.
            "cct_held_initiative": held_initiative_summary,
            "cct_held_initiative_segments": held_initiative_segments,
            "analysis_depth": STOCKFISH_DEPTH,
            # A review being built from the older analysis must not be saved
            # over this one, and an earlier failure says nothing about it
            # (services/review_build.py).
            "decryption_v5_build": None,
            "decryption_v5_failed": None,
            "decryption_v5_plan_tried": None,
            "analyzed_at": datetime.now(timezone.utc),
            "created_at": datetime.now(timezone.utc),
            "analysis_duration_seconds": elapsed,
            # Engines used for this game, and what the parallel pass cost.
            # services/first_game.py sends a first game to the express worker,
            # which is given more of them; this says what it really got.
            "engine_workers": stockfish_result.get("engine_workers"),
            "prefetch_seconds": stockfish_result.get("prefetch_seconds"),
            "worker_id": WORKER_ID,
            "engine_version": ANALYSIS_ENGINE_VERSION
        }

        # Opening deviation detection (Phase-3 Component 2). Walks the
        # game ply-by-ply to find the FIRST user move that left opening
        # theory. Surfaces in Lab game review as "you played the Italian
        # through move 6; at move 7 you played O-O (book was c3)."
        # Pure-python, fast (~10-50ms per game).
        try:
            analysis_doc["opening_deviation"] = detect_opening_deviation(pgn, user_color)
        except Exception as _od_err:
            logger.warning(f"[opening-deviation] failed (non-fatal): {_od_err}")
            analysis_doc["opening_deviation"] = {
                "user_color": user_color,
                "in_book_through_user_move": 0,
                "deviation": None,
                "version": OPENING_DEVIATION_VERSION,
            }

        # Trap-library scan (41 named traps from data/traps.json).
        # SAN-prefix match → fire list classified by gold/celebration/lucky/
        # warning per [[surface-teaching-gold-proactively]]. Persisted as
        # trap_fires + trap_fires_version so Lab page / Pattern Training /
        # clickable-rule pages can read pre-computed fires without
        # re-running the scanner on every page load.
        # Cheap (~5-30ms per PGN), no Stockfish needed.
        try:
            analysis_doc["trap_fires"] = scan_pgn_for_traps(pgn, user_color)
            analysis_doc["trap_fires_version"] = TRAP_SCANNER_VERSION
        except Exception as trap_err:
            logger.warning(f"[traps] scan failed (non-fatal): {trap_err}")
            analysis_doc["trap_fires"] = []
            analysis_doc["trap_fires_version"] = TRAP_SCANNER_VERSION

        # ── TRADE OFFERS (behavioural) ────────────────────────────────
        # The stored half of the trade_seeking trait. Counted here because
        # it needs every board replayed, and /progress/how-you-play answers
        # a live request off stored aggregates. A game that cannot be read
        # contributes nothing rather than a guess.
        # docs/behavioural_measurement_data_inventory.md section 8.
        try:
            from services.trade_offers import count_trade_offers
            analysis_doc["trade_offers"] = count_trade_offers(move_evaluations)
        except Exception as _trade_exc:
            logger.info(f"[trade_offers] skipped: {_trade_exc}")


        # V5 detector fires (Path A per worker-side-detector-migration —
        # only decryption_v5_data + version are written eagerly here;
        # the downstream pipeline cct/habits/truth_line continues to be
        # lazy-generated in routes/coach.py on first Lab/Reflect read).
        # Calls the existing async V5 service via a temporary motor
        # client so detector logic isn't duplicated. Slowest worker step
        # (~3-10s incl. LLM narrative) — runs after Stockfish + traps.
        try:
            import asyncio
            from motor.motor_asyncio import AsyncIOMotorClient
            from services.game_decryption_v5_service import (
                generate_game_decryption_v5, V5_COACHING_VERSION,
            )

            mongo_url = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
            db_name = os.environ.get("DB_NAME", "chess_coach")

            _game_teaching_plan = {}
            _candidate_engine = None
            _candidate_builder = None

            try:
                import chess.engine
                from services.candidate_caption_evidence import (
                    ENRICHMENT_FLAG,
                    collect_candidate_evidence,
                    candidate_experience_allowed_sync,
                )
                # The flag is a kill switch, not an audience. Background
                # enrichment must resolve the SAME per-account eligibility the
                # request-time routes use, or the worker would write candidate
                # evidence for accounts that can never be shown it.
                if candidate_experience_allowed_sync(db, user_id, ENRICHMENT_FLAG):
                    from stockfish_service import StockfishEngine

                    _candidate_limit = chess.engine.Limit(
                        depth=int(STOCKFISH_DEPTH)
                    )

                    def _candidate_builder(row):
                        nonlocal _candidate_engine
                        if _candidate_engine is None:
                            _candidate_engine = StockfishEngine()
                            _candidate_engine.start()
                        _engine_id = dict(_candidate_engine.engine.id or {})
                        _candidate_identity = {
                            "name": str(_engine_id.get("name") or "Stockfish"),
                            "author": str(_engine_id.get("author") or "unknown"),
                            "analysis_depth": int(STOCKFISH_DEPTH),
                        }
                        return collect_candidate_evidence(
                            row,
                            engine=_candidate_engine.engine,
                            limit=_candidate_limit,
                            engine_identity=_candidate_identity,
                        )
            except Exception as _candidate_engine_exc:
                logger.warning(
                    "[candidate-caption] writer unavailable; stored-only: %s",
                    _candidate_engine_exc,
                )
                if _candidate_engine is not None:
                    _candidate_engine.stop()
                _candidate_engine = None
                _candidate_builder = None

            async def _run_v5_for_new_game():
                async_client = AsyncIOMotorClient(mongo_url)
                async_db = async_client[db_name]
                try:
                    # 2026-06-06 fix: pass game_id so authored_caption_overrides
                    # lookup actually runs during initial-analysis caption render.
                    # Without this, new games never pick up Parth's authored
                    # overrides for their positions on first analysis.
                    return await generate_game_decryption_v5(
                        pgn, user_color, move_evaluations, user_id, async_db,
                        game_id=game_id,
                        # 2026-06-06: pass opp analysis so opp-mistake captions
                        # get best_move + PV on first analysis (the doc isn't
                        # in db yet here, so the fallback query would miss).
                        opponent_move_evaluations=stockfish_result.get("opponent_moves", []),
                        game_teaching_plan_output=_game_teaching_plan,
                        candidate_evidence_builder=_candidate_builder,
                        # No model writes a card here (R155). Its three model
                        # paths were each off only because compose does not
                        # pass their variable; one added line would have made
                        # the worker write chess with a model. The model-free
                        # narrative pass no longer depends on this flag.
                        allow_llm_polish=False,
                    )
                finally:
                    async_client.close()

            try:
                v5_data = asyncio.run(_run_v5_for_new_game())
            finally:
                if _candidate_engine is not None:
                    _candidate_engine.stop()
            if v5_data:
                analysis_doc["decryption_v5_data"] = v5_data
                analysis_doc["decryption_v5_version"] = V5_COACHING_VERSION
                analysis_doc["decryption_v5_generated_at"] = datetime.now(timezone.utc).isoformat()
                if _game_teaching_plan:
                    analysis_doc["game_teaching_plan"] = _game_teaching_plan
                logger.info(f"[V5] Generated {len(v5_data)} move records for {game_id}")
            else:
                logger.warning(f"[V5] Empty result for {game_id} (non-fatal)")
        except Exception as v5_err:
            logger.warning(f"[V5] Generation failed (non-fatal, falls back to lazy regen on read): {v5_err}")
            # Don't set fields — leaves them absent, lazy regen will fill on first read

        # Upsert analysis (update if exists, insert if not)
        # WITH RETRY: concurrent workers sometimes fail on sync writes
        from tenacity import retry, stop_after_attempt, wait_exponential

        @retry(
            stop=stop_after_attempt(3),
            wait=wait_exponential(multiplier=1, min=2, max=10)
        )
        def _write_analysis():
            db.game_analyses.update_one(
                {"game_id": game_id, "user_id": user_id},
                {"$set": analysis_doc},
                upsert=True
            )

        _write_analysis()

        # Make the completed game visible before any aggregate tracker reads
        # the analyzed-game corpus. Previously pattern decay ran first, so the
        # newest game was always missing until some later analysis refreshed it.
        db.games.update_one(
            {"game_id": game_id, "user_id": user_id},
            {"$set": {
                "is_analyzed": True,
                "analysis_status": "completed",
                "analyzed_at": datetime.now(timezone.utc),
            }},
        )

        # The student's wait, split. Written after is_analyzed; the end of the
        # wait is rows_seconds, below. Never fails the analysis.
        try:
            _to_ready = time.time() - job_started
            db.game_analyses.update_one(
                {"game_id": game_id, "user_id": user_id},
                {"$set": {"analysis_timings": {
                    # to_ready_seconds: the game is marked read. The page
                    # says "I've read your first game" only once the move
                    # rows exist too: rows_seconds, written after them.
                    # moment_seconds: when the waiting page could show the
                    # moment checked before the full read (None when there was
                    # no such step, or it found nothing provable).
                    "moment_seconds": round(moment_at, 2) if early_moment and moment_at is not None else None,
                    "moment_shown": bool(early_moment),
                    "engine_seconds": round(elapsed, 2),
                    "after_engine_seconds": round(_to_ready - elapsed, 2),
                    "to_ready_seconds": round(_to_ready, 2),
                    "priority": job.get("priority") or 0,
                }}},
            )
        except Exception as _t_err:
            logger.warning(f"[timings] {game_id}: {_t_err}")

        # Pattern decay + prescription auto-close (2026-07-14 rewire).
        # OLD behavior computed decay for the single new game with EMPTY puzzle
        # recoveries and threw the result away — training success never fed back.
        # NOW: recompute the user's full decay state WITH puzzle recoveries and
        # PERSIST it (db.user_pattern_decay), then check whether any active
        # training prescription has earned its auto-close (>=50% lower per-game
        # gap rate over >=3 analyzed games) — the trigger the coaching loop was
        # missing. Both fail-open: analysis success never depends on them.
        try:
            import asyncio as _asyncio_decay
            from motor.motor_asyncio import AsyncIOMotorClient as _AsyncMotor_decay

            async def _decay_and_autoclose():
                _client = _AsyncMotor_decay(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))
                _adb = _client[os.environ.get("DB_NAME", "chess_coach")]
                try:
                    from services.pattern_decay_service import refresh_user_pattern_decay
                    scores = await refresh_user_pattern_decay(_adb, user_id)
                    logger.info(f"[pattern-decay] persisted {len(scores)} pattern scores for {user_id}")

                    from services.prescription_tracking_service import run_auto_close_for_user
                    results = await run_auto_close_for_user(_adb, user_id)
                    closed = [r for r in results if r.get("action_taken") == "auto_closed"]
                    if closed:
                        logger.info(f"[auto-close] closed {len(closed)} prescription(s) for {user_id}: "
                                    f"{[c.get('cognitive_gap') for c in closed]}")
                finally:
                    _client.close()

            _asyncio_decay.run(_decay_and_autoclose())
        except Exception as decay_err:
            logger.warning(f"[pattern-decay/auto-close] failed (non-fatal): {decay_err}")

        # Extract puzzles from analyzed game (Phase 1, 2026-07-09)
        # Now that analysis is complete, auto-extract blunders as training puzzles.
        # These land in community_puzzles tagged with cognitive_gap for the Training page.
        try:
            import asyncio as _asyncio_puzzle
            from motor.motor_asyncio import AsyncIOMotorClient as _AsyncMotor_puzzle

            async def _extract_puzzles():
                _client = _AsyncMotor_puzzle(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))
                _db = _client[os.environ.get("DB_NAME", "chess_coach")]
                try:
                    from services.puzzle_extraction_service import extract_puzzles_from_game
                    puzzles = await extract_puzzles_from_game(_db, game_id, user_id)
                    if puzzles:
                        logger.info(f"[puzzle-extraction] {game_id}: extracted {len(puzzles)} puzzles for {user_id}")
                    return len(puzzles) if puzzles else 0
                finally:
                    _client.close()

            puzzle_count = _asyncio_puzzle.run(_extract_puzzles())
        except Exception as puzzle_err:
            logger.warning(f"[puzzle-extraction] failed for {game_id} (non-fatal): {puzzle_err}")

        # Per-user opening profile refresh (Phase-3 Component 1).
        # The newly-analyzed game is now in the corpus; recompute the
        # user's opening identity so Lab / Play-with-Coach / /openings
        # see the latest. Async + isolated client per the existing
        # worker pattern; cheap (~50-200ms total for typical users).
        try:
            import asyncio as _asyncio
            from motor.motor_asyncio import AsyncIOMotorClient as _AsyncMotor
            _mongo_url = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
            _db_name = os.environ.get("DB_NAME", "chess_coach")

            async def _refresh_opening_profile():
                _client = _AsyncMotor(_mongo_url)
                _db = _client[_db_name]
                try:
                    _profile = await compute_opening_profile(_db, user_id)
                    await persist_opening_profile(_db, _profile)
                finally:
                    _client.close()

            _asyncio.run(_refresh_opening_profile())
            logger.info(f"[opening-profile] refreshed for {user_id}")
        except Exception as _op_err:
            logger.warning(f"[opening-profile] refresh failed (non-fatal): {_op_err}")

        # Universal Habit Coach — MEASUREMENT live hook (decoupled from detection).
        # The game now carries cognitive_gap tags, so the focus measurement can record whether
        # this game was clean of the targeted mistake. Only acts if the user has a focus; the
        # recompute is idempotent. Same isolated-client pattern as above; non-fatal.
        try:
            import asyncio as _asyncio2
            from motor.motor_asyncio import AsyncIOMotorClient as _AsyncMotor2

            async def _record_focus_measurement():
                _client = _AsyncMotor2(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))
                _db = _client[os.environ.get("DB_NAME", "chess_coach")]
                try:
                    from services.focus_measurement import record_game
                    return await record_game(_db, user_id, analysis_doc)
                finally:
                    _client.close()

            _m = _asyncio2.run(_record_focus_measurement())
            if _m:
                logger.info(f"[focus-measurement] {user_id}: games_with_focus={_m.get('games_with_focus')} "
                            f"clean={_m.get('clean_games')} targeted={_m.get('targeted_mistakes')}")
        except Exception as _fm_err:
            logger.warning(f"[focus-measurement] hook failed (non-fatal): {_fm_err}")

        # Engine 2 Phase 1 (Mohit 2026-06-04) — concept mastery tracker.
        # After v5 data is written and the opening profile is refreshed,
        # compute mastery streaks for this user × game and update
        # user_concept_understanding (streak_clean / acknowledged /
        # mastered_at). Idempotent via last_evaluated_game_id. See
        # services/concept_mastery_tracker.py.
        try:
            import asyncio as _asyncio
            from motor.motor_asyncio import AsyncIOMotorClient as _AsyncMotor
            from services.concept_mastery_tracker import update_user_mastery_for_game
            _mongo_url = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
            _db_name = os.environ.get("DB_NAME", "chess_coach")

            async def _update_mastery():
                _client = _AsyncMotor(_mongo_url)
                _db = _client[_db_name]
                try:
                    return await update_user_mastery_for_game(_db, user_id, game_id)
                finally:
                    _client.close()

            _mastery_summary = _asyncio.run(_update_mastery())
            logger.info(
                f"[mastery-tracker] user {user_id[-12:]} game {game_id[-8:]}: "
                f"clean={_mastery_summary['clean_count']} "
                f"violated={_mastery_summary['violated_count']} "
                f"mastered={_mastery_summary['mastered_count']}"
            )
        except Exception as _mast_err:
            logger.warning(f"[mastery-tracker] update failed (non-fatal): {_mast_err}")

        # Engine 2 — trap mastery tracker. Mirrors concept_mastery_tracker
        # but for traps: walks game.trap_fires and updates
        # user_opening_mastery.traps_encountered / traps_handled /
        # traps_fallen_for. Idempotent. Non-fatal on failure.
        try:
            import asyncio as _asyncio
            from motor.motor_asyncio import AsyncIOMotorClient as _AsyncMotor
            from services.trap_mastery_tracker import update_trap_mastery_for_game
            _mongo_url = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
            _db_name = os.environ.get("DB_NAME", "chess_coach")

            async def _update_trap_mastery():
                _client = _AsyncMotor(_mongo_url)
                _db = _client[_db_name]
                try:
                    return await update_trap_mastery_for_game(_db, user_id, game_id)
                finally:
                    _client.close()

            _trap_summary = _asyncio.run(_update_trap_mastery())
            if _trap_summary.get("fires_seen"):
                logger.info(
                    f"[trap-mastery] user {user_id[-12:]} game {game_id[-8:]}: "
                    f"fires={_trap_summary['fires_seen']} "
                    f"newly_handled={_trap_summary['newly_handled']} "
                    f"newly_fallen={_trap_summary['newly_fallen_for']}"
                )
        except Exception as _trap_mast_err:
            logger.warning(f"[trap-mastery] update failed (non-fatal): {_trap_mast_err}")

        # Engine-aware opening accuracy (Mohit 2026-06-04). Computes
        # accuracy from cp_loss-graded user opening moves rather than
        # the prior curriculum-exact-match measure (which punished
        # any reasonable book alternative). Writes one new
        # accuracy_history entry per game. Idempotent. Non-fatal.
        try:
            import asyncio as _asyncio
            from motor.motor_asyncio import AsyncIOMotorClient as _AsyncMotor
            from services.opening_mastery_tracker import update_mastery_from_analyzed_game
            _mongo_url = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
            _db_name = os.environ.get("DB_NAME", "chess_coach")

            async def _update_opening_acc():
                _client = _AsyncMotor(_mongo_url)
                _db = _client[_db_name]
                try:
                    return await update_mastery_from_analyzed_game(_db, user_id, game_id)
                finally:
                    _client.close()

            _acc_result = _asyncio.run(_update_opening_acc())
            if _acc_result:
                logger.info(
                    f"[opening-accuracy] user {user_id[-12:]} game {game_id[-8:]} "
                    f"opening={_acc_result.get('opening_key')} "
                    f"acc={_acc_result.get('accuracy', 0):.2f} "
                    f"moves={_acc_result.get('n_moves_evaluated', 0)}"
                )
        except Exception as _acc_err:
            logger.warning(f"[opening-accuracy] update failed (non-fatal): {_acc_err}")

        # Update game status
        db.games.update_one(
            {"game_id": game_id},
            {"$set": {
                "is_analyzed": True,
                "analysis_status": "completed",
                "analyzed_at": datetime.now(timezone.utc)
            }}
        )
        
        # Mark job as completed. Same scoping as the heartbeat, and this one
        # is how orphans were MADE: with two rows processing for one game, a
        # game_id-only selector marks one completed and leaves the sibling in
        # "processing" forever. That is the shape of the row stuck since
        # 02:45 that no restart could clear.
        _completed = db.analysis_queue.update_one(
            {"game_id": game_id, "status": "processing",
             "worker_id": WORKER_ID},
            {"$set": {
                "status": "completed",
                "completed_at": datetime.now(timezone.utc),
                "duration_seconds": elapsed,
                "updated_at": datetime.now(timezone.utc),
                "retrying": False,
                "last_error": None,
                "last_error_at": None
            }}
        )
        if not _completed.matched_count:
            # Belt and braces: the scoped selector is the correct one, but a
            # row claimed before this change, or by a differently-named
            # worker, would not match it -- and a completed analysis left in
            # "processing" is worse than an imprecise write. Fall back to the
            # old selector and say so, because a silent fallback would hide
            # whether the scoping ever misses.
            logger.warning(
                "[QUEUE] completion did not match worker-scoped row for %s; "
                "falling back to game_id selector", game_id,
            )
            db.analysis_queue.update_one(
                {"game_id": game_id, "status": "processing"},
                {"$set": {"status": "completed",
                          "completed_at": datetime.now(timezone.utc),
                          "duration_seconds": elapsed,
                          "updated_at": datetime.now(timezone.utc),
                          "retrying": False}},
            )
        
        # =========================================================================
        # TERMINATION-BASED WEAKNESS DETECTION
        # Timeout / abandonment losses are behavioral weaknesses, not chess ones
        # =========================================================================
        try:
            termination = game.get("termination", "unknown")
            game_result = game.get("result", "")
            user_lost = (game_result == "0-1" and user_color == "white") or (game_result == "1-0" and user_color == "black")

            if user_lost and termination in ("timeout", "abandonment"):
                termination_gap = "time_management" if termination == "timeout" else "game_abandonment"
                # Add as a game-level cognitive gap so the pattern tracking picks it up
                db.game_analyses.update_one(
                    {"game_id": game_id, "user_id": user_id},
                    {"$set": {
                        "termination_weakness": termination_gap,
                        "termination": termination,
                    }}
                )
                logger.info(f"[TERMINATION] {game_id}: {termination} loss → {termination_gap} weakness tagged")

                # Also inject into community_puzzles pattern tracking
                try:
                    from services.pattern_memory_service import record_pattern_occurrence
                    record_pattern_occurrence(db, user_id, termination_gap, game_id)
                except Exception:
                    pass
            else:
                # Store termination even for non-weakness cases (for display)
                db.game_analyses.update_one(
                    {"game_id": game_id, "user_id": user_id},
                    {"$set": {"termination": termination}}
                )
        except Exception as term_err:
            logger.warning(f"[TERMINATION] Failed: {term_err}")

        # Update player profile with new stats
        update_player_profile_sync(
            db,
            user_id,
            game_id,
            blunders,
            mistakes,
            best_moves,
            move_evaluations
        )

        # =========================================================================
        # PHASE 3.3a: DERIVE MOVE OBSERVATIONS (parallel-write to top_weaknesses)
        # Per docs/move_observations_scope.md — every user move gets a structured
        # behavioral record. Worker writes BOTH top_weaknesses (legacy) AND
        # move_observations (new layer) until all consumers migrate. Failure
        # here is non-fatal: log + continue. We never want a deriver bug to
        # break game analysis.
        # =========================================================================
        obs_list = []
        try:
            from services.analysis_completion_evidence import (
                complete_analyzed_game_evidence_sync,
                external_game_context,
            )

            completion = complete_analyzed_game_evidence_sync(
                db,
                user_id=user_id,
                game=game,
                analysis=analysis_doc,
                context=external_game_context(),
            )
            obs_list = completion["observations_data"]
            logger.info(
                "[ANALYSIS-EVIDENCE] completed %s observations and %s "
                "application events for %s",
                completion["observations"],
                completion["application_events"],
                game_id,
            )
            if completion.get("focus_envelope"):
                logger.info(
                    "[PIC] Recorded %s evidence for %s",
                    completion["focus_envelope"]["evidence_mode"],
                    game_id,
                )
        except Exception as evidence_err:
            logger.warning(
                "[ANALYSIS-EVIDENCE] completion failed (non-fatal, retryable): %s",
                evidence_err,
            )

        # The moment the page may say "I've read your first game": the status
        # it polls waits for these move rows (routes/games.py). Never fails it.
        try:
            db.game_analyses.update_one(
                {"game_id": game_id, "user_id": user_id},
                {"$set": {"analysis_timings.rows_seconds": round(time.time() - job_started, 2)}},
            )
        except Exception as _r_err:
            logger.warning(f"[timings] {game_id}: {_r_err}")

        # Similar moments (docs/similar_moments_scope.md): tag the tempting
        # dangerous moments this player handled soundly, so a weaker player's
        # mistake can be shown next to a stronger player's same kind of moment.
        # Worker only (Maia runs here, never in the backend); non-fatal.
        if obs_list:
            try:
                from services.similar_moments import tag_game_moments_sync

                tagged = tag_game_moments_sync(db, game, obs_list)
                if tagged:
                    logger.info("[SIMILAR-MOMENTS] stored %s moments for %s", tagged, game_id)
            except Exception as similar_err:
                logger.warning("[SIMILAR-MOMENTS] tagging failed (non-fatal): %s", similar_err)

        # =========================================================================
        # GAME STORY (2026-10-21) — what this game left the player
        #
        # Mohit: "each game leaves something ... trapped your queen, or miss
        # mate in 1 ... but also inactive pieces for long time ... good and bad
        # parts of a game, can we build it while the game gets analysed?"
        #
        # Built HERE because this is the one place that holds both halves at
        # once: obs_list above is the sharp moments, and analysis_doc carries
        # the move_evaluations the span trends are computed from. Deriving it
        # at read time instead would depend on decryption_v5_data, which is
        # generated lazily on first review -- so a game nobody opened would
        # have no story.
        #
        # Non-fatal like its neighbours. A story is a nice-to-have on top of
        # an analysis; it must never be the reason a game fails to analyse.
        # =========================================================================
        try:
            from services.detector_quality import (
                QualitySurface,
                is_authorized,
            )
            from services.game_story import build_game_story
            from services.game_outcome import user_outcome as _story_outcome

            def _story_showable(quality_id):
                # One authority decides what may be named to a player, and it
                # is not this module. A Shadow moment is still STORED, so the
                # story stays auditable before anything is published.
                if not quality_id:
                    return True
                try:
                    return is_authorized(quality_id, QualitySurface.CAPTION)
                except Exception:
                    return False

            _recurring = [
                str(row.get("topic_key"))
                for row in db.user_active_focus.find(
                    {"user_id": user_id, "status": "active"},
                    {"_id": 0, "topic_key": 1},
                )
                if row.get("topic_key")
            ]
            _story = build_game_story(
                observations=obs_list or [],
                move_evaluations=(
                    (analysis_doc.get("stockfish_analysis") or {})
                    .get("move_evaluations") or []
                ),
                user_color=game.get("user_color") or "white",
                recurring_ids=_recurring,
                is_showable=_story_showable,
                # Who won decides what may lead: a lost game never leads
                # with a compliment. Same helper the read path uses.
                outcome=_story_outcome(game),
            )
            # The timeline, ledger and plan: the same helper the read path
            # uses, so a stored story and a rebuilt one cannot differ.
            from services.game_story import attach_plan
            attach_plan(
                _story,
                move_evaluations=(
                    (analysis_doc.get("stockfish_analysis") or {})
                    .get("move_evaluations") or []
                ),
                observations=obs_list or [],
                game=game,
                opening_deviation=analysis_doc.get("opening_deviation"),
            )
            from services.game_story import story_storage_fields
            # The story and its tag ids, the latter top-level so games can be
            # searched by tag (services.game_tags).
            db.game_analyses.update_one(
                {"game_id": game_id},
                {"$set": story_storage_fields(_story)},
            )
            # The slim tag record searches and counts read (game_tags.py).
            from services.game_tags import TAG_INDEX_COLLECTION, tag_index_doc
            db[TAG_INDEX_COLLECTION].update_one(
                {"game_id": game_id},
                {"$set": tag_index_doc(game_id, user_id, _story.get("tags"))},
                upsert=True,
            )
            logger.info(
                "[GAME-STORY] %s: headline=%s moments=%d spans=%d empty=%s",
                game_id,
                (_story.get("headline") or {}).get("id"),
                len(_story.get("moments") or []),
                len(_story.get("spans") or []),
                _story.get("is_empty"),
            )
        except Exception as story_err:
            logger.warning(
                "[GAME-STORY] build failed (non-fatal): %s", story_err,
            )

        # The home card's both-sides review, for the player's newest game only.
        # Built here so the first home load after a game reads a cached row
        # instead of running 6-30 s of Stockfish on the web box (2026-11-11).
        try:
            from services.both_sides_review import warm_latest_game_sync
            if warm_latest_game_sync(db, user_id, game_id):
                logger.info("[HOME-CARD] cached both-sides review for %s", game_id)
        except Exception as card_err:
            logger.warning("[HOME-CARD] warm failed (non-fatal): %s", card_err)

        # The player file the coach pages read (docs/coach_pages_scope.md).
        # Rebuilt only for players who already have one, so the cost lands
        # where the page is used.
        try:
            from services.player_coach_file import refresh_if_present_sync
            if refresh_if_present_sync(db, user_id):
                logger.info("[COACH-FILE] refreshed player file for %s", user_id)
        except Exception as file_err:
            logger.warning("[COACH-FILE] refresh failed (non-fatal): %s", file_err)

        # =========================================================================
        # PHASE 3.3b: UPDATE STRENGTH PROFILE
        # Tracks what user is GOOD at (tactics, calculation, positional, etc.)
        # =========================================================================
        try:
            from services.strength_profile_service import build_strength_profile_sync
            build_strength_profile_sync(db, user_id, max_games=30)
            logger.info(f"[STRENGTH] Updated strength profile for {user_id}")
        except Exception as strength_err:
            logger.warning(f"[STRENGTH] Failed to update (non-fatal): {strength_err}")

        # =========================================================================
        # PHASE 3.3c: IDENTITY SNAPSHOT (2026-07-25)
        # services/identity_formation_service.py was fully built — periodic
        # snapshots, trajectory comparison, "you used to be X, now Y" insight,
        # milestone tracking, a live /identity/summary route — but nothing
        # ever called create_identity_snapshot, so identity_snapshots has
        # been empty for every user since the feature shipped. Wires the
        # trigger using player_identity_engine.compute_player_identity,
        # which is already live elsewhere (session_goal_service,
        # coach_conductor) — no new computation, just the missing call.
        # should_create_snapshot() already gates on time/game thresholds,
        # so this is cheap on the common (no-op) path.
        # =========================================================================
        try:
            import asyncio as _asyncio3
            from motor.motor_asyncio import AsyncIOMotorClient as _AsyncMotor3
            _mongo_url3 = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
            _db_name3 = os.environ.get("DB_NAME", "chess_coach")

            async def _maybe_snapshot_identity():
                _client = _AsyncMotor3(_mongo_url3)
                _db = _client[_db_name3]
                try:
                    from services.identity_formation_service import (
                        should_create_snapshot, create_identity_snapshot,
                    )
                    from player_identity_engine import compute_player_identity
                    current_games = await _db.games.count_documents(
                        {"user_id": user_id, "is_analyzed": True}
                    )
                    if await should_create_snapshot(_db, user_id, current_games):
                        identity = await compute_player_identity(_db, user_id)
                        if identity and identity.get("has_identity"):
                            snap = await create_identity_snapshot(_db, user_id, identity)
                            return snap.get("snapshot_id")
                    return None
                finally:
                    _client.close()

            _snap_id = _asyncio3.run(_maybe_snapshot_identity())
            if _snap_id:
                logger.info(f"[IDENTITY] Created snapshot {_snap_id} for {user_id}")
        except Exception as identity_err:
            logger.warning(f"[IDENTITY] Snapshot check failed (non-fatal): {identity_err}")

        # =========================================================================
        # PHASE 3.4: CALCULATE AND STORE TURNING POINT
        # For blind spots tracking on home page
        # =========================================================================
        try:
            turning_point = calculate_turning_point_sync(
                move_evaluations,
                user_color,
                game.get("white_rating") or game.get("black_rating") or 1200
            )
            if turning_point:
                db.game_analyses.update_one(
                    {"game_id": game_id, "user_id": user_id},
                    {"$set": {"turning_point": turning_point}}
                )
                logger.info(f"[TURNING_POINT] Stored turning point at move {turning_point.get('move_number')}")
        except Exception as tp_err:
            logger.warning(f"[TURNING_POINT] Failed to calculate: {tp_err}")
        
        # =========================================================================
        # PHASE 3.5: UPDATE PLAYER IDENTITY (DeepMemory)
        # This updates the PlayerIdentity document which powers the Memory tab
        # =========================================================================
        try:
            update_player_identity_sync(
                db,
                user_id,
                game_result=game.get("result", "unknown"),
                moves_analysis=move_evaluations,
                rating_after=user_rating
            )
        except Exception as identity_err:
            # Non-fatal - log but don't fail the analysis
            logger.warning(f"[IDENTITY] Failed to update player identity: {identity_err}")
        
        # =========================================================================
        # PHASE 4: FOCUS LOCK COMPLIANCE UPDATE (Step 9)
        # After game analysis + profile update, check for active focus lock
        # and update compliance state immediately (no async delay)
        # =========================================================================
        try:
            update_focus_lock_compliance(db, user_id, move_evaluations)
        except Exception as lock_err:
            # Non-fatal - log but don't fail the analysis
            logger.warning(f"[FOCUS LOCK] Failed to update compliance: {lock_err}")
        
        # =========================================================================
        # PHASE 5: MODULE TRIGGER DETECTION (Step 10)
        # Detect which theory module applies to this game
        # Auto-lock if 3+ triggers with high confidence
        # =========================================================================
        try:
            detect_and_inject_module(db, user_id, game_id, user_rating)
        except Exception as module_err:
            # Non-fatal - log but don't fail the analysis
            logger.warning(f"[MODULE TRIGGER] Failed to detect module: {module_err}")
        
        # =========================================================================
        # PHASE 5.5: CURRICULUM BRAIN — pick prescription from this game
        # This runs Engine 1 (fix your mess) on imported games too, not just
        # Play-with-Coach games. The prescription gets stored in coach_memory
        # so the home page and next session know what to focus on.
        # =========================================================================
        try:
            import asyncio
            from motor.motor_asyncio import AsyncIOMotorClient

            mongo_url = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
            db_name = os.environ.get("DB_NAME", "chess_coach")

            async def _run_curriculum_for_imported_game():
                from services.coach_memory import (
                    get_or_create_memory, update_memory_after_game
                )
                from services.postgame_analysis import _pick_prescription

                async_client = AsyncIOMotorClient(mongo_url)
                async_db = async_client[db_name]
                try:
                    # Get coach memory + persistent weaknesses
                    memory = await get_or_create_memory(async_db, user_id)
                    current_focus = memory.learning.current_focus
                    persistent = []
                    for habit in memory.weaknesses:
                        if not habit.is_good and habit.detection_count >= 3:
                            persistent.append({
                                "habit_id": habit.habit_id,
                                "name": habit.name,
                                "detection_count": habit.detection_count,
                                "improving": habit.improving,
                            })
                    persistent.sort(key=lambda h: h["detection_count"], reverse=True)

                    # Build lightweight mistake objects from move_evaluations
                    # (enough for _pick_prescription keyword matching)
                    class _M:
                        def __init__(self, sev, cp, expl):
                            self.severity = sev
                            self.evaluation_change = -cp / 100.0 if cp else 0
                            self.explanation = expl or ""
                            self.mistake_type = None
                            self.tactical_pattern = None

                    mistakes_for_prescription = []
                    for mv in move_evaluations:
                        evaluation = (mv.get("evaluation") or "").lower()
                        if evaluation in ("blunder", "mistake", "inaccuracy"):
                            mistakes_for_prescription.append(_M(
                                evaluation,
                                mv.get("cp_loss", 0),
                                mv.get("explanation", "") or mv.get("reason", "")
                            ))

                    game_result_str = (game.get("result") or "").lower()
                    if game_result_str in ("1-0",):
                        result_for_brain = "win" if user_color == "white" else "loss"
                    elif game_result_str in ("0-1",):
                        result_for_brain = "win" if user_color == "black" else "loss"
                    else:
                        result_for_brain = "draw"

                    # Run the curriculum brain
                    prescription, ptype, preason = _pick_prescription(
                        mistakes=mistakes_for_prescription,
                        habit_violations=[],  # Imported games don't have HabitViolation objects
                        game_result=result_for_brain,
                        endgame_type=None,
                        endgame_lesson_needed=None,
                        user_rating=user_rating,
                        current_focus=current_focus,
                        phase_analysis=None,
                        opening_to_learn=None,
                        opening_played=None,
                        persistent_weaknesses=persistent,
                    )

                    if prescription:
                        logger.info(
                            f"[CURRICULUM] Imported game prescription: {prescription} "
                            f"({ptype}) — {preason}"
                        )

                    # Mohit 2026-07-21: this used to live inside `if prescription:`,
                    # which meant weaknesses/performance/opening-skill tracking in
                    # coach_memory only updated on games where _pick_prescription
                    # happened to return a value — silently skipping the rest.
                    # Memory should update on every analyzed game; the prescription
                    # fields are just optional extras on that same call.
                    from services.coach_memory import compute_habit_violations_from_moves
                    habits_violated = compute_habit_violations_from_moves(move_evaluations)

                    # Engine 2: distill mistake_types + was_winning from the evals
                    mt_list = [m.tactical_pattern for m in mistakes_for_prescription
                               if getattr(m, "tactical_pattern", None)]
                    was_winning_flag = any(
                        (mv.get("evaluation_score", 0) or 0) > 150
                        for mv in move_evaluations
                    )
                    # Persist via update_memory_after_game.
                    # Mohit 2026-05-29: thread move_evaluations +
                    # user_color through so concept detectors can
                    # grade in-game application of each registered
                    # skill (see services/concept_detectors/).
                    await update_memory_after_game(
                        db=async_db,
                        user_id=user_id,
                        game_result=result_for_brain,
                        accuracy=accuracy or 0,
                        blunders=blunders,
                        mistakes=mistakes,
                        habits_violated=habits_violated,
                        habits_improved=[],
                        opening_played=game.get("opening_name") or game.get("opening"),
                        endgame_reached=len(move_evaluations) > 80,
                        performance_rating=user_rating,
                        coach_prescription=prescription,
                        prescription_type=ptype,
                        mistake_types=mt_list,
                        was_winning=was_winning_flag,
                        move_evaluations=move_evaluations,
                        user_color=game.get("user_color"),
                        game_id=game.get("game_id"),
                    )

                    # Mohit 2026-07-21: build user_opening_progress from real
                    # game history too — see record_opening_exposure_from_game
                    # docstring for why this was needed (1 of 61 real users
                    # had any data; every existing writer required a PWC
                    # lesson first, which imported-game users never take).
                    try:
                        from services.opening_mastery import record_opening_exposure_from_game
                        opening_played_val = game.get("opening_name") or game.get("opening")
                        if opening_played_val:
                            await record_opening_exposure_from_game(
                                async_db, user_id, opening_played_val,
                                result_for_brain, accuracy or 0, blunders,
                            )
                    except Exception as _oe:
                        logger.warning(f"[OPENING-PROGRESS] Failed (non-fatal): {_oe}")

                    # Bust the Lab cache so the new focus shows immediately
                    try:
                        await async_db.coaching_cache.delete_one({"user_id": user_id})
                    except Exception:
                        pass
                finally:
                    async_client.close()

            loop = asyncio.new_event_loop()
            loop.run_until_complete(_run_curriculum_for_imported_game())
            loop.close()
        except Exception as curr_err:
            logger.warning(f"[CURRICULUM] Failed on imported game (non-fatal): {curr_err}")

        # =========================================================================
        # PHASE 6: THINKING SCORE CALCULATION
        # Calculate and store thinking scores for this game
        # =========================================================================
        try:
            from services.thinking_score import calculate_game_thinking_scores

            # Patience is scored from think-time, so the clocks in the PGN have
            # to reach the move evaluations first. Without this the habit is
            # reported unmeasured rather than silently perfect.
            try:
                from services.move_time_analyzer import attach_move_times
                _timed = attach_move_times(
                    game.get("pgn") or "", user_color,
                    game.get("time_control"), move_evaluations)
                logger.info(f"[THINKING SCORE] attached think-time to {_timed} moves for {game_id}")
                # ...and KEEP it. attach_move_times mutates move_evaluations in
                # place, but the analysis document was written ~600 lines above
                # (PHASE 1), so until now every think-time this computed was
                # used for the thinking score and then dropped on the floor:
                # 0 of 19,896 analyses carried `time_spent_seconds`, measured
                # 2026-10-18, with a positive control confirming the field was
                # absent everywhere rather than merely unsampled.
                #
                # It is wanted beyond the score. Think-time is the trigger for
                # the coach companion (docs/coach_companion_scope.md): over
                # 900 games the mistake rate runs 12.4% on moves played under
                # two seconds to 30.8% on moves taking 20-45, and the longest
                # two thinks of a game carry a 34% mistake rate against a
                # 20.2% base. None of that is reachable from an aggregate.
                #
                # One targeted write per analysed game, and only when a clock
                # was actually found -- a PGN without %clk must stay "unknown",
                # never "fast".
                if _timed:
                    db.game_analyses.update_one(
                        {"game_id": game_id, "user_id": user_id},
                        {"$set": {
                            "stockfish_analysis.move_evaluations":
                                move_evaluations,
                        }},
                    )
            except Exception as _mt_err:
                logger.warning(f"[THINKING SCORE] move-time attach failed (non-fatal): {_mt_err}")

            # Build analysis dict for thinking score calculation
            analysis_for_score = {
                "game_id": game_id,
                "move_evaluations": move_evaluations,
                "critical_moments": []  # Will be populated from analysis if available
            }
            
            # Calculate thinking scores
            thinking_scores = calculate_game_thinking_scores(analysis_for_score, user_color)
            thinking_scores["user_id"] = user_id
            thinking_scores["game_id"] = game_id
            
            # Store thinking scores
            db.thinking_scores.update_one(
                {"user_id": user_id, "game_id": game_id},
                {"$set": thinking_scores},
                upsert=True
            )
            
            logger.info(f"[THINKING SCORE] Calculated for {game_id}: {thinking_scores.get('overall_score', 0):.1f}")
        except Exception as ts_err:
            # Non-fatal - log but don't fail the analysis
            logger.warning(f"[THINKING SCORE] Failed to calculate: {ts_err}")
        
        # =========================================================================
        # PHASE 7: DATA FRESHNESS - Refresh all aggregated data
        # This ensures all pages show consistent, up-to-date information
        # =========================================================================
        try:
            from services.data_freshness import refresh_all_user_data
            refresh_result = refresh_all_user_data(db, user_id)
            logger.info(f"[DATA REFRESH] Refreshed all data for {user_id}: {refresh_result.get('updates', {})}")
        except Exception as refresh_err:
            # Non-fatal - log but don't fail the analysis
            logger.warning(f"[DATA REFRESH] Failed to refresh: {refresh_err}")
        
        # =========================================================================
        # PHASE 8: STREAK UPDATE (Mistake-Free Streak - Backend Truth)
        # Updates user's streak based on focus mistake detection
        # This is the SOURCE OF TRUTH - frontend does NOT update streaks
        # =========================================================================
        try:
            from services.mistake_streak_service import update_streak_from_analysis
            
            game_metadata = {
                "result": game.get("result"),
                "user_rating": user_rating,
                "opponent_rating": game.get("opponent_rating"),
                "time_control": game.get("time_control")
            }
            
            streak_result = update_streak_from_analysis(
                db=db,
                user_id=user_id,
                game_id=game_id,
                move_evaluations=move_evaluations,
                user_color=user_color,
                game_metadata=game_metadata
            )
            
            if streak_result.get("streak_changed"):
                result_type = streak_result.get("postgame_result", {}).get("result", "unknown")
                logger.info(f"[STREAK] Updated for {user_id}: {result_type}")
            else:
                logger.info("[STREAK] Game skipped (not valid for streak)")
            
            # =====================================================================
            # AUTO-DETECT FOCUS: If user has no focus set, detect from patterns
            # This ensures focus is ONLY set from real detected patterns
            # =====================================================================
            user_streak = db.users.find_one({"user_id": user_id}, {"streak_data": 1})
            current_focus = user_streak.get("streak_data", {}).get("current_focus_mistake") if user_streak else None
            
            if current_focus is None:
                # Get identity to find most common blunder type
                identity = db.player_identities.find_one({"user_id": user_id})
                if identity:
                    blunder_by_type = identity.get("blunder_taxonomy", {}).get("by_type", {})
                    most_common = identity.get("blunder_taxonomy", {}).get("most_common_type")
                    
                    # Only set focus if we have actual data (count > 0)
                    if most_common and blunder_by_type.get(most_common, 0) > 0:
                        # Map blunder type to streak focus type
                        blunder_to_focus = {
                            "tactical_error": "THREAT_VERIFICATION",
                            "positional_error": "STOPPED_CALCULATION_EARLY",
                            "time_trouble": "FORCING_BLIND",
                            "opening_mistake": "FORCING_BLIND",
                            "endgame_error": "TACTICAL_MISS",
                            "blunder": "THREAT_VERIFICATION",
                            "missed_win": "TACTICAL_MISS",
                            "missed_tactic": "TACTICAL_MISS",
                            "hanging_piece": "HANGING_PIECE"
                        }
                        
                        focus_type = blunder_to_focus.get(most_common, "THREAT_VERIFICATION")
                        
                        db.users.update_one(
                            {"user_id": user_id},
                            {"$set": {"streak_data.current_focus_mistake": focus_type}},
                            upsert=True
                        )
                        logger.info(f"[FOCUS] Auto-detected focus for {user_id}: {most_common} -> {focus_type}")
                
        except Exception as streak_err:
            # Non-fatal - log but don't fail the analysis
            logger.warning(f"[STREAK] Failed to update: {streak_err}")
        
        # =========================================================================
        # PHASE 9: GAME DECRYPTION (Move-by-Move Coaching Narratives)
        # Generates coaching explanations for EVERY move in the game.
        # This is stored once during analysis and loaded instantly on Lab page.
        # =========================================================================
        try:
            from services.game_decryption_service import (
                generate_game_decryption, generate_game_summary,
                detect_opening_from_pgn, get_opening_data
            )
            
            logger.info(f"[DECRYPTION] Generating move-by-move coaching for {game_id}...")
            
            # Add move_index to each evaluation for lookup
            for idx, eval_data in enumerate(move_evaluations):
                eval_data["move_index"] = idx
            
            decryption_data = generate_game_decryption(
                pgn=pgn,
                user_color=user_color,
                move_evaluations=move_evaluations
            )
            
            if decryption_data:
                # V3: Pass opening data for richer summary with opening introduction
                opening_name_d, eco_code_d = detect_opening_from_pgn(pgn)
                opening_data_d = get_opening_data(eco_code_d, opening_name_d)
                decryption_summary = generate_game_summary(decryption_data, user_color, opening_data_d)
                
                # Store in analysis document
                db.game_analyses.update_one(
                    {"game_id": game_id, "user_id": user_id},
                    {"$set": {
                        "decryption_data": decryption_data,
                        "decryption_summary": decryption_summary,
                        "decryption_generated_at": datetime.now(timezone.utc).isoformat()
                    }}
                )
                logger.info(f"[DECRYPTION] Generated {len(decryption_data)} move narratives for {game_id}")
            else:
                logger.warning(f"[DECRYPTION] No data generated for {game_id}")
                
        except Exception as decrypt_err:
            # Non-fatal - log but don't fail the analysis
            logger.warning(f"[DECRYPTION] Failed to generate: {decrypt_err}")
            import traceback
            traceback.print_exc()
        
        # ============ COMMUNITY TRAINING POSITIONS ============
        # Extract training-worthy positions for the community pool
        try:
            import asyncio
            from services.community_training_service import extract_training_positions
            from motor.motor_asyncio import AsyncIOMotorClient
            
            mongo_url = os.environ.get("MONGO_URL", "mongodb://localhost:27017")
            db_name = os.environ.get("DB_NAME", "chess_coach")
            async_client = AsyncIOMotorClient(mongo_url)
            async_db = async_client[db_name]
            
            loop = asyncio.new_event_loop()
            positions = loop.run_until_complete(
                extract_training_positions(async_db, game_id, user_id)
            )
            loop.close()
            async_client.close()
            
            if positions:
                logger.info(f"[TRAINING] Extracted {len(positions)} training positions for {game_id}")
        except Exception as train_err:
            logger.warning(f"[TRAINING] Position extraction failed (non-critical): {train_err}")

        # ============ THE COACH READS THE NEW GAME ============
        # Mohit, 17 Dec: the coach reviews newly analysed games automatically
        # and compares them with what it already knows, with no page opened.
        # After move_observations (phase 3.3a), which it reads. Switched by
        # OBJECTIVES_AI_READING_ENABLED. Only the FIRST analysis of a game
        # played in the last 7 days is read (objective_reading.skip_reason):
        # `game` is the game as this job found it, so an `analyzed_at` on it
        # means a re-analysis; a rebuild or an import of old games reads
        # nothing new. A student never read before gets his one first reading
        # of history here, once his games are all analysed
        # (objective_reading.first_reading). Non-fatal like its neighbours.
        try:
            from services.objective_reading import read_after_analysis_sync

            _read = read_after_analysis_sync(user_id, game_id, game=game, job=job, sync_db=db)
            if _read:
                logger.info("[COACH-READING] %s: %s", game_id,
                            {k: (v if k == "skipped" else len(v)) for k, v in _read.items() if v})
        except Exception as read_err:
            logger.warning(f"[COACH-READING] failed (non-critical): {read_err}")

        # =========================================================================
        # PHASE 10: COACHING ENGINE -- REMOVED 2026-12-08
        #
        # This phase called process_game_for_coaching() on every analysed
        # game and wrote a doc to `coaching_summaries`. It produced 15,864
        # docs for 65 users that NOTHING reads (dependencies checked across
        # backend/ and frontend/src/: the writer, one index, and a mocked
        # test are the only mentions), and every one of them was wrong --
        # detected_issues: 0 on 15,864 of 15,864, because the detector loop
        # filtered on `is_user_move`, a field move_evaluations does not
        # carry. 99.43% of the docs therefore state that the player has
        # MASTERED all ten issue types with 100.0% improvement.
        #
        # It also ran a per-game query over the user's last 10 game_analyses
        # pulling stockfish_analysis.move_evaluations -- the exact scan
        # pattern this file avoids elsewhere -- to feed that empty
        # aggregation.
        #
        # The field-name bug is fixed in services/coaching_engine.py and the
        # function is kept, but it is deliberately not wired here. The
        # student is reached through move_observations and the promotion
        # gate; a second, unvalidated competence-scoring path is not a
        # coaching surface. See STORE_COACHING_SUMMARIES in that module
        # before re-wiring.
        # =========================================================================

        # Did the analysis actually LAND? Reaching this line only proves the
        # pipeline ran to the end, not that its writes survived.
        #
        # 2026-10-22: two of five games re-analysed together came back with
        # stale move_evaluations and a decryption_v5_version from an earlier
        # era -- 172 and 228 against the others' 230 -- no LLM captions, and
        # no engine cards, while both queue rows read status=completed and
        # last_error=None. Re-running either one on the same code succeeded,
        # so the writes were lost rather than the code being wrong. Every
        # phase here has its own try/except and several log a swallowed
        # warning on a Mongo failure (the streak update conflict is one), so
        # a lost write reports success and the review page keeps serving the
        # old analysis with nothing to say so.
        #
        # This does not change retry behaviour -- a loud marker beats a retry
        # loop on a genuinely odd game. It makes a silent failure visible,
        # which is the actual defect.
        try:
            from services.game_decryption_v5_service import (
                V5_COACHING_VERSION as _want_v5)
            _check = db.game_analyses.find_one(
                {"game_id": game_id},
                {"decryption_v5_version": 1,
                 "stockfish_analysis.move_evaluations.eval_line_played": 1,
                 "_id": 0}) or {}
            _mv = ((_check.get("stockfish_analysis") or {})
                   .get("move_evaluations") or [])
            _stored_v5 = _check.get("decryption_v5_version")
            _no_floor = _mv and not any(
                m.get("eval_line_played") for m in _mv)
            if _stored_v5 != _want_v5 or _no_floor:
                logger.error(
                    "[ANALYSIS NOT VERIFIED] %s finished but its writes did "
                    "not land: stored v5=%s wanted %s, %d move(s), floor "
                    "lines present=%s. The page is serving the PREVIOUS "
                    "analysis.",
                    game_id, _stored_v5, _want_v5, len(_mv), not _no_floor)
                db.analysis_queue.update_one(
                    {"game_id": game_id},
                    {"$set": {"analysis_verified": False,
                              "analysis_verify_note":
                                  f"stored v5={_stored_v5} wanted {_want_v5}"
                                  f"; floor_lines={not _no_floor}"}})
            else:
                db.analysis_queue.update_one(
                    {"game_id": game_id},
                    {"$set": {"analysis_verified": True},
                     "$unset": {"analysis_verify_note": ""}})
        except Exception as _verify_err:
            logger.warning("[ANALYSIS NOT VERIFIED] check itself failed for "
                           "%s: %r", game_id, _verify_err)

        # Clock practice (9H): this game's clock position, kept on the
        # time_management topic so the drill serves at once. LAST in the job
        # on purpose: it is engine work (median 0.02 s, slowest 1 in 10 about
        # 5 s, max 8 s on S11's 40 games), so nothing a student is waiting
        # for -- move notes, story, home card -- may queue behind it. Skipped
        # on the express first-game job; that game is read on his first
        # visit to the drill instead (routes/coach_play.py, in the background).
        from services.first_game import FIRST_GAME_PRIORITY as _CLOCK_SKIP_AT
        if (job.get("priority") or 0) < _CLOCK_SKIP_AT:
            try:
                import asyncio as _asyncio_clock
                import chess.engine as _clock_chess_engine
                from motor.motor_asyncio import AsyncIOMotorClient as _AsyncMotor_clock

                def _clock_engine():
                    from config import ANALYSIS_STOCKFISH_PATH
                    eng = _clock_chess_engine.SimpleEngine.popen_uci(ANALYSIS_STOCKFISH_PATH)
                    eng.configure({"Threads": 1, "Hash": 64})
                    return eng

                async def _clock_position():
                    _client = _AsyncMotor_clock(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))
                    _db = _client[os.environ.get("DB_NAME", "chess_coach")]
                    try:
                        from services.clock_practice import keep_game as _clock_keep_game
                        return await _clock_keep_game(_db, user_id, game_id, _clock_engine)
                    finally:
                        _client.close()

                _clock_t0 = time.time()
                _asyncio_clock.run(_clock_position())
                logger.info(f"[clock-practice] {game_id}: {time.time() - _clock_t0:.2f}s")
            except Exception as clock_err:
                logger.warning(f"[clock-practice] failed for {game_id} (non-fatal): {clock_err}")

        logger.info(f"[SUCCESS] Analyzed game {game_id} (accuracy: {accuracy}%, duration: {elapsed:.1f}s)")
        return True
        
    except Exception as e:
        logger.exception(f"[EXCEPTION] Error processing game {game_id}: {e}")
        mark_job_failed(db, game_id, _error_text(e)[:500])
        return False


def _error_text(exc: BaseException) -> str:
    """The exception's message, or its type when the message is empty.

    str(TimeoutError()) is "". 396 failed jobs on production carried an empty
    last_error and analysis_error -- 367 of them from 2026-08-28/29 -- so the
    cause of that outage was recorded nowhere (found 2026-11-09).
    """
    return str(exc) or type(exc).__name__


def mark_job_failed(db, game_id, error_message):
    """Mark a job as failed and update retry count"""
    logger.warning(f"[FAIL] Marking job {game_id} as failed: {error_message[:100]}")
    
    db.analysis_queue.update_one(
        {"game_id": game_id},
        {
            "$set": {
                "status": "failed",
                "failed_at": datetime.now(timezone.utc),
                "failure_reason": "analysis_error",
                "retrying": False,
                **_queue_error_payload(error_message)
            },
            "$inc": {"retry_count": 1}
        }
    )
    
    # IMPORTANT: Update game status so frontend doesn't show "processing" forever
    db.games.update_one(
        {"game_id": game_id},
        {"$set": {"analysis_status": "failed", "analysis_error": error_message[:500]}}
    )


def run_worker():
    """Main worker loop"""
    logger.info(f"Starting analysis worker {WORKER_ID}")
    logger.info(f"Stockfish depth: {STOCKFISH_DEPTH}")
    logger.info(f"Poll interval: {POLL_INTERVAL}s")
    logger.info(f"Job timeout: {JOB_TIMEOUT_MINUTES} minutes")
    logger.info(f"Max retries: {MAX_RETRIES}")
    
    # Set up signal handlers for graceful shutdown
    signal.signal(signal.SIGTERM, signal_handler)
    signal.signal(signal.SIGINT, signal_handler)
    
    # Step 1: Ensure Stockfish is installed
    if not ensure_stockfish_installed():
        logger.error("Cannot start worker - Stockfish is not available")
        sys.exit(1)
    
    # Step 2: Connect to MongoDB
    try:
        db = get_database()
        logger.info("Connected to MongoDB")
    except Exception as e:
        logger.error(f"Failed to connect to MongoDB: {e}")
        sys.exit(1)
    
    # Step 3: Clean up any stuck jobs from previous runs
    logger.info("Checking for stuck jobs...")
    cleanup_stuck_jobs(db)
    
    jobs_processed = 0
    jobs_failed = 0
    last_cleanup = time.time()
    last_stats_log = time.time()
    CLEANUP_INTERVAL = 60  # Run cleanup every minute (reduced from 5 minutes)
    STATS_LOG_INTERVAL = 300  # Log stats every 5 minutes
    
    while not shutdown_requested:
        try:
            current_time = time.time()
            
            # Periodically clean up stuck jobs (more frequently now)
            if current_time - last_cleanup > CLEANUP_INTERVAL:
                cleanup_stuck_jobs(db)
                last_cleanup = current_time
            
            # Log stats periodically
            if current_time - last_stats_log > STATS_LOG_INTERVAL:
                pending_count = db.analysis_queue.count_documents({"status": "pending"})
                processing_count = db.analysis_queue.count_documents({"status": "processing"})
                logger.info(f"[STATS] Processed: {jobs_processed}, Failed: {jobs_failed}, Pending: {pending_count}, Processing: {processing_count}")
                last_stats_log = current_time
            
            # A coach game that has just ended: seconds, not minutes, and the
            # student is still there. The express worker stays free for a new
            # student's first game.
            if not MIN_PRIORITY and go_through_one(db):
                continue

            # Try to claim a job
            job = claim_next_job(db)
            
            if job:
                success = process_job(db, job)
                jobs_processed += 1
                
                if success:
                    logger.info(f"[COMPLETE] Job done. Total processed: {jobs_processed}")
                else:
                    jobs_failed += 1
                    logger.warning(f"[FAILED] Job failed. Total processed: {jobs_processed}, failed: {jobs_failed}")
            else:
                # No jobs available, wait before polling again
                time.sleep(POLL_INTERVAL)
                
        except Exception as e:
            logger.exception(f"[WORKER ERROR] Unexpected error in main loop: {e}")
            time.sleep(POLL_INTERVAL)
    
    logger.info(f"Worker shutting down. Total jobs processed: {jobs_processed}, failed: {jobs_failed}")


# =============================================================================
# FOCUS LOCK COMPLIANCE UPDATE (Step 9)
# =============================================================================

def update_focus_lock_compliance(db, user_id: str, move_evaluations: list):
    """
    Update focus lock compliance after game analysis.
    
    Called immediately after game analysis completes.
    Uses the same move_evaluations from Stockfish analysis (no re-analysis).
    
    Flow:
    1. Check if user has an active focus lock
    2. If active, calculate compliance for this game
    3. Update lock state (games_completed, compliance_score)
    4. Check for completion/extension/strict mode
    5. Persist updated state immediately
    """
    # Step 1: Get user's coach_state with focus_lock
    coach_state = db.coach_states.find_one(
        {"user_id": user_id},
        {"focus_lock": 1, "_id": 0}
    )
    
    if not coach_state:
        logger.debug(f"[FOCUS LOCK] No coach_state for user {user_id}")
        return
    
    focus_lock_doc = coach_state.get("focus_lock")
    if not focus_lock_doc:
        logger.debug(f"[FOCUS LOCK] No active focus lock for user {user_id}")
        return
    
    # Rebuild FocusLock from DB
    lock = focus_lock_from_db(focus_lock_doc)
    if not lock:
        logger.debug(f"[FOCUS LOCK] Failed to parse focus lock for user {user_id}")
        return
    
    # Check if lock is active (not completed/failed)
    if lock.state in ("COMPLETED", "FAILED", "NONE"):
        logger.debug(f"[FOCUS LOCK] Lock not active (state={lock.state}) for user {user_id}")
        return
    
    logger.info(f"[FOCUS LOCK] Processing compliance for user {user_id}, lesson={lock.lesson_key}")
    
    # Step 2: Calculate compliance using the same move_evaluations
    compliance = calculate_compliance(lock.lesson_key, move_evaluations)
    logger.info(f"[FOCUS LOCK] Compliance result: score={compliance.compliance_score:.2f}, "
                f"opportunities={compliance.total_opportunities}, missed={compliance.missed_count}")
    
    # Step 3: Determine trend from existing compliance scores
    all_scores = lock.compliance_scores + [compliance.compliance_score]
    trend = calculate_compliance_trend(all_scores)
    logger.info(f"[FOCUS LOCK] Compliance trend: {trend}")
    
    # Step 4: Update lock state
    updated_lock = update_lock_after_game(lock, compliance, trend)
    logger.info(f"[FOCUS LOCK] Updated state: {updated_lock.state}, "
                f"games={updated_lock.games_completed}/{updated_lock.games_required}, "
                f"avg_compliance={updated_lock.average_compliance:.2f}")
    
    # Step 5: Persist updated state immediately
    db.coach_states.update_one(
        {"user_id": user_id},
        {"$set": {"focus_lock": focus_lock_to_db(updated_lock)}}
    )
    
    # Step 6: Check if we need to trigger deep session
    if should_trigger_deep_session(updated_lock):
        logger.info(f"[FOCUS LOCK] Triggering deep session for user {user_id} (failed_cycles={updated_lock.failed_cycles})")
        # Set a flag for deep session trigger
        db.coach_states.update_one(
            {"user_id": user_id},
            {"$set": {"pending_deep_session": {
                "trigger": "focus_lock_failure",
                "lesson_key": updated_lock.lesson_key,
                "failed_cycles": updated_lock.failed_cycles,
                "created_at": datetime.now(timezone.utc).isoformat()
            }}}
        )
    
    # Step 7: Log terminal states for analytics (silent, internal)
    if updated_lock.state in ("COMPLETED", "FAILED"):
        cycle_log = create_cycle_log(user_id, updated_lock)
        db.focus_lock_analytics.insert_one(cycle_log.to_dict())
        logger.info(f"[FOCUS LOCK ANALYTICS] Logged cycle: user={user_id}, outcome={cycle_log.outcome}, "
                    f"compliance={cycle_log.final_compliance:.2f}, strict_mode={cycle_log.strict_mode_triggered}")
    
    logger.info(f"[FOCUS LOCK] Compliance update complete for user {user_id}")


# =============================================================================
# MODULE TRIGGER DETECTION (Step 10)
# =============================================================================

def detect_and_inject_module(db, user_id: str, game_id: str, user_rating: int):
    """
    Detect which theory module applies to this game and inject it.
    
    Auto-lock if:
    - 3+ triggers in last 10 games
    - High confidence (≥300cp swing)
    - No active focus lock
    """
    # Get the game analysis
    analysis = db.game_analyses.find_one(
        {"game_id": game_id},
        {"_id": 0, "lesson_key": 1, "core_lesson": 1, "stockfish_analysis": 1, 
         "game_phase": 1, "dominant_lesson_key": 1}
    )
    
    if not analysis:
        logger.debug(f"[MODULE TRIGGER] No analysis found for game {game_id}")
        return
    
    # Get recent injections for cooldown check
    recent_injections = list(db.module_injections.find(
        {"user_id": user_id},
        {"_id": 0}
    ).sort("injected_at", -1).limit(20))
    
    # Detect module
    trigger = detect_module_for_game(analysis, user_rating, recent_injections)
    
    if not trigger.triggered:
        logger.debug(f"[MODULE TRIGGER] No module triggered for game {game_id}")
        return
    
    logger.info(f"[MODULE TRIGGER] Detected module {trigger.module_key} for user {user_id} "
                f"(confidence={trigger.confidence}, cp_loss={trigger.evidence_cp_loss})")
    
    # Check for active focus lock
    coach_state = db.coach_states.find_one(
        {"user_id": user_id},
        {"focus_lock": 1, "_id": 0}
    )
    
    has_active_lock = False
    if coach_state and coach_state.get("focus_lock"):
        lock = focus_lock_from_db(coach_state.get("focus_lock"))
        if lock and lock.state not in ("COMPLETED", "FAILED", "NONE"):
            has_active_lock = True
    
    # Get recent triggers for auto-lock check
    recent_triggers = list(db.module_injections.find(
        {"user_id": user_id},
        {"_id": 0, "module_key": 1}
    ).sort("injected_at", -1).limit(10))
    
    # Check auto-lock condition
    should_auto_lock, trigger_count = check_auto_lock_condition(
        trigger.module_key,
        trigger.confidence,
        recent_triggers,
        has_active_lock
    )
    
    trigger.trigger_count_in_window = trigger_count
    trigger.should_auto_lock = should_auto_lock
    
    # Create and store injection record
    injection = create_injection_record(user_id, game_id, trigger, should_auto_lock)
    db.module_injections.insert_one(injection.to_dict())
    
    # Store trigger on the game analysis for Lab page
    db.game_analyses.update_one(
        {"game_id": game_id},
        {"$set": {"module_trigger": trigger.to_dict()}}
    )
    
    logger.info(f"[MODULE TRIGGER] Injected module {trigger.module_key} for game {game_id}")
    
    # Auto-lock if conditions met
    if should_auto_lock:
        focus_lesson = get_focus_lock_lesson_for_module(trigger.module_key)
        if focus_lesson:
            new_lock = create_focus_lock(focus_lesson, games=5)
            
            db.coach_states.update_one(
                {"user_id": user_id},
                {
                    "$set": {
                        "focus_lock": focus_lock_to_db(new_lock),
                        "focus_lock_activated_at": datetime.now(timezone.utc).isoformat(),
                        "focus_lock_trigger": {
                            "source": "auto_module_trigger",
                            "module_key": trigger.module_key,
                            "trigger_count": trigger_count,
                            "game_id": game_id,
                        }
                    }
                },
                upsert=True
            )
            
            logger.info(f"[MODULE TRIGGER] Auto-locked user {user_id} on {focus_lesson} "
                        f"(triggered by {trigger.module_key}, count={trigger_count})")


if __name__ == "__main__":
    run_worker()
