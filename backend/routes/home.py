"""
Home Dashboard & Data Freshness Routes
=======================================

Handles:
- Dashboard statistics (dashboard-stats)
- Game summary migration
- Home dashboard V2 (last battle, chess DNA, patterns, streak)
- Pattern prescription for home page
- Data freshness (refresh, status)
"""

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from typing import List, Optional, Dict, Any
import re
import os
import logging

from routes.auth import get_current_user, User
from blunder_intelligence_service import estimate_rating_impact
from db_filters import ACTIVE_GAMES_FILTER

logger = logging.getLogger(__name__)

# Newest game first by when it was PLAYED. MongoDB sorts a missing value as
# null, which comes last under DESC, so the few games with no typed start time
# fall behind dated ones and are ordered among themselves by import time.
LAST_PLAYED_SORT = [("played_at_utc", -1), ("imported_at", -1)]

# Create router for home/dashboard endpoints
router = APIRouter(tags=["Home & Dashboard"])

# Database reference - will be set by server.py
db = None

def set_db(database):
    """Set the database reference for home routes"""
    global db
    db = database


# ==================== DASHBOARD STATS ====================

@router.get("/dashboard-stats")
async def get_dashboard_stats(user: User = Depends(get_current_user)):
    """Get dashboard statistics including player profile for the current user"""
    total_games = await db.games.count_documents({"user_id": user.user_id, **ACTIVE_GAMES_FILTER})

    # Use game_analyses count as the source of truth for analyzed games
    # (more accurate than games.is_analyzed which can get out of sync)
    analyzed_games = await db.game_analyses.count_documents({"user_id": user.user_id})

    # Count games in queue / retry / failed states
    active_queued_games = await db.analysis_queue.count_documents({
        "user_id": user.user_id,
        "status": {"$in": ["pending", "processing"]}
    })
    await db.analysis_queue.count_documents({
        "user_id": user.user_id,
        "status": {"$in": ["pending", "processing", "failed"]}
    })

    # Get player profile for coaching context
    profile = await db.player_profiles.find_one(
        {"user_id": user.user_id},
        {"_id": 0}
    )

    # Get top weaknesses from profile (with decay) instead of raw patterns
    top_weaknesses = []
    if profile:
        top_weaknesses = profile.get("top_weaknesses", [])[:5]
    else:
        # Fallback to legacy patterns if no profile
        patterns = await db.mistake_patterns.find(
            {"user_id": user.user_id},
            {"_id": 0}
        ).sort("occurrences", -1).to_list(5)
        top_weaknesses = patterns

    # Get queued game IDs FIRST (so we can include them in the query)
    queue_items = await db.analysis_queue.find(
        {"user_id": user.user_id, "status": {"$in": ["pending", "processing", "failed"]}},
        {
            "_id": 0,
            "game_id": 1,
            "status": 1,
            "queued_at": 1,
            "started_at": 1,
            "retry_count": 1,
            "last_error": 1,
            "last_error_at": 1,
            "retrying": 1,
            "failed_at": 1,
        }
    ).to_list(100)
    queued_game_map = {q["game_id"]: q for q in queue_items}
    queued_game_ids = set(queued_game_map.keys())

    # Get recent games (up to 100)
    all_games = await db.games.find(
        {"user_id": user.user_id, **ACTIVE_GAMES_FILTER},
        {
            "_id": 0,
            "game_id": 1,
            "white_player": 1,
            "black_player": 1,
            "user_color": 1,
            "result": 1,
            "platform": 1,
            "opening": 1,
            "is_analyzed": 1,
            "analysis_status": 1,
            "imported_at": 1,
            "pgn": 1  # Need PGN to extract player names if not stored
        }
    ).sort("imported_at", -1).to_list(100)

    # Also fetch any queued games that might not be in the top 100
    all_game_ids = {g["game_id"] for g in all_games}
    missing_queued_ids = queued_game_ids - all_game_ids

    if missing_queued_ids:
        missing_games = await db.games.find(
            {"game_id": {"$in": list(missing_queued_ids)}, "user_id": user.user_id, **ACTIVE_GAMES_FILTER},
            {
                "_id": 0,
                "game_id": 1,
                "white_player": 1,
                "black_player": 1,
                "user_color": 1,
                "result": 1,
                "platform": 1,
                "opening": 1,
                "is_analyzed": 1,
                "analysis_status": 1,
                "imported_at": 1,
                "pgn": 1
            }
        ).to_list(100)
        all_games.extend(missing_games)

    # Categorize games
    analyzed_list = []
    in_queue_list = []
    not_analyzed_list = []  # NEW: Games that haven't been analyzed
    recent_games = []  # For backward compatibility, top 10

    # Enrich games with accuracy from analysis and extract player names from PGN
    for game in all_games:
        # Extract player names from PGN if not already present
        pgn = game.get("pgn", "")
        if pgn:
            if not game.get("white_player") or game.get("white_player") in ["Unknown", "?"]:
                white_match = re.search(r'\[White "([^"]+)"\]', pgn)
                if white_match:
                    game["white_player"] = white_match.group(1)
            if not game.get("black_player") or game.get("black_player") in ["Unknown", "?"]:
                black_match = re.search(r'\[Black "([^"]+)"\]', pgn)
                if black_match:
                    game["black_player"] = black_match.group(1)

            # Also extract ratings from PGN
            white_elo_match = re.search(r'\[WhiteElo "(\d+)"\]', pgn)
            black_elo_match = re.search(r'\[BlackElo "(\d+)"\]', pgn)
            if white_elo_match:
                game["white_rating"] = int(white_elo_match.group(1))
            if black_elo_match:
                game["black_rating"] = int(black_elo_match.group(1))

        # Don't send PGN to frontend (too large)
        if "pgn" in game:
            del game["pgn"]

        game_id = game.get("game_id")

        # Determine analysis status - CHECK QUEUE FIRST (priority)
        if game_id in queued_game_ids:
            # Game is in queue - show it there regardless of is_analyzed flag
            queue_info = queued_game_map.get(game_id, {})
            game["analysis_status"] = queue_info.get("status", "pending")
            game["queued_at"] = queue_info.get("queued_at")
            game["started_at"] = queue_info.get("started_at")
            game["retry_count"] = queue_info.get("retry_count", 0)
            game["last_error"] = queue_info.get("last_error")
            game["last_error_at"] = queue_info.get("last_error_at")
            game["retrying"] = queue_info.get("retrying", False)
            game["failed_at"] = queue_info.get("failed_at")
            in_queue_list.append(game)
        elif game.get("is_analyzed"):
            analysis = await db.game_analyses.find_one(
                {"game_id": game_id, "user_id": user.user_id},
                {"_id": 0, "stockfish_analysis.accuracy": 1, "stockfish_analysis.move_evaluations": 1,
                 "stockfish_analysis.blunders": 1, "stockfish_analysis.mistakes": 1,
                 "game_summary": 1}
            )
            if analysis:
                sf = analysis.get("stockfish_analysis", {})
                accuracy = sf.get("accuracy", 0)
                move_evals = sf.get("move_evaluations", [])
                game["accuracy"] = accuracy
                game["blunders"] = sf.get("blunders", 0)
                game["mistakes"] = sf.get("mistakes", 0)

                # Include rich game summary if available
                game_summary = analysis.get("game_summary")
                if game_summary:
                    game["summary"] = game_summary.get("display", {})
                    game["key_mistakes"] = game_summary.get("key_mistakes", [])[:2]  # Top 2 for list
                    game["problem_phase"] = game_summary.get("problem_phase")
                    game["tags"] = game_summary.get("tags", [])

                # Set opponent name for display
                user_color = game.get("user_color", "white")
                if user_color == "white":
                    game["opponent"] = game.get("black_player", "Opponent")
                else:
                    game["opponent"] = game.get("white_player", "Opponent")

                # If accuracy is 0 and no move evaluations, treat as NOT analyzed (incomplete analysis)
                if accuracy == 0 and len(move_evals) == 0:
                    game["analysis_status"] = "not_analyzed"
                    not_analyzed_list.append(game)
                else:
                    game["analysis_status"] = "analyzed"
                    analyzed_list.append(game)
            else:
                # No analysis record found - treat as not analyzed
                game["analysis_status"] = "not_analyzed"
                not_analyzed_list.append(game)
        else:
            game["analysis_status"] = "not_analyzed"
            not_analyzed_list.append(game)  # Add to not_analyzed list

    # Note: analyzed_games was already set correctly using game_analyses.count_documents()
    # The analyzed_list here only contains games from the recent 100 games query
    # which may not include all historically analyzed games

    # Build recent_games for backward compatibility (top 10 of all games)
    recent_games = all_games[:10]

    analyses = await db.game_analyses.find(
        {"user_id": user.user_id},
        # PERF: exclude the 3 heavy detail blobs (move_evaluations ~42KB,
        # decryption_v5_data ~102KB, decryption_data ~24KB). This handler only
        # reads summary counts — pulling the blobs was ~176KB x 500 games = ~88MB
        # (~48s). Excluding them drops to ~5KB/doc. Full docs are for game review.
        {"_id": 0, "stockfish_analysis.move_evaluations": 0,
         "decryption_v5_data": 0, "decryption_data": 0, "decryption_block": 0}
    ).to_list(500)

    # Sum stats - check both top-level fields and stockfish_analysis (prefer stockfish_analysis)
    total_blunders = 0
    total_mistakes = 0
    total_best_moves = 0

    for a in analyses:
        sf = a.get('stockfish_analysis', {})
        # Prefer Stockfish analysis if available, otherwise use top-level
        total_blunders += sf.get('blunders', 0) or a.get('blunders', 0)
        total_mistakes += sf.get('mistakes', 0) or a.get('mistakes', 0)
        total_best_moves += sf.get('best_moves', 0) or a.get('best_moves', 0)

    # Build response with profile data
    response = {
        "total_games": total_games,
        "analyzed_games": analyzed_games,
        "queued_games": len(in_queue_list),
        "active_queue_games": active_queued_games,
        "not_analyzed_games": len(not_analyzed_list),  # NEW: count of unanalyzed games
        "top_weaknesses": top_weaknesses,
        "recent_games": recent_games,  # Backward compatibility
        "analyzed_list": analyzed_list,  # Only analyzed games
        "in_queue_list": in_queue_list,  # Games currently being analyzed
        "not_analyzed_list": not_analyzed_list,  # NEW: Games that need analysis
        "stats": {
            "total_blunders": total_blunders,
            "total_mistakes": total_mistakes,
            "total_best_moves": total_best_moves
        }
    }

    # Add rating impact estimate
    if len(analyses) >= 5:
        rating_impact = estimate_rating_impact(analyses)
        response["rating_impact"] = rating_impact

    # Add profile summary if available
    if profile:
        response["profile_summary"] = {
            "estimated_level": profile.get("estimated_level", "intermediate"),
            "estimated_elo": profile.get("estimated_elo", 1200),
            "improvement_trend": profile.get("improvement_trend", "stuck"),
            "strengths": profile.get("strengths", [])[:3],
            "learning_style": profile.get("learning_style", "concise"),
            "coaching_tone": profile.get("coaching_tone", "encouraging"),
            "challenges_solved": profile.get("challenges_solved", 0),
            "challenges_attempted": profile.get("challenges_attempted", 0)
        }

    return response


@router.post("/migrate-game-summaries")
async def migrate_game_summaries(user: User = Depends(get_current_user)):
    """
    Migrate existing games to include rich summaries.
    Call this once to backfill summaries for games that have V5 data.
    """
    try:
        from services.game_summary_service import migrate_existing_summaries
        stats = await migrate_existing_summaries(db, user.user_id, limit=50)
        return {
            "success": True,
            "message": f"Migrated {stats['updated']} games",
            "stats": stats
        }
    except Exception as e:
        logger.error(f"Migration failed: {e}")
        return {"success": False, "error": str(e)}


# ==================== HOME DASHBOARD V2 ====================

@router.get("/home/coach-conversation")
async def get_home_coach_conversation(user: User = Depends(get_current_user)):
    """
    The Home page coach conversation — see docs/home_page_coach_conversation_scope.md.
    Replaces the old dashboard stack with a single narrative: relationship-
    stage opener, continuity callback, a hedged belief about why the
    player's headline pattern exists, and one plain action for today.

    Returns { has_conversation: False } when there isn't enough signal yet
    (no analyzed games, or no active focus) — the frontend falls back to
    the existing new-user Activation flow unchanged in that case.
    """
    from services.home_coach_conversation import build_home_conversation

    conversation = await build_home_conversation(db, user.user_id)
    if not conversation:
        return {"has_conversation": False}

    # What the player does with the chances their opponent hands them.
    # Attached here rather than inside build_home_conversation so the scoped
    # narrative (docs/home_page_coach_conversation_scope.md) stays as designed
    # and this can be removed without touching it.
    #
    # punished/missed_opponent_blunder have been written on every move since
    # the deriver was built and read by nothing; this is their first reader.
    # Counts are recomputed from execution_quality and cp_loss rather than the
    # stored booleans, because rows written before 2026-09-25 used a stricter
    # bar that scored a good-but-not-best move as failing to punish.
    punish_line = None
    try:
        from services.punish_rate_coaching import (
            punish_counts_from_observations,
            punish_rate_line,
        )
        observations = await db.move_observations.find(
            {"user_id": user.user_id,
             "$or": [{"missed_opponent_blunder": True},
                     {"punished_opponent_blunder": True}]},
            {"_id": 0, "execution_quality": 1, "cp_loss": 1,
             "missed_opponent_blunder": 1, "punished_opponent_blunder": 1},
        ).to_list(2000)
        counts = punish_counts_from_observations(observations)
        punish_line = punish_rate_line(
            counts["chances_taken"], counts["chances_total"])
    except Exception:
        logger.debug("punish-rate line unavailable (non-fatal)", exc_info=True)

    return {"has_conversation": True, "punish_line": punish_line, **conversation}


@router.get("/home/follow-up")
async def get_home_follow_up(request: Request, tz: Optional[str] = None,
                             user: User = Depends(get_current_user)):
    """Home 1's "did it hold?" line: the watch's verdict on new games for the
    topic the coach gave advice on (coaching_relationship.next_conversation,
    the read Home 2 uses). {"follow_up": None} when the coach has nothing to
    follow up yet. View-as reads and records nothing."""
    from services.home_two_student import home_follow_up

    viewing_as = bool(getattr(getattr(request, "state", None), "view_as", None))
    return {"follow_up": await home_follow_up(db, user.user_id, write=not viewing_as, tz=tz)}


@router.get("/progress/area-grades")
async def get_area_grades(user: User = Depends(get_current_user)):
    """Where the player stands in every part of their game.

    Display-only: it reads stored observations and tells nobody what to do
    next, so it is not gated by detector quality and needs no authorization
    id. A player can see all six areas and all three phases today, while
    exactly one of them is allowed to become a focus.

    Returns measured=False rather than grades when there are too few games --
    an unplayed area is not an excellent one.
    """
    from services.area_grades import counts_from_observations, grade_areas

    observations = await db.move_observations.find(
        {"user_id": user.user_id,
         "execution_quality": {"$in": ["mistake", "blunder"]}},
        {"_id": 0, "missed_pattern": 1, "phase": 1, "execution_quality": 1,
         "game_id": 1},
    ).to_list(50000)

    games_played = len({o.get("game_id") for o in observations if o.get("game_id")})
    counts = counts_from_observations(observations)
    payload = grade_areas(counts, games_played)

    # The card named six areas, said "Needs work" against two of them, and gave
    # the player nowhere to go. Each row that has real unsolved supply for THIS
    # player now carries a `practice` link; the rest stay plain text, because a
    # button leading to an empty page costs a click to learn nothing.
    from services.area_practice_links import attach_practice_links
    return await attach_practice_links(db, user.user_id, payload)


@router.get("/home/session")
async def get_home_session(user: User = Depends(get_current_user)):
    """Today's session: what the coach chose, and why.

    docs/home_session_scope.md. The mode is a decision, not a readout -- measured
    across 70 players the steady state is challenge 41%, improve 30%,
    appreciate 29%, and the first version answered appreciate for 55 of them
    because it treated celebration as a state rather than an event.
    """
    from services.home_session import build_session, record_shown

    session = await build_session(db, user.user_id)
    # Serving it counts as showing it: a celebration the player ignored is
    # still one they have seen, and repeating it is how it stops meaning
    # anything.
    await record_shown(db, user.user_id, session.pop("_appreciation_key", None))
    return session


_coach_file_builds: set = set()


async def _attach_objective_extras(user_id: str, out: Dict[str, Any]) -> None:
    """What Learn needs beside the objective: examples or not, and where to
    practise it.

    Practice follows the OBJECTIVE, never the file's habit: that button once
    sent a student taught king safety to drill something else. `practice_link`
    checks there really is something to solve before it offers a link, so no
    button opens an empty page, and `time_management` correctly gets none.
    """
    from services.area_practice_links import practice_link
    from services.coaching_objective import habit_is_about

    objective = out.get("objective")
    if not objective:
        return
    topic = str(objective.get("topic_key") or "").strip()
    objective["examples_match"] = (
        str(objective.get("chosen_from") or "").startswith("game_read")
        or habit_is_about(out.get("habit"), topic))
    try:
        objective["practice"] = await practice_link(db, user_id, topic) if topic else None
    except Exception as exc:                               # noqa: BLE001
        logger.debug("objective practice unavailable for %s: %s", user_id, exc)
        objective["practice"] = None


async def _nothing_read_yet(user_id: str) -> Optional[Dict[str, Any]]:
    """The page for a student with no analysed game, or None if he has one.

    63 of 146 accounts (measured 2026-12-09) have no file and no analysed game.
    "Your coach is reading your games" is untrue for all of them, and building
    an empty file only to say so costs them a wait.
    """
    from services import player_coach_file as pcf

    if await db.games.find_one({"user_id": user_id, "is_analyzed": True}, {"_id": 1}):
        return None
    out = pcf.payload({"schema_version": pcf.SCHEMA_VERSION, "source": {}}, [])
    # His games are in but not read yet: telling him to import them is wrong.
    out["games_waiting"] = bool(await db.games.find_one({"user_id": user_id}, {"_id": 1}))
    out["objective"] = None
    return out


async def coach_file_for(user_id: str) -> Dict[str, Any]:
    """The player file for the pages, or "building" while it is first made.

    docs/coach_pages_scope.md. Reads the player file only; nothing heavy runs
    on the request. A missing or old-schema file starts one background build
    and answers "building"; the analysis worker keeps the file current after
    every game from then on. Shared by the player's own pages and the academy
    view of a student, so a coach and his student never read two answers.
    """
    import asyncio
    from services import player_coach_file as pcf

    doc = await db[pcf.COLLECTION].find_one({"user_id": user_id}, {"_id": 0})
    if not doc or not (doc.get("source") or {}).get("analysed_games_read"):
        empty = await _nothing_read_yet(user_id)
        if empty:
            return empty
    if not doc or doc.get("schema_version") != pcf.SCHEMA_VERSION:
        if user_id not in _coach_file_builds:
            _coach_file_builds.add(user_id)

            async def _build(uid: str) -> None:
                try:
                    await pcf.build_and_store(db, uid)
                except Exception:
                    logger.exception("player file build failed for %s", uid)
                finally:
                    _coach_file_builds.discard(uid)

            asyncio.create_task(_build(user_id))
        return {"enabled": True, "state": "building"}
    recent = await pcf.recent_starts(db, user_id)
    week = await pcf.week_activity(db, user_id)
    out = pcf.payload(doc, recent, week=week)
    # No moment, link or last game from a variant game, whenever the stored
    # file was built (services/standard_chess is the one rule).
    out = await pcf.without_variant_games(db, out)
    # One objective across every surface.
    #
    # Learn rendered this file's own `habit` under the heading "the habit
    # you're training", while Home resolved the objective through
    # services.coaching_objective, which prefers an active focus over the game
    # read. Measured 2026-12-09 over the 36 students on the current schema,
    # the two named DIFFERENT objectives for 34 of them -- 10 of those the
    # king_attack/king_safety pair, the rename corrected earlier the same day.
    # A student reading both pages was told two different things to work on.
    #
    # The file keeps its habit, because that is what carries the examples from
    # his own games. The objective is served beside it so the page can lead
    # with the one answer and show the examples only when they are examples OF
    # it.
    try:
        # The week's lead (9C phase 2, item 10: a moved reader).
        from services.coaching_objective import lead_objective

        out["objective"] = await lead_objective(db, user_id)
        await _attach_objective_extras(user_id, out)
    except Exception as exc:                               # noqa: BLE001
        # lead_objective is documented never to raise. If that ever changes,
        # the coach pages show the rest of themselves rather than failing.
        logger.debug("objective unavailable for %s: %s", user_id, exc)
        out["objective"] = None
    return out


@router.get("/coach-file")
async def get_coach_file(request: Request, user: User = Depends(get_current_user)):
    """Everything the five coach pages show, from one per-player file.

    Open to whoever can open Learn (LEARN_PAGE_USERS) or the coach pages
    (BETWEEN_GAMES_USERS), and to a super-admin viewing any player through
    view-as."""
    from services import player_coach_file as pcf

    if not pcf.learn_open_for_request(request, user.user_id):
        return {"enabled": False}
    await _record_coach_pages_visit(request, user.user_id, "coach_file")
    return await coach_file_for(user.user_id)


async def _record_coach_pages_visit(request: Request, user_id: str, surface: str) -> None:
    """Server-side exposure record (docs/coaching_intelligence_scope.md, 1a).
    Never during view-as; never allowed to break the page."""
    from services import player_coach_file as pcf

    if getattr(getattr(request, "state", None), "view_as", None):
        return
    try:
        await pcf.record_visit(db, user_id, surface)
    except Exception:
        logger.exception("coach pages visit record failed for %s", user_id)


@router.post("/coach-file/activity")
async def post_coach_file_activity(body: Dict[str, Any], request: Request, user: User = Depends(get_current_user)):
    """He did a piece of this week's plan work: learned the step, opened one of
    his own moments, or played a position. The adherence record of the plan
    (docs/coach_pages_scope.md). View-as is read-only, so an admin viewing a
    player can never write his record."""
    from services import player_coach_file as pcf

    if not pcf.is_enabled_for_request(request, user.user_id):
        raise HTTPException(status_code=403, detail="Not enabled.")
    ok = await pcf.record_activity(db, user.user_id, str(body.get("step_key") or ""),
                                   str(body.get("action") or ""), str(body.get("ref") or ""))
    if not ok:
        raise HTTPException(status_code=400, detail="Unknown plan work.")
    return {"ok": True}


@router.get("/daily-plan")
async def get_daily_plan(request: Request, tz: Optional[str] = None, user: User = Depends(get_current_user)):
    """Today's tasks (docs/daily_coach_plan_scope.md). Same gate as the coach
    pages; `tz` is the browser's own time zone, so the day starts at his midnight."""
    from services import daily_plan as dp
    from services import player_coach_file as pcf

    if not pcf.is_enabled_for_request(request, user.user_id):
        return {"enabled": False}
    viewing_as = bool(getattr(getattr(request, "state", None), "view_as", None))
    await _record_coach_pages_visit(request, user.user_id, "day_card")
    return {"enabled": True, **await dp.today(db, user.user_id, tz, store=not viewing_as)}


@router.get("/study/{puzzle_id}")
async def get_study_game(puzzle_id: str, request: Request, user: User = Depends(get_current_user)):
    """A teaching game to walk through (docs/daily_coach_plan_scope.md, section 9).
    The answer at the pause is graded by POST /training/theme/attempt."""
    from services import player_coach_file as pcf
    from services import teaching_games as tg

    if not pcf.is_enabled_for_request(request, user.user_id):
        raise HTTPException(status_code=403, detail="Not enabled.")
    out = await tg.study_payload(db, str(puzzle_id)[:20])
    if not out:
        raise HTTPException(status_code=404, detail="No such game.")
    return out


@router.post("/daily-plan/tick")
async def post_daily_plan_tick(body: Dict[str, Any], request: Request, user: User = Depends(get_current_user)):
    """He opened a task that is done by opening it. View-as never writes."""
    from services import daily_plan as dp
    from services import player_coach_file as pcf

    if not pcf.is_enabled_for_request(request, user.user_id) or getattr(getattr(request, "state", None), "view_as", None):
        raise HTTPException(status_code=403, detail="Not enabled.")
    if not await dp.tick(db, user.user_id, str(body.get("task_id") or ""), body.get("tz")):
        raise HTTPException(status_code=400, detail="Unknown task.")
    return {"ok": True}


@router.post("/daily-plan/size")
async def post_daily_plan_size(body: Dict[str, Any], request: Request, user: User = Depends(get_current_user)):
    from services import daily_plan as dp
    from services import player_coach_file as pcf

    if not pcf.is_enabled_for_request(request, user.user_id) or getattr(getattr(request, "state", None), "view_as", None):
        raise HTTPException(status_code=403, detail="Not enabled.")
    if not await dp.set_size(db, user.user_id, str(body.get("size") or ""), body.get("tz")):
        raise HTTPException(status_code=400, detail="Unknown size.")
    return {"ok": True}


@router.get("/home/coach-lines")
async def get_home_coach_lines(user: User = Depends(get_current_user)):
    """How he played as a person in his last game, and which clock to play,
    for every player's Home (docs/home_behaviour_and_clock_scope.md). Players
    with the coach pages read the same two lines from /coach-file."""
    from services import player_coach_file as pcf

    try:
        return await pcf.home_lines(db, user.user_id)
    except Exception:
        logger.exception("home coach lines failed for %s", user.user_id)
        return {"behaviour": None, "clock_advice": None}


@router.get("/home/between-games")
async def get_between_games(request: Request, user: User = Depends(get_current_user)):
    """The Home panel. Same payload as /coach-file (one source)."""
    return await get_coach_file(request, user)


@router.get("/trap-school")
async def get_trap_school(user: User = Depends(get_current_user)):
    """The trap school's front page (services/trap_school.py): his own traps
    first (from his player file, read only, never built here), then every trap
    that really happens at 1000-1800 on Lichess."""
    from services import player_coach_file as pcf
    from services import trap_school as ts

    doc = await db[pcf.COLLECTION].find_one({"user_id": user.user_id}, {"_id": 0, "traps": 1})
    return ts.school((doc or {}).get("traps"))


@router.get("/trap-school/{slug}")
async def get_trap_school_trap(slug: str, user: User = Depends(get_current_user)):
    """One trap: the line move by move with its explanation, and real games.

    Opening the page introduces the idea, on the same coaching_topics ladder as
    every other lesson. Before this the trap school wrote nothing at all, so a
    trap the student had already been taught came back as if it were new.
    """
    from services import coaching_relationship as cr
    from services import trap_school as ts

    trap = ts.by_slug(slug)
    if trap is None:
        raise HTTPException(status_code=404, detail="No such trap.")
    await cr.trap_opened(db, user.user_id, slug)
    return trap


@router.post("/trap-school/{slug}/finished")
async def post_trap_school_finished(slug: str, user: User = Depends(get_current_user)):
    """He reached the end of this trap's line. Practice WITH HELP: the page
    showed him every move. 404 for a trap that is not in the school, so a bad
    slug cannot invent a topic."""
    from services import coaching_relationship as cr
    from services import trap_school as ts

    if ts.by_slug(slug) is None:
        raise HTTPException(status_code=404, detail="No such trap.")
    await cr.trap_finished(db, user.user_id, slug)
    return {"ok": True}


@router.get("/home/prepared-focus")
async def get_prepared_focus(user: User = Depends(get_current_user)):
    """What the coach works on with a player who has no active focus yet.

    Mohit, 2026-11-12, on Home's "I have not settled on the one pattern"
    line: "this should never show, coach should be very well prepared". 20 of
    78 players with analysed games had no active focus and saw it. The player
    file always has an answer from their games, in this order:
      1. the habit a PLAN-trusted detector proves (coach plan engine);
      2. otherwise their costliest opening habit;
      3. otherwise the move that decided their last game.
    For every player, not only the coach-pages flag: this replaces a line on
    an existing page. Reads the file; a missing one is built in the background.
    """
    out = await coach_file_for(user.user_id)
    if out.get("state") != "ready":
        return {"state": "building"}
    return prepared_focus(out)


def prepared_focus(out: Dict[str, Any]) -> Dict[str, Any]:
    """The coach's answer from a ready player-file payload (pure, tested)."""
    if not (out.get("source") or {}).get("analysed_games_read"):
        return {"state": "ready", "kind": "reading",
                "title": "Your games are being analysed now.",
                "detail": "When the first ones are read, this is where your coach says what you work on first.",
                "see_url": None}
    habit = out.get("habit")
    if habit:
        first = next((m for m in (habit.get("moments") or []) if m.get("game_id")), None)
        return {
            "state": "ready", "kind": "habit",
            "title": habit["label"],
            "sign": habit.get("warning_sign"),
            "rule": habit.get("rule"),
            "see_url": (f"/game/{first['game_id']}" + (f"?move={first['move_number']}" if first.get("move_number") else ""))
                       if first else None,
        }
    openings = out.get("openings") or []
    if openings:
        h = openings[0]
        return {"state": "ready", "kind": "opening", "title": h["headline"], "detail": h["detail"],
                "see_url": h.get("review_url")}
    # Nothing beyond the last game: say nothing here. LastGameCard, above on
    # the same page, already walks through that game; a second card about it
    # repeated it (Mohit, 2026-11-12: "isn't both things telling same thing?").
    return {"state": "ready", "kind": "none"}


@router.post("/home/today/answer")
async def answer_todays_question(
    request: Dict[str, Any],
    user: User = Depends(get_current_user),
):
    """What the coach says once the player has committed to a reason.

    docs/home_as_a_coach_scope.md, Movement 2. ASKING BEFORE TELLING IS THE
    MECHANISM -- a conclusion handed over is nodded at and forgotten, and a
    belief you committed to and got wrong is remembered. So nothing about the
    answer is in the payload `/home/session` serves; it lives here, behind the
    player having said what they were checking.

    The reply names the belief back before correcting it. The player chose a
    real rule that works most of the time, not a wrong answer.
    """
    from services.coach_today_position import (
        answer_for, record_answer, repeat_note)

    topic = str(request.get("topic") or "").strip()
    reason_id = request.get("reason_id")
    answer = answer_for(topic, reason_id)
    if not answer.get("ok"):
        raise HTTPException(status_code=400, detail="unknown reason")

    # THE ANSWER HAS TO BE REMEMBERED OR THE PAGE NEVER MOVES. Mohit,
    # 2026-10-07: *"it won't change over time, or would it?"* It would not --
    # the first version of this endpoint wrote only the misconception counter,
    # and the board's filter reads a different collection, so the same position
    # came back forever. `record_answer` writes the per-position row that
    # retires it AND the counter, which is what later lets the coach say "you
    # keep telling me this".
    try:
        times_held = await record_answer(
            db, user.user_id, request.get("position_id"), topic,
            str(reason_id), answer)
        # And if this is the same belief as last time, the coach notices
        # instead of re-reading its script. Three simulated sessions on real
        # data produced the identical correction three times, which is the
        # static feeling even after the board started moving.
        answer["repeat"] = repeat_note(times_held)
    except Exception:
        # Losing the record is not worth losing the teaching moment over --
        # but it does mean the same board comes back, so it is logged.
        logger.warning("could not record home answer for %s", user.user_id,
                       exc_info=True)

    return answer


@router.get("/home/chances")
async def get_chances_reading(user: User = Depends(get_current_user)):
    """Of the chances the board gave you, how many did you take?

    docs/chances_not_games_scope.md. Game-independent by design: the unit is the
    chance, so duplicate games and two-move coach stubs contribute nothing to
    either side of the ratio instead of needing to be filtered out.

    Reads the precomputed `user_tactical_eye` document. Running the gate over a
    player's twenty thousand moves takes about twenty seconds, which is not a
    page load; `scripts/compute_tactical_eye.py` fills it.
    """
    from services.chances_reading import build_reading
    from services.chess_habit_reading import build_habits
    from services.two_layer_diagnosis import CACHE_COLLECTION

    stored = await db[CACHE_COLLECTION].find_one(
        {"user_id": user.user_id}, {"_id": 0}) or {}
    reading = build_reading(stored)

    # The context the bars were missing. "Half" means nothing without "against
    # what" -- Mohit asked how the week is going, how regular he is and whether
    # he is learning, and the first build shipped none of it.
    # scripts/compute_habit_reading.py fills these.
    reading["habits"] = build_habits(
        stored.get("week"), stored.get("rhythm"),
        stored.get("session"), stored.get("results"))

    if not reading.get("measured"):
        # The habits stand on their own: a player with too few chances to rate
        # can still be told how regular they have been.
        return reading

    # The weakest shape only becomes a link when that drill actually has
    # positions for this player. `practice_offer` does the supply check, and a
    # button leading to an empty page is worse than no button.
    try:
        from services.motif_drill_service import practice_offer
        offer = await practice_offer(db, user.user_id)
    except Exception:
        offer = None
    weakest = reading.get("weakest") or {}
    if offer and offer.get("motif") == weakest.get("shape"):
        reading["practice"] = {"href": offer["href"], "label": offer["label"]}
    return reading


@router.get("/progress/tactical-eye")
async def get_tactical_eye(user: User = Depends(get_current_user)):
    """Whether this player sees the tactical shapes their games offer.

    Two layers, from the same evidence read two ways: how OFTEN they take the
    chances (knowledge) and whether they give themselves time (behaviour). Same
    missed forks, opposite prescriptions -- teach the shape, or build the habit
    of looking.

    Reads a precomputed document. The opportunity gate runs shape detectors over
    every position at roughly a millisecond each, so computing this on the page
    would cost a player with twenty thousand moves a twenty-second wait.
    `scripts/compute_tactical_eye.py` fills it.

    This is display-and-drill, not the daily instruction: Home still names
    exactly one thing to do today. A player reads this and may choose the drill.
    """
    from services.two_layer_diagnosis import (
        CACHE_COLLECTION,
        NOT_ENOUGH_EVIDENCE,
        card,
    )

    stored = await db[CACHE_COLLECTION].find_one(
        {"user_id": user.user_id}, {"_id": 0})
    if not stored or stored.get("layer") in (None, NOT_ENOUGH_EVIDENCE):
        return {"schema_version": "tactical_eye.v1", "measured": False,
                "reason": "not enough tactical chances watched yet"}

    text = card({"layer": stored["layer"]}, stored.get("drill_pattern"))
    if not text:
        # He finds them. Saying so would be a card nobody needs.
        return {"schema_version": "tactical_eye.v1", "measured": False,
                "reason": "no tactical gap"}

    # THE DRILL SPLIT. A knowledge gap sends him to positions of that shape; a
    # looking habit must NOT send him to more of the same puzzles, because more
    # repetitions of an idea he already knows trains nothing.
    # A knowledge gap in pin or skewer now has a drill BUILT FOR THAT SHAPE
    # (docs/pin_skewer_drill_scope.md), so sending it to the generic tactic pool
    # would be sending him to mostly other shapes. The generic pool stays the
    # fallback for the shapes that have no drill of their own yet.
    motif = str(stored.get("drill_pattern") or "").lower()
    if stored["layer"] == "knowledge":
        drill = (
            {"href": "/training/find/%s" % motif, "label": "Practise %ss" % motif}
            if motif in ("pin", "skewer")
            else {"href": "/training/pattern/missed_tactic",
                  "label": "Find the shape"}
        )
    else:
        drill = {"href": "/training/safety", "label": "Practise the check"}
    return {
        "schema_version": "tactical_eye.v1",
        "measured": True,
        "layer": stored["layer"],
        "headline": text["headline"],
        "body": text["body"],
        "next": text["next"],
        "drill": drill,
    }


@router.get("/progress/how-you-play")
async def get_behaviour_profile(user: User = Depends(get_current_user)):
    """How this player plays -- the behavioural traits, described not graded.

    Display-only for the same reason area-grades is: it reads what is stored
    and tells nobody what to do next, so it needs no detector authorization.
    The focus still names exactly one thing to work on; this says who the
    player is.

    Seven traits, each of which passed the only test that makes a trait real --
    stable within a player across time AND spread across players. Fourteen
    candidates failed and are named in services/behaviour_profile.py so nobody
    rebuilds them.

    A player in the middle half of the population is told nothing about that
    trait, so most people see two to four lines rather than seven. Measured on
    production: 45 of 48 players get at least one.
    """
    from services.behaviour_profile import build_profile, compute_traits

    measured = await compute_traits(db, user.user_id)
    return build_profile(
        measured["traits"],
        moves=measured["moves"],
        timed_moves=measured["timed_moves"],
        samples=measured["samples"],
    )


@router.get("/home/dashboard-v2")
async def get_home_dashboard_v2(user: User = Depends(get_current_user)):
    """
    V2 Home Dashboard — everything the reimagined home page needs in one call.
    Returns: last battle (critical position + FEN), chess DNA, #1 pattern to fix, contextual action.
    """
    from services.game_coach_summary import compute_game_summary, compute_game_memory

    result = {
        "last_battle": None,
        "chess_dna": None,
        "one_thing_to_fix": None,
        "context_action": None,
        "accuracy": 0,
        "games_analyzed": 0,
    }

    try:
        # Get last analyzed game: the one PLAYED last. Import time is not play
        # time: a re-fetch or a backfill imports old games late, and one sync
        # imports several games in the same instant, so sorting by imported_at
        # showed an older game on 2026-11-09. imported_at only breaks ties and
        # orders the few games with no typed start time.
        last_game = await db.games.find_one(
            {"user_id": user.user_id, "is_analyzed": True},
            {"_id": 0}
        , sort=LAST_PLAYED_SORT)

        if not last_game:
            result["context_action"] = {"type": "import", "label": "Import your first game", "href": "/import"}
            return result

        game_id = last_game.get("game_id")
        user_color = last_game.get("user_color", "white")
        game_result = last_game.get("result", "")
        pgn = last_game.get("pgn", "")
        elo_tag = "WhiteElo" if user_color == "white" else "BlackElo"
        m = re.search(rf'\[{elo_tag} "(\d+)"\]', pgn)
        user_rating = int(m.group(1)) if m else 0

        # Get analysis
        analysis = await db.game_analyses.find_one(
            {"game_id": game_id, "user_id": user.user_id},
            {"_id": 0, "stockfish_analysis.move_evaluations": 1}
        )

        if analysis:
            evals = analysis.get("stockfish_analysis", {}).get("move_evaluations", [])

            # Find the critical moment (worst user move)
            if evals:
                user_is_white = user_color == "white"
                user_moves = []
                for i, ev in enumerate(evals):
                    is_user = (i % 2 == 0 and user_is_white) or (i % 2 == 1 and not user_is_white)
                    if is_user and ev.get("cp_loss", 0) >= 100:
                        user_moves.append(ev)

                if user_moves:
                    worst = max(user_moves, key=lambda x: x.get("cp_loss", 0))
                    result["last_battle"] = {
                        "game_id": game_id,
                        "opponent": last_game.get("opponent_name") or (last_game.get("white_player") if user_color == "black" else last_game.get("black_player")),
                        "result": game_result,
                        "user_color": user_color,
                        "fen": worst.get("fen_before", ""),
                        "your_move": worst.get("move_san") or worst.get("move", ""),
                        "best_move": worst.get("best_move", ""),
                        "cp_loss": worst.get("cp_loss", 0),
                        "move_number": worst.get("move_number", 0),
                        "opening": last_game.get("opening", ""),
                    }

                # Fallback: if no worst move found or no FEN, still show the game
                if not result["last_battle"]:
                    result["last_battle"] = {
                        "game_id": game_id,
                        "opponent": last_game.get("opponent_name") or (last_game.get("white_player") if user_color == "black" else last_game.get("black_player")),
                        "result": game_result,
                        "user_color": user_color,
                        "fen": "",
                        "your_move": "",
                        "best_move": "",
                        "cp_loss": 0,
                        "move_number": 0,
                        "opening": last_game.get("opening", ""),
                    }

                # Add behavioral data from analysis
                last_analysis = await db.game_analyses.find_one(
                    {"game_id": game_id, "user_id": user.user_id},
                    {"_id": 0, "coach_summary": 1, "decryption_v5_data.core_lesson": 1, "stockfish_analysis.move_evaluations": 1, "stockfish_analysis.brilliant_moves": 1, "stockfish_analysis.sacrifices": 1}
                )
                if last_analysis and result["last_battle"]:
                    cs = last_analysis.get("coach_summary", {}) or {}
                    dd = last_analysis.get("decryption_v5_data", {})
                    if isinstance(dd, list): dd = {}
                    cl = (dd or {}).get("core_lesson", {}) or {}
                    result["last_battle"]["behavior"] = cs.get("behavioral_insight") or cs.get("key_observation") or ""
                    result["last_battle"]["lesson_label"] = cl.get("short_label", "")

                    # Add brilliant/sacrifice data
                    sf = last_analysis.get("stockfish_analysis", {})
                    brilliant_count = sf.get("brilliant_moves", 0)
                    sacrifice_count = sf.get("sacrifices", 0)

                    # Also count from move evaluations if top-level stats not yet populated
                    if not brilliant_count:
                        me = sf.get("move_evaluations", [])
                        brilliant_count = sum(1 for e in me if e.get("is_brilliant"))
                        sacrifice_count = sum(1 for e in me if e.get("is_sacrifice"))

                    result["last_battle"]["brilliant_moves"] = brilliant_count
                    result["last_battle"]["sacrifices"] = sacrifice_count

                    # Override lesson_label for brilliant games
                    if brilliant_count > 0 and not result["last_battle"]["lesson_label"]:
                        result["last_battle"]["lesson_label"] = "Brilliant sacrifice" if sacrifice_count > 0 else "Brilliant play"

                # Compute summary + memory
                summary = compute_game_summary(evals, game_result, user_color, last_game.get("opening", ""), termination=last_game.get("termination", ""))
                memory = await compute_game_memory(db, user.user_id, summary, user_rating)

                result["chess_dna"] = {
                    "archetype": memory.get("identity", {}).get("archetype", "Developing"),
                    "before_line": memory.get("identity", {}).get("before_line", ""),
                    "after_line": memory.get("identity", {}).get("after_line", ""),
                    "diagnosis": summary.get("diagnosis", ""),
                    "root_cause": summary.get("root_cause", ""),
                }

                # Impact projection as the "one thing to fix"
                impact = memory.get("impact", {})
                if impact.get("estimated_rating_gain", 0) > 0:
                    result["one_thing_to_fix"] = {
                        "pattern": impact.get("pattern_name", ""),
                        "stat_line": impact.get("stat_line", ""),
                        "fix_line": impact.get("fix_line", ""),
                        "diff_line": impact.get("diff_line", ""),
                        "severity": impact.get("severity", ""),
                        "rating_gain": impact.get("estimated_rating_gain", 0),
                    }
                else:
                    # Fallback: if no impact projection, try motif profile weakness
                    prof = await db.player_profiles.find_one(
                        {"user_id": user.user_id},
                        {"_id": 0, "motif_profile": 1}
                    )
                    if prof and prof.get("motif_profile"):
                        motif_data = prof.get("motif_profile", {})

                        # Find weakest motif (highest "got" count)
                        weakest_motif = None
                        max_got = -1
                        for motif_name, stats in motif_data.items():
                            if motif_name in ("made_sound", "made_tunnel"):
                                continue
                            got_count = stats.get("got", 0) if isinstance(stats, dict) else 0
                            if got_count > max_got:
                                max_got = got_count
                                weakest_motif = motif_name

                        if weakest_motif and max_got > 0:
                            motif_labels = {
                                "fork": "Spot forks",
                                "pin": "Spot pins",
                                "skewer": "Spot skewers",
                                "discovered": "Spot discovered attacks",
                                "loose": "Spot undefended pieces"
                            }
                            result["one_thing_to_fix"] = {
                                "pattern": motif_labels.get(weakest_motif, weakest_motif),
                                "stat_line": f"You've been caught {max_got} times",
                                "fix_line": f"Practice spotting {weakest_motif}s in your games",
                                "diff_line": f"Next: drill {weakest_motif} tactics",
                                "severity": "medium",
                                "motif": weakest_motif,
                            }

        # Accuracy — compute from analyses if profile doesn't have it
        profile = await db.player_profiles.find_one({"user_id": user.user_id}, {"_id": 0})
        profile_accuracy = profile.get("average_accuracy", 0) if profile else 0
        if not profile_accuracy:
            # Fallback: compute from game_analyses
            acc_cursor = db.game_analyses.find(
                {"user_id": user.user_id, "stockfish_analysis.accuracy": {"$exists": True}},
                {"_id": 0, "stockfish_analysis.accuracy": 1}
            )
            accs = []
            async for a in acc_cursor:
                acc_val = a.get("stockfish_analysis", {}).get("accuracy")
                if acc_val and acc_val > 0:
                    accs.append(acc_val)
            profile_accuracy = sum(accs) / len(accs) if accs else 0
        result["accuracy"] = profile_accuracy

        # Games count
        result["games_analyzed"] = await db.games.count_documents({"user_id": user.user_id, "is_analyzed": True, **ACTIVE_GAMES_FILTER})
        result["games_imported"] = await db.games.count_documents({"user_id": user.user_id, **ACTIVE_GAMES_FILTER})

        # Contextual action
        user_won = (game_result == "1-0" and user_color == "white") or (game_result == "0-1" and user_color == "black")
        if not user_won and "1/2" not in game_result:
            result["context_action"] = {"type": "review_loss", "label": "Review this loss", "href": f"/game/{game_id}"}
        else:
            result["context_action"] = {"type": "play", "label": "Play another game", "href": "/play-with-coach"}

        # ── STREAK ──
        recent_games = await db.games.find(
            {"user_id": user.user_id, "is_analyzed": True, **ACTIVE_GAMES_FILTER},
            {"_id": 0, "result": 1, "user_color": 1}
        ).sort(LAST_PLAYED_SORT).limit(20).to_list(20)

        streak_type = None
        streak_count = 0
        for g in recent_games:
            res = g.get("result", "")
            uc = g.get("user_color", "white")
            won = (res == "1-0" and uc == "white") or (res == "0-1" and uc == "black")
            draw = "1/2" in res
            r = "W" if won else ("D" if draw else "L")
            if streak_type is None:
                streak_type = r
            if r == streak_type:
                streak_count += 1
            else:
                break

        result["streak"] = {"type": streak_type or "none", "count": streak_count}

        # ── PATTERNS (top 3 with trend) ──
        from services.pattern_memory_service import get_top_patterns
        patterns = await get_top_patterns(db, user.user_id, limit=3)
        result["patterns"] = [
            {
                "label": p.get("label", ""),
                "pattern_type": p.get("pattern_type", ""),
                "recent_count": p.get("recent_count", 0),
                "total_count": p.get("total_count", 0),
                "severity": p.get("severity", ""),
            }
            for p in patterns
        ]

        # ── TRAINING READINESS (puzzle count for top pattern) ──
        if patterns:
            top_pt = patterns[0].get("pattern_type", "")
            if top_pt:
                try:
                    puzzle_count = await db.community_training_positions.count_documents({"pattern_type": top_pt})
                    result["training_ready"] = {
                        "pattern": top_pt,
                        "label": patterns[0].get("label", ""),
                        "puzzles_available": puzzle_count,
                    }
                except Exception:
                    pass

        # ── REVIEW PROGRESS ──
        total_analyzed = await db.games.count_documents({"user_id": user.user_id, "is_analyzed": True, **ACTIVE_GAMES_FILTER})
        total_reviewed = await db.games.count_documents({"user_id": user.user_id, "is_analyzed": True, "reviewed": True, **ACTIVE_GAMES_FILTER})
        pending_review = total_analyzed - total_reviewed
        result["review_progress"] = {
            "total": total_analyzed,
            "reviewed": total_reviewed,
            "pending": pending_review,
        }

        # ── STRENGTH PROFILE ──
        try:
            strength = await db.player_strength_profiles.find_one(
                {"user_id": user.user_id}, {"_id": 0}
            )
            if strength:
                result["strength_profile"] = {
                    "overall_score": strength.get("overall_score", 0),
                    "overall_label": strength.get("overall_label", "emerging"),
                    "strongest": strength.get("strongest"),
                    "weakest": strength.get("weakest"),
                    "headline_stats": strength.get("headline_stats", {}),
                    "domains": {
                        k: {"score": v.get("score", 0), "label": v.get("label", "emerging")}
                        for k, v in (strength.get("domains") or {}).items()
                    },
                }
        except Exception as sp_err:
            logger.debug(f"Strength profile not available: {sp_err}")

    except Exception as e:
        logger.error(f"Home dashboard V2 error: {e}")

    return result


@router.get("/home/coach-home")
async def get_coach_home(user: User = Depends(get_current_user)):
    """
    Personalized home page — feels like opening a text from your coach.
    Combines: greeting, last session recap, current problem, today's plan.
    """
    user_id = user.user_id
    result = {}

    # ─── 1. GREETING + RELATIONSHIP ───
    try:
        memory = await db.coach_memory.find_one(
            {"user_id": user_id},
            {"_id": 0, "games_played": 1, "avg_accuracy": 1, "avg_blunders_per_game": 1,
             "recent_results": 1, "improvement_rate": 1}
        )
        games_together = memory.get("games_played", 0) if memory else 0
        avg_acc = memory.get("avg_accuracy", 0) if memory else 0
        recent_results = memory.get("recent_results", []) if memory else []

        # Accuracy improvement (compare first half vs second half of recent games)
        recent_analyses = await db.game_analyses.find(
            {"user_id": user_id},
            {"_id": 0, "stockfish_analysis.accuracy": 1, "stockfish_analysis.blunders": 1}
        ).sort("created_at", -1).limit(20).to_list(20)

        acc_improving = False
        acc_old = 0
        acc_new = 0
        if len(recent_analyses) >= 6:
            recent_5 = [a.get("stockfish_analysis", {}).get("accuracy", 0) for a in recent_analyses[:5]]
            older_5 = [a.get("stockfish_analysis", {}).get("accuracy", 0) for a in recent_analyses[-5:]]
            acc_new = sum(recent_5) / len(recent_5) if recent_5 else 0
            acc_old = sum(older_5) / len(older_5) if older_5 else 0
            acc_improving = acc_new > acc_old + 3

        # Also count completed coach sessions directly (for onboarding)
        coach_session_count = await db.coach_sessions.count_documents(
            {"user_id": user_id, "status": "completed"}
        )

        result["greeting"] = {
            "games_together": max(games_together, coach_session_count),
            "coach_sessions": coach_session_count,
            "avg_accuracy": round(avg_acc) if avg_acc else None,
            "improving": acc_improving,
            "acc_old": round(acc_old) if acc_old else None,
            "acc_new": round(acc_new) if acc_new else None,
            "recent_results": recent_results[-10:],
        }
    except Exception as e:
        logger.warning(f"[COACH-HOME] Greeting failed: {e}")

    # ─── 2. LAST COACH SESSION RECAP ───
    try:
        last_session = await db.coach_sessions.find_one(
            {"user_id": user_id, "status": "completed"},
            {"_id": 0, "session_id": 1, "result": 1, "user_color": 1,
             "opening_name": 1, "opening_to_teach": 1, "opening_branch": 1,
             "move_history": 1, "created_at": 1, "evaluations": 1,
             "opening_teaching_active": 1}
        , sort=[("created_at", -1)])

        if last_session:
            mh = last_session.get("move_history", [])
            user_moves = [m for m in mh if m.get("by") == "player"]
            total_moves = len(user_moves)

            # Find the worst blunder
            worst_blunder = None
            # What each move cost the student, in pawns. A move that gained
            # ground, or ended the game, is not a blunder.
            from services.coach_game_scores import student_loss

            for m in user_moves:
                cost = student_loss(m)
                if cost is not None:
                    drop = cost / 100
                    if drop > 1.5 and (not worst_blunder or drop > worst_blunder["drop"]):
                        worst_blunder = {
                            "move": m.get("move"),
                            "move_number": mh.index(m) // 2 + 1,
                            "drop": drop,
                        }

            # Opening info
            opening_name = last_session.get("opening_name") or last_session.get("opening_to_teach", "")
            if opening_name:
                opening_name = opening_name.replace("_", " ").title()

            # Simple accuracy: count good moves
            good_moves = sum(1 for m in user_moves
                           if student_loss(m) is not None and student_loss(m) < 50)
            accuracy = round(good_moves / total_moves * 100) if total_moves > 0 else 0

            recap = {
                "result": last_session.get("result", "unknown"),
                "opening": opening_name,
                "branch": last_session.get("opening_branch"),
                "total_moves": total_moves,
                "accuracy": accuracy,
            }

            # Build the story
            result_word = {"win": "You won", "loss": "You lost", "draw": "It was a draw"}.get(
                last_session.get("result"), "Game finished"
            )

            story_parts = []
            if opening_name:
                branch_name = last_session.get("opening_branch", "").replace("_", " ").title()
                if branch_name:
                    story_parts.append(f"You played the {opening_name} — {branch_name} variation.")
                else:
                    story_parts.append(f"You played the {opening_name}.")

            if worst_blunder:
                # Mohit 2026-06-01: home-page story should describe the
                # SHAPE, not the SAN + move number. A 1200 doesn't anchor
                # memory on "Rf1 on move 16" — that belongs on the game
                # review page where the board is right there. Here we
                # tell the macro story (when in the game it tilted) and
                # leave the click-in to the user.
                mv_n = worst_blunder["move_number"] or 0
                if mv_n <= 10:
                    when_phrase = "in the opening"
                elif mv_n <= 25:
                    when_phrase = "in the middlegame"
                else:
                    when_phrase = "in the endgame"
                story_parts.append(
                    f"One move {when_phrase} dropped material."
                )
            elif accuracy >= 80:
                story_parts.append("You played accurately throughout.")

            recap["story"] = f"{result_word}. " + " ".join(story_parts)
            result["last_session"] = recap
    except Exception as e:
        logger.warning(f"[COACH-HOME] Last session failed: {e}")

    # ─── 2b. THE MIRROR (imported games always win when present) ───
    # Imported games are where the user's "in the wild" habits show up
    # — coach_sessions are practice with the coach literally present, a
    # different lens entirely. So whenever we have any analyzed imported
    # game, it takes the Evidence slot regardless of which is more recent.
    # Coach_session recap only survives when there are no imports at all.
    try:
        from services.game_mirror import build_game_mirror
        mirror_session = await build_game_mirror(db, user_id)
        if mirror_session:
            result["last_session"] = mirror_session
    except Exception as e:
        logger.warning(f"[COACH-HOME] Mirror failed: {e}")

    # ─── 3. CURRENT PROBLEM ───
    # Priority: Motif profile (if exists) > problem_lifecycle
    try:
        # First check for motif profile weakness (newer system)
        prof = await db.player_profiles.find_one(
            {"user_id": user_id},
            {"_id": 0, "motif_profile": 1}
        )

        motif_problem = None
        if prof and prof.get("motif_profile"):
            motif_data = prof.get("motif_profile", {})

            # Find weakest motif (highest "got" count)
            weakest_motif = None
            max_got = -1
            for motif_name, stats in motif_data.items():
                if motif_name in ("made_sound", "made_tunnel"):
                    continue
                got_count = stats.get("got", 0) if isinstance(stats, dict) else 0
                if got_count > max_got:
                    max_got = got_count
                    weakest_motif = motif_name

            if weakest_motif and max_got > 0:
                motif_problem = {
                    "category": weakest_motif,
                    "count": max_got,
                    "anger": "recurring",
                    "trending_better": False,
                    "motif": True,
                }

        # If we have a motif problem, use it
        if motif_problem:
            result["problem"] = motif_problem
        else:
            # Fallback to problem_lifecycle
            problems = await db.problem_lifecycle.find(
                {"user_id": user_id, "state": "active"},
                {"_id": 0, "category": 1, "count": 1, "anger": 1}
            ).sort("count", -1).to_list(3)

            if problems:
                top = problems[0]
                category = top.get("category", "")
                count = top.get("count", 0)
                anger = top.get("anger", "first_time")

                # Check recent trend — compare last 5 games vs previous 5
                trending_better = False
                if len(recent_analyses) >= 10:
                    recent_blunders = sum(a.get("stockfish_analysis", {}).get("blunders", 0) for a in recent_analyses[:5])
                    older_blunders = sum(a.get("stockfish_analysis", {}).get("blunders", 0) for a in recent_analyses[5:10])
                    trending_better = recent_blunders < older_blunders

                result["problem"] = {
                    "category": category,
                    "count": count,
                    "anger": anger,
                    "trending_better": trending_better,
                }
    except Exception as e:
        logger.warning(f"[COACH-HOME] Problem detection failed: {e}")

    # ─── 3.5. ACTIVE FOCUS PLAN ───
    try:
        from services.focus_engine import get_user_focus
        focus = await get_user_focus(db, user_id)
        if focus:
            game_results = focus.get("game_results", [])
            clean_count = sum(1 for r in game_results if r.get("clean"))
            total_played = len(game_results)
            target = focus.get("games_target", 5)

            result["focus_plan"] = {
                "name": focus.get("name"),
                "rule": focus.get("rule"),
                "short_rule": focus.get("short_rule"),
                "cluster": focus.get("cluster"),
                "games_played": total_played,
                "games_target": target,
                "clean_count": clean_count,
                "clean_threshold": focus.get("clean_threshold", 3),
                "game_results": [{"clean": r.get("clean"), "violations": r.get("violations", 0)} for r in game_results],
                "last_game_clean": focus.get("last_game_clean"),
            }
    except Exception as e:
        logger.warning(f"[COACH-HOME] Focus plan failed: {e}")

    # ─── 4. TODAY'S PLAN (what to play next) ───
    try:
        from services.opening_mastery_tracker import (
            select_branch_for_game, get_branch_info, OPENING_BRANCH_DATA
        )

        # Find the best opening to suggest
        mastery_docs = await db.user_opening_mastery.find(
            {"user_id": user_id}, {"_id": 0}
        ).to_list(10)

        suggested_opening = None
        suggested_branch = None
        suggested_reason = None

        if mastery_docs:
            # Prefer opening with unseen branches
            for m in mastery_docs:
                key = m.get("opening_key", "")
                if key in OPENING_BRANCH_DATA:
                    branches_seen = m.get("branches_seen", [])
                    total = len(OPENING_BRANCH_DATA[key]["branches"])
                    if len(branches_seen) < total:
                        next_branch = select_branch_for_game(key, branches_seen)
                        if next_branch:
                            branch_data = OPENING_BRANCH_DATA[key]["branches"].get(next_branch, {})
                            suggested_opening = key.replace("_", " ").title()
                            suggested_branch = branch_data.get("name", next_branch.replace("_", " ").title())
                            seen_names = [OPENING_BRANCH_DATA[key]["branches"][b]["name"]
                                         for b in branches_seen if b in OPENING_BRANCH_DATA[key]["branches"]]
                            if seen_names:
                                suggested_reason = f"You know the {', '.join(seen_names)}. Let's try the {suggested_branch}."
                            else:
                                suggested_reason = f"Let's start with the {suggested_branch} variation."
                            break

            # Fallback: continue practicing the last opening
            if not suggested_opening and mastery_docs:
                last = max(mastery_docs, key=lambda m: m.get("last_played") or "")
                key = last.get("opening_key", "")
                suggested_opening = key.replace("_", " ").title()
                games = last.get("games_played", 0)
                suggested_reason = f"You've played {games} game{'s' if games != 1 else ''} — keep building your knowledge."

        # Fallback: suggest based on last session
        if not suggested_opening and result.get("last_session", {}).get("opening"):
            suggested_opening = result["last_session"]["opening"]
            suggested_reason = "Continue where you left off."

        result["todays_plan"] = {
            "opening": suggested_opening,
            "branch": suggested_branch,
            "reason": suggested_reason,
        }

        # Puzzle warmup available?
        problem_cat = result.get("problem", {}).get("category", "")
        if problem_cat:
            puzzle_count = await db.community_puzzles.count_documents(
                {"issue_type": problem_cat, "difficulty": {"$lte": 1400}}
            )
            if puzzle_count >= 3:
                PUZZLE_LABELS = {
                    "one_move_blunder": "piece safety", "piece_safety": "piece safety",
                    "tactical_miss": "finding tactics", "missed_tactic": "finding tactics",
                    "calculation_error": "calculation", "calculation_depth": "calculation",
                    "king_safety": "king safety",
                }
                result["warmup"] = {
                    "available": True,
                    "label": PUZZLE_LABELS.get(problem_cat, problem_cat.replace("_", " ")),
                    "pattern": problem_cat,
                    "count": min(puzzle_count, 5),
                }
    except Exception as e:
        logger.warning(f"[COACH-HOME] Today's plan failed: {e}")

    # ─── ACTIVE FOCUS — single source of truth for "what to work on" ───
    # Same resolver the Lab page uses. Keeps Home / Lab / Training aligned.
    try:
        from services.focus_resolver import get_active_focus
        problem_for_agg = result.get("problem")
        top_problems_hint = [problem_for_agg] if problem_for_agg else None
        result["active_focus"] = await get_active_focus(db, user_id, top_problems_hint)
    except Exception as e:
        logger.warning(f"[COACH-HOME] Active focus failed: {e}")
        result["active_focus"] = None

    # ─── ENGINE 2: next skill to learn (forward-looking) ───
    try:
        from services.today_composer import pick_knowledge_focus
        result["learn_next"] = await pick_knowledge_focus(db, user_id)
    except Exception as e:
        logger.warning(f"[COACH-HOME] Engine 2 failed: {e}")
        result["learn_next"] = None

    # ─── TIER 3: Pattern of the Day ─────────────────────────────────
    # Most-frequent shape-pattern across the user's last 20 analysed games.
    # The named pattern is the memory anchor; the description gives the
    # picture the player should drill until it stops appearing.
    try:
        from services.shape_layer import tally_shapes_across_games
        recent = await db.game_analyses.find(
            {"user_id": user_id},
            {"_id": 0, "decryption_v5_data": 1}
        ).sort("analyzed_at", -1).limit(20).to_list(20)
        per_game = [(a.get("decryption_v5_data") or []) for a in recent]
        tally = tally_shapes_across_games(per_game)
        if tally:
            top = tally[0]
            result["pattern_of_the_day"] = {
                "pattern_id":  top["pattern_id"],
                "name":        top["name"],
                "description": top["description"],
                "count":       top["count"],
                "games":       top["games"],
            }
        else:
            result["pattern_of_the_day"] = None
    except Exception as e:
        logger.warning(f"[COACH-HOME] Pattern of the day failed: {e}")
        result["pattern_of_the_day"] = None

    return result


@router.get("/today")
async def get_today(user: User = Depends(get_current_user)):
    """
    The single prescription for /today — one headline, one action.
    Everything the user needs to know in one shape. No menus.
    """
    from services.today_composer import compose_today
    try:
        return await compose_today(db, user.user_id)
    except Exception as e:
        logger.warning(f"[TODAY] compose failed: {e}")
        return {
            "greeting": "Welcome back.",
            "headline": "Let's play a game.",
            "evidence": [],
            "rule": None,
            "board": None,
            "action": {"verb": "Play", "cta": "Play with me", "href": "/play-with-coach", "medium": "live_game"},
            "streak": None,
            "alternates": [],
            "source": "none",
        }


@router.get("/home/pattern-prescription")
async def get_pattern_prescription(
    user: User = Depends(get_current_user)
):
    """
    Get the user's top recurring patterns with matching training position counts.
    For the Home page: "You've missed forks 4 times -> 3 fork positions waiting in Training"
    """
    from services.pattern_memory_service import get_top_patterns

    patterns = await get_top_patterns(db, user.user_id, limit=3)

    # For each pattern, count available training positions
    prescriptions = []
    for p in patterns:
        pattern_type = p["pattern_type"]

        # Count unsolved positions of this pattern type for the user
        solved_ids = set()
        solved = await db.training_solve_attempts.find(
            {"user_id": user.user_id, "pattern_type": pattern_type, "solved": True},
            {"position_id": 1, "_id": 0}
        ).to_list(100)
        solved_ids = {s["position_id"] for s in solved}

        # Count available unsolved positions
        query = {"pattern_type": pattern_type}
        if solved_ids:
            query["position_id"] = {"$nin": list(solved_ids)}

        available = await db.community_training_positions.count_documents(query)

        prescriptions.append({
            "pattern_type": pattern_type,
            "label": p["label"],
            "recent_count": p["recent_count"],
            "total_count": p["total_count"],
            "severity": p["severity"],
            "training_positions_available": available,
        })

    return {"prescriptions": prescriptions}


# ==================== DATA FRESHNESS ROUTES ====================

@router.post("/data/refresh")
async def refresh_user_data(user: User = Depends(get_current_user)):
    """
    Manually trigger a refresh of all aggregated user data.

    This recalculates:
    - Player identity (Memory tab, coaching context)
    - Journey stats (milestones, streaks)
    - Player profile (dashboard stats)
    - Thinking scores

    Call this after importing games or if data seems stale.
    """
    from services.data_freshness import refresh_all_user_data

    # Use synchronous DB connection for the service
    from pymongo import MongoClient

    sync_client = MongoClient(os.environ.get('MONGO_URL'))
    sync_db = sync_client[os.environ.get('DB_NAME', 'test_database')]

    result = refresh_all_user_data(sync_db, user.user_id)

    sync_client.close()

    return result


@router.get("/data/status")
async def get_data_status(user: User = Depends(get_current_user)):
    """
    Get the freshness status of user data across all collections.
    """
    status = {}

    # Check player_identity
    identity = await db.player_identities.find_one(
        {"user_id": user.user_id},
        {"_id": 0, "updated_at": 1, "games_analyzed": 1}
    )
    status["player_identity"] = {
        "exists": identity is not None,
        "games_analyzed": identity.get("games_analyzed") if identity else 0,
        "updated_at": identity.get("updated_at") if identity else None
    }

    # Check player_profile
    profile = await db.player_profiles.find_one(
        {"user_id": user.user_id},
        {"_id": 0, "updated_at": 1, "games_analyzed": 1}
    )
    status["player_profile"] = {
        "exists": profile is not None,
        "games_analyzed": profile.get("games_analyzed") if profile else 0,
        "updated_at": profile.get("updated_at") if profile else None
    }

    # Check thinking scores
    score_count = await db.thinking_scores.count_documents({"user_id": user.user_id})
    status["thinking_scores"] = {
        "count": score_count
    }

    # Check total games vs analyzed
    total_games = await db.games.count_documents({"user_id": user.user_id, **ACTIVE_GAMES_FILTER})
    game_ids = [g["game_id"] async for g in db.games.find({"user_id": user.user_id, **ACTIVE_GAMES_FILTER}, {"_id": 0, "game_id": 1})]
    analyzed_games = await db.game_analyses.count_documents({"game_id": {"$in": game_ids}})

    status["games"] = {
        "total": total_games,
        "analyzed": analyzed_games,
        "pending": total_games - analyzed_games
    }

    return status
