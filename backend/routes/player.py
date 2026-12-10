"""
Player Routes
=============

Handles player profile, progress, weaknesses, training, and blunder intelligence.

Endpoints:
- GET /progress/coaching-report - Coaching-oriented progress report
- GET /progress/journey - Trajectory data for progress page
- GET /progress - Progress metrics (rating, accuracy, blunders, habits)
- GET /progress/v2 - NEW Progress page with badges, coach assessment, before/after
- GET /badges - Badge scores
- GET /badges/{badge_key}/details - Badge drill-down
- GET /patterns - Mistake patterns
- GET /profile - Player coaching profile
- POST /profile/recalculate - Recalculate profile stats
- GET /profile/weaknesses - Top weaknesses with decay
- GET /profile/strengths - Player strengths
- PATCH /profile/preferences - Update coaching preferences
- GET /weakness-categories - Predefined weakness categories
- POST /profile/challenge-result - Record challenge result
- GET /loss-streak-status - Loss streak / Plateau Breaker check
- GET /blind-spots - Recurring turning point patterns
- GET /training-recommendations - AI training recommendations
- GET /rating/trajectory - Rating prediction and trajectory
- GET /training/time-management - Time management analysis
- GET /training/fast-thinking - Calculation speed analysis
- GET /training/puzzles - Personalized puzzles from mistakes
- POST /training/puzzles/{puzzle_index}/solve - Submit puzzle solution
- GET /progress/player-profile - Player coaching narrative profile
- GET /progress/evolution - Rolling window evolution data
- GET /progress/openings - Opening performance evolution
- GET /positional-insight/{structure_id} - Pawn structure deep dive
- GET /knowledge-base/structures - All pawn structures
- GET /knowledge-base/imbalances - All strategic imbalances
- GET /weakness-ranking - Dominant weakness ranking
- GET /win-state - Win-state blunder analysis
- GET /heatmap - Mistake heatmap
- POST /drill/positions - Pattern drill positions
- GET /rating-impact - Rating impact estimate
- GET /identity - Chess identity profile
- GET /mission - Current mission
- GET /milestones - Achievement milestones
"""

import os
from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from typing import Optional, List, Dict, Any
from datetime import datetime, timezone
import logging
import json

logger = logging.getLogger(__name__)

# Create router for player endpoints
router = APIRouter(tags=["Player"])

# Database reference - will be set by server.py
db = None

# LLM function reference - will be set by server.py
call_llm_fn = None


def set_db(database):
    """Set the database reference for player routes"""
    global db
    db = database


def set_llm(llm_fn):
    """Set the LLM function reference for player routes"""
    global call_llm_fn
    call_llm_fn = llm_fn


# Import User model and get_current_user from auth routes
from routes.auth import User, get_current_user

# Import from config
from config import DEFAULT_RATING

# Import Player Profile service
from player_profile_service import (
    get_or_create_profile,
    record_challenge_result,
    WEAKNESS_CATEGORIES,
    LearningStyle,
    CoachingTone
)

# Import Rating & Training service
from rating_service import (
    predict_rating_trajectory,
    calculate_improvement_velocity,
    analyze_time_usage,
    generate_calculation_analysis,
    fetch_platform_ratings
)

# Import Blunder Intelligence service
from blunder_intelligence_service import (
    get_dominant_weakness_ranking,
    get_win_state_analysis,
    get_mistake_heatmap,
    estimate_rating_impact,
    get_identity_profile,
    check_milestones,
    get_drill_positions
)


# ==================== PYDANTIC MODELS ====================

class UpdateCoachingPreferencesRequest(BaseModel):
    learning_style: Optional[str] = None  # "concise" or "detailed"
    coaching_tone: Optional[str] = None   # "firm", "encouraging", "balanced"


class RecordChallengeResultRequest(BaseModel):
    weakness_category: str
    weakness_subcategory: str
    success: bool
    puzzle_id: Optional[str] = None


class DrillRequest(BaseModel):
    """Request for drill positions"""
    pattern: Optional[str] = None  # Behavioral pattern to filter by
    state: Optional[str] = None  # Game state: "winning", "equal", "losing"
    limit: int = 5


# ==================== PROGRESS ROUTES ====================


@router.get("/progress/coaching-report")
async def get_coaching_progress_report(user: User = Depends(get_current_user)):
    """
    Coaching-oriented progress report.
    Tracks weakness control, habits evolution, phase understanding, review impact.
    """
    from services.progress_report_service import build_coaching_report
    report = await build_coaching_report(db, user.user_id)
    return report


@router.get("/progress/complete-coaching")
async def get_complete_coaching_progress(
    user: User = Depends(get_current_user),
):
    """Return the canonical Phase 8 practice-versus-transfer projection."""
    from services.phase8_release_evidence import (
        build_phase8_journey_projection,
        record_phase8_reach_event,
    )

    projection = await build_phase8_journey_projection(db, user.user_id)
    if projection.get("enabled"):
        focus = projection.get("focus") or {}
        transfer = projection.get("transfer") or {}
        await record_phase8_reach_event(
            db,
            user.user_id,
            step="progress_verdict_served",
            source_id=(
                f"{focus.get('focus_id') or 'current'}:"
                f"{transfer.get('evidence_identity') or 'unknown'}"
            ),
            metadata={
                "verdict": transfer.get("verdict"),
                "evidence_identity": transfer.get("evidence_identity"),
            },
        )
        projection = await build_phase8_journey_projection(db, user.user_id)
    return projection


@router.get("/progress/chances")
async def get_progress_chances(user: User = Depends(get_current_user)):
    """What came up in this player's games, and what they did with it.

    Behind no flag at all, deliberately: the page this feeds replaced one
    whose only source was the phase-8 projection, and that gate returned
    enabled=0 for all 139 users in production on 2026-11-27.
    docs/progress_page_scope.md.
    """
    from services.progress_chances import build_progress_chances

    return await build_progress_chances(db, user.user_id)


@router.get("/progress/student")
async def get_student_progress(user: User = Depends(get_current_user)):
    """What the coach knows about this student and what is changing.

    Behind no flag. Every source inside it fails and empties on its own
    (services/progress_student.py).
    """
    from services.progress_student import build

    return await build(db, user.user_id)


class JourneyAnswer(BaseModel):
    insight_id: str
    answer: str


@router.post("/progress/student/answer")
async def answer_the_coach(body: JourneyAnswer, user: User = Depends(get_current_user)):
    """The student answers a question on Your Chess Journey (services/journey.py)."""
    from services.journey import answer

    out = await answer(db, user.user_id, body.insight_id, body.answer)
    if out is None:
        raise HTTPException(status_code=404, detail="That question is no longer open.")
    return out


class JourneySaid(BaseModel):
    question_id: str
    question: str = ""
    said: str


@router.post("/progress/student/say")
async def say_to_the_coach(body: JourneySaid, user: User = Depends(get_current_user)):
    """The student types an answer at the end of their story (services/journey.py).

    Separate from /answer on purpose: that one takes one of a question's own
    option keys and 404s on anything else.
    """
    from services.journey import said_back

    try:
        return await said_back(db, user.user_id, body.question_id, body.question, body.said)
    except ValueError:
        raise HTTPException(status_code=400, detail="There was nothing to save.")


@router.get("/progress/real")
async def get_real_progress(user: User = Depends(get_current_user)):
    """
    Real progress — compares pre-training behavior vs post-training behavior.

    Only meaningful AFTER user has:
    1. Completed training (training_lock.unlocked = true)
    2. Played games AFTER training

    Returns:
    {
        "state": "not_started" | "waiting_for_games" | "tracking",
        "focus_pattern": "threw_winning",
        "focus_label": "Throwing winning positions",
        "pre_training": { "games": 5, "mistakes": 4 },
        "post_training": { "games": 3, "mistakes": 1 },
        "verdict": "improving" | "no_change" | "slipping",
        "post_training_games": [ ... ]
    }
    """
    from services.community_training_service import get_training_progress
    from services.game_reason_classifier import classify_game_reason, aggregate_game_reasons

    # 1. Get the REAL focus — from game_reason_classifier, not cognitive gaps
    # This matches what Home and Lab show
    all_analyses_for_reasons = await db.game_analyses.find(
        {"user_id": user.user_id},
        {"_id": 0, "game_id": 1, "stockfish_analysis.move_evaluations": 1, "stockfish_analysis.accuracy": 1}
    ).sort("created_at", -1).limit(30).to_list(30)

    game_map = {}
    for g in await db.games.find({"user_id": user.user_id, "is_analyzed": True},
        {"_id": 0, "game_id": 1, "result": 1, "user_color": 1, "termination": 1}).to_list(100):
        game_map[g["game_id"]] = g

    all_reasons = []
    for a in all_analyses_for_reasons:
        gid = a.get("game_id", "")
        g = game_map.get(gid, {})
        evals = a.get("stockfish_analysis", {}).get("move_evaluations", [])
        reason = classify_game_reason(
            move_evaluations=evals,
            game_result=g.get("result", ""),
            user_color=g.get("user_color", "white"),
            termination=g.get("termination", "unknown"),
            accuracy=a.get("stockfish_analysis", {}).get("accuracy", 0),
        )
        all_reasons.append({"game_id": gid, **reason})

    top_problems = aggregate_game_reasons(all_reasons)
    if not top_problems:
        return {"state": "not_started", "message": "No patterns detected yet."}

    # Focus = the #1 game-level problem category
    focus_category = top_problems[0]["category"]

    # For training, we need the move-level pattern (cognitive gap)
    from services.pattern_memory_service import get_top_patterns
    top_patterns = await get_top_patterns(db, user.user_id, limit=1)
    focus_pattern = top_patterns[0].get("pattern_type", "") if top_patterns else focus_category

    LABELS = {
        "tactical_miss": "Tactical mistakes", "one_move_blunder": "Hanging pieces",
        "calculation_error": "Shallow calculation", "calculation_depth": "Shallow calculation",
        "positional": "Positional errors", "endgame_collapse": "Endgame mistakes",
        "opening_disaster": "Opening mistakes", "time_collapse": "Time pressure mistakes",
        "threw_winning": "Throwing winning positions", "piece_safety": "Piece safety mistakes",
        "ignore_threat": "Missing opponent threats", "missed_tactic": "Missed tactics",
        "king_safety": "King safety mistakes", "conversion": "Conversion failures",
    }
    focus_label = LABELS.get(focus_category, focus_category.replace("_", " ").title())

    # 2. Check training completion
    TRAINING_TARGET = 5
    progress = await get_training_progress(db, user.user_id, focus_pattern, TRAINING_TARGET)

    if not progress["completed"]:
        return {
            "state": "not_started",
            "focus_pattern": focus_pattern,
            "focus_label": focus_label,
            "training_progress": progress["correct"],
            "training_target": TRAINING_TARGET,
        }

    # 3. Find training completion timestamp
    # Approximate: find the Nth correct solve attempt for this pattern
    solve_cursor = db.training_solve_attempts.find(
        {"user_id": user.user_id, "pattern_type": focus_pattern, "solved": True},
        {"_id": 0, "attempted_at": 1}
    ).sort("attempted_at", 1).limit(TRAINING_TARGET)
    solves = await solve_cursor.to_list(TRAINING_TARGET)

    if len(solves) < TRAINING_TARGET:
        return {
            "state": "not_started",
            "focus_pattern": focus_pattern,
            "focus_label": focus_label,
        }

    training_completed_at = solves[-1].get("attempted_at", "")

    # 4. Split games into pre-training and post-training
    all_games = await db.games.find(
        {"user_id": user.user_id, "is_analyzed": True},
        {"_id": 0, "game_id": 1, "result": 1, "user_color": 1, "termination": 1,
         "imported_at": 1, "opponent_name": 1, "opening": 1}
    ).sort("imported_at", -1).to_list(100)

    # Also get coach play sessions as "games"
    coach_sessions = await db.coach_sessions.find(
        {"user_id": user.user_id, "result": {"$exists": True}},
        {"_id": 0, "session_id": 1, "result": 1, "user_color": 1,
         "created_at": 1, "evaluations": 1, "move_history": 1}
    ).sort("created_at", -1).to_list(50)

    pre_games = []
    post_games = []

    # Classify imported games
    for g in all_games:
        gid = g.get("game_id", "")
        imported = g.get("imported_at", "")

        a = await db.game_analyses.find_one(
            {"game_id": gid, "user_id": user.user_id},
            {"_id": 0, "stockfish_analysis.move_evaluations": 1, "stockfish_analysis.accuracy": 1}
        )
        if not a:
            continue

        evals = a.get("stockfish_analysis", {}).get("move_evaluations", [])
        reason = classify_game_reason(
            move_evaluations=evals,
            game_result=g.get("result", ""),
            user_color=g.get("user_color", "white"),
            termination=g.get("termination", "unknown"),
            accuracy=a.get("stockfish_analysis", {}).get("accuracy", 0),
        )

        game_entry = {
            "game_id": gid,
            "opponent": g.get("opponent_name", "Opponent"),
            "result": reason["result"],
            "category": reason["category"],
            "label": reason["label"],
            "has_focus_mistake": reason["category"] == focus_category,
            "source": "imported",
        }

        if imported and imported > training_completed_at:
            post_games.append(game_entry)
        else:
            pre_games.append(game_entry)

    # Classify coach play sessions
    # Map game-level categories to move-level patterns for coach session matching
    CATEGORY_TO_GAPS = {
        "threw_winning": ["calculation_depth", "tactical_oversight", "conversion", "piece_safety"],
        "tactical_miss": ["missed_tactic", "tactical_oversight"],
        "one_move_blunder": ["piece_safety", "hanging_piece"],
        "time_collapse": ["time_pressure", "time_management"],
        "opening_disaster": ["opening_knowledge"],
        "endgame_collapse": ["endgame_technique"],
        "positional": ["piece_activity", "pawn_structure"],
    }
    focus_gaps = CATEGORY_TO_GAPS.get(focus_category, [focus_pattern])

    for s in coach_sessions:
        created = s.get("created_at", "")
        if isinstance(created, str) and created > training_completed_at:
            session_evals = s.get("evaluations", [])
            has_focus = any(
                e.get("cognitive_gap", "") in focus_gaps or e.get("concept_id", "") in focus_gaps
                for e in session_evals
                if (e.get("cp_loss", 0) or 0) >= 100
            )
            result_str = str(s.get("result", "")).lower()
            post_games.append({
                "game_id": s.get("session_id", ""),
                "opponent": "Coach",
                "result": "loss" if "loss" in result_str or "0-1" in result_str else "win",
                "category": "coach_game",
                "label": "Coached game",
                "has_focus_mistake": has_focus,
                "source": "coach",
            })

    # 5. Check if enough post-training games
    if len(post_games) < 3:
        return {
            "state": "waiting_for_games",
            "focus_pattern": focus_pattern,
            "focus_label": focus_label,
            "post_games_played": len(post_games),
            "post_games_needed": 3,
        }

    # 6. Compare
    pre_window = pre_games[:10]  # Last 10 pre-training games
    post_window = post_games[:10]  # Last 10 post-training games

    pre_mistakes = sum(1 for g in pre_window if g["has_focus_mistake"])
    post_mistakes = sum(1 for g in post_window if g["has_focus_mistake"])

    if post_mistakes < pre_mistakes:
        verdict = "improving"
    elif post_mistakes > pre_mistakes:
        verdict = "slipping"
    else:
        verdict = "no_change"

    return {
        "state": "tracking",
        "focus_pattern": focus_pattern,
        "focus_label": focus_label,
        "pre_training": {
            "games": len(pre_window),
            "mistakes": pre_mistakes,
        },
        "post_training": {
            "games": len(post_window),
            "mistakes": post_mistakes,
        },
        "verdict": verdict,
        "post_training_games": [
            {"opponent": g["opponent"], "result": g["result"],
             "had_mistake": g["has_focus_mistake"], "source": g["source"]}
            for g in post_window[:5]
        ],
    }


@router.get("/progress/journey")
async def get_progress_journey(user: User = Depends(get_current_user)):
    """
    Progress V2 — trajectory data for the reimagined progress page.
    Returns: accuracy journey (per-game), biggest shift, still leaking area, win rate trend.
    """
    # Get per-game accuracy + blunders chronologically
    analyses = await db.game_analyses.find(
        {"user_id": user.user_id},
        {"_id": 0, "game_id": 1, "stockfish_analysis.accuracy": 1, "stockfish_analysis.blunders": 1,
         "stockfish_analysis.mistakes": 1, "created_at": 1}
    ).sort("created_at", 1).to_list(100)

    games = await db.games.find(
        {"user_id": user.user_id, "is_analyzed": True},
        {"_id": 0, "game_id": 1, "result": 1, "user_color": 1, "opponent_name": 1,
         "white_player": 1, "black_player": 1, "imported_at": 1}
    ).sort("imported_at", 1).to_list(100)

    game_lookup = {g["game_id"]: g for g in games}

    # Build journey points
    journey = []
    for a in analyses:
        gid = a.get("game_id", "")
        sf = a.get("stockfish_analysis", {})
        acc = sf.get("accuracy")
        if acc is None:
            continue
        g = game_lookup.get(gid, {})
        user_color = g.get("user_color", "white")
        result = g.get("result", "")
        user_won = (result == "1-0" and user_color == "white") or (result == "0-1" and user_color == "black")
        is_draw = "1/2" in result

        opp = g.get("opponent_name") or (g.get("white_player") if user_color == "black" else g.get("black_player")) or ""
        journey.append({
            "game_id": gid,
            "accuracy": round(acc, 1),
            "blunders": sf.get("blunders", 0),
            "mistakes": sf.get("mistakes", 0),
            "result": "W" if user_won else ("D" if is_draw else "L"),
            "opponent": opp[:12],
        })

    # Thinking score history from thinking_scores
    scores = await db.thinking_scores.find(
        {"user_id": user.user_id},
        {"_id": 0, "game_id": 1, "habit_scores": 1, "calculated_at": 1}
    ).sort("calculated_at", 1).to_list(100)

    # Build dimension trends (from thinking_scores habit_scores)
    dimensions = {}  # {dimension: [scores over time]}
    for s in scores:
        hs = s.get("habit_scores", {})
        for dim, data in hs.items():
            if isinstance(data, dict) and "score" in data:
                if dim not in dimensions:
                    dimensions[dim] = []
                dimensions[dim].append(data["score"])

    # Find biggest shift (most improved dimension in last 10 vs prev 10)
    biggest_shift = None
    still_leaking = None
    best_delta = 0
    worst_stagnant = None

    for dim, vals in dimensions.items():
        if len(vals) < 5:
            continue
        recent = vals[-min(10, len(vals)):]
        older = vals[:-len(recent)] if len(vals) > len(recent) else vals[:len(vals)//2]
        if not older:
            continue
        recent_avg = sum(recent) / len(recent)
        older_avg = sum(older) / len(older)
        delta = recent_avg - older_avg
        pct = (delta / max(older_avg, 1)) * 100

        readable = dim.replace("_", " ").title()
        if delta > best_delta:
            best_delta = delta
            biggest_shift = {
                "dimension": readable,
                "from_score": round(older_avg, 1),
                "to_score": round(recent_avg, 1),
                "delta_pct": round(pct),
            }
        if abs(delta) < 3 and recent_avg < 50:
            if worst_stagnant is None or recent_avg < worst_stagnant["score"]:
                worst_stagnant = {"dimension": readable, "score": round(recent_avg, 1), "games_stuck": len(vals)}

    still_leaking = worst_stagnant

    # Win rate trend (last 10 vs prev 10)
    recent_games = journey[-10:] if len(journey) >= 10 else journey
    prev_games = journey[-20:-10] if len(journey) >= 20 else journey[:max(len(journey)//2, 1)]
    recent_wins = sum(1 for g in recent_games if g["result"] == "W")
    recent_losses = sum(1 for g in recent_games if g["result"] == "L")
    prev_wins = sum(1 for g in prev_games if g["result"] == "W")
    prev_losses = sum(1 for g in prev_games if g["result"] == "L")

    win_trend = {
        "recent": {"wins": recent_wins, "losses": recent_losses, "total": len(recent_games)},
        "previous": {"wins": prev_wins, "losses": prev_losses, "total": len(prev_games)},
        "improving": recent_wins > prev_wins,
    }

    # Current accuracy
    recent_acc = [g["accuracy"] for g in journey[-10:]] if journey else []
    current_accuracy = round(sum(recent_acc) / len(recent_acc), 1) if recent_acc else 0

    return {
        "journey": journey,
        "current_accuracy": current_accuracy,
        "games_analyzed": len(journey),
        "biggest_shift": biggest_shift,
        "still_leaking": still_leaking,
        "win_trend": win_trend,
    }


@router.get("/progress")
async def get_progress_metrics(user: User = Depends(get_current_user)):
    """
    Get progress metrics for the /progress page.
    Shows rating, accuracy, blunders, and habit trends.
    """
    user_doc = await db.users.find_one({"user_id": user.user_id}, {"_id": 0})

    # Fetch rating data
    rating_data = {"current": None, "change": 0, "peak": None, "habit_correlation": None}

    # Check both field naming conventions
    chess_com_user = user_doc.get("chesscom_username") or user_doc.get("chess_com_username")
    lichess_user = user_doc.get("lichess_username")

    if chess_com_user or lichess_user:
        try:
            ratings = await fetch_platform_ratings(chess_com_user, lichess_user)
            if ratings:
                # Get rating from chess_com or lichess
                platform_data = ratings.get("chess_com") or ratings.get("lichess") or {}
                for category in ["rapid", "blitz", "bullet"]:
                    rating_val = platform_data.get(category)
                    if rating_val:
                        rating_data["current"] = rating_val
                        rating_data["peak"] = rating_val  # We don't have historical peak easily
                        break
        except Exception as e:
            logger.warning(f"Failed to fetch ratings: {e}")

    # Get recent analyses for accuracy and blunders
    recent_analyses = await db.game_analyses.find(
        {"user_id": user.user_id},
        {"_id": 0, "accuracy": 1, "blunders": 1, "mistakes": 1, "created_at": 1,
         "stockfish_failed": 1, "stockfish_analysis": 1}
    ).sort("created_at", -1).limit(20).to_list(20)

    # Filter out analyses where Stockfish failed - only use accurate data
    valid_analyses = [a for a in recent_analyses if not a.get("stockfish_failed", False)]

    # Calculate accuracy trend (only from valid Stockfish analyses)
    accuracy_data = {"current": None, "previous": None, "trend": "stable"}
    if valid_analyses:
        # Get accuracy from stockfish_analysis if available, else top-level
        def get_accuracy(a):
            sf = a.get("stockfish_analysis", {})
            if sf and sf.get("accuracy"):
                return sf.get("accuracy")
            return a.get("accuracy", 0)

        recent_10 = [get_accuracy(a) for a in valid_analyses[:10] if get_accuracy(a) > 0]
        previous_10 = [get_accuracy(a) for a in valid_analyses[10:20] if get_accuracy(a) > 0]

        if recent_10:
            accuracy_data["current"] = round(sum(recent_10) / len(recent_10), 1)
        if previous_10:
            accuracy_data["previous"] = round(sum(previous_10) / len(previous_10), 1)

        if accuracy_data["current"] and accuracy_data["previous"]:
            diff = accuracy_data["current"] - accuracy_data["previous"]
            if diff > 2:
                accuracy_data["trend"] = "improving"
            elif diff < -2:
                accuracy_data["trend"] = "worsening"

    # Helper to count blunders from Stockfish data
    def get_blunders_count(a):
        sf = a.get("stockfish_analysis", {})
        evals = sf.get("move_evaluations", [])
        return sum(1 for m in evals if m.get("evaluation") == "blunder")

    # Calculate blunder trend (only from valid Stockfish analyses)
    blunders_data = {"avg_per_game": None, "total": 0, "trend": "stable"}
    if valid_analyses:
        recent_blunders = [get_blunders_count(a) for a in valid_analyses[:10]]
        previous_blunders = [get_blunders_count(a) for a in valid_analyses[10:20]]

        if recent_blunders:
            blunders_data["total"] = sum(recent_blunders)
            blunders_data["avg_per_game"] = round(sum(recent_blunders) / len(recent_blunders), 1)

        if recent_blunders and previous_blunders:
            recent_avg = sum(recent_blunders) / len(recent_blunders)
            prev_avg = sum(previous_blunders) / len(previous_blunders)
            if recent_avg < prev_avg - 0.3:
                blunders_data["trend"] = "improving"
            elif recent_avg > prev_avg + 0.3:
                blunders_data["trend"] = "worsening"

    # Track how many valid vs failed analyses
    valid_count = len(valid_analyses)
    len(recent_analyses) - valid_count

    # Get habits from profile
    profile = await db.player_profiles.find_one(
        {"user_id": user.user_id},
        {"_id": 0}
    )

    habits = []
    resolved_habits = []

    if profile:
        top_weaknesses = profile.get("top_weaknesses", [])
        for i, w in enumerate(top_weaknesses[:5]):
            habits.append({
                "name": w.get("subcategory", "").replace("_", " ").title(),
                "category": w.get("category", ""),
                "occurrences_recent": w.get("occurrences", 0),
                "trend": "stable",  # Could calculate from history
                "is_active": i == 0  # Only first one is active
            })

        # Get resolved weaknesses
        resolved = profile.get("resolved_weaknesses", [])
        for r in resolved[:5]:
            resolved_habits.append({
                "name": r.get("name", ""),
                "message": f"Checkpoint recorded: {r.get('name', '')}",
                "resolved_at": r.get("resolved_at")
            })

        # Also include habits resolved via PDR rotation
        rotated_habits = profile.get("resolved_habits", [])
        for r in rotated_habits:
            stats = r.get("final_stats", {})
            resolved_habits.append({
                "name": r.get("habit", "").replace("_", " ").title(),
                "message": f"Reflection checkpoint ({stats.get('correct_attempts', 0)}/{stats.get('total_attempts', 0)} correct)",
                "resolved_at": r.get("resolved_at")
            })

    # Get PDR reflection stats for habits
    from habit_rotation_service import get_all_habit_statuses
    habit_statuses = await get_all_habit_statuses(db, user.user_id)

    # Enrich habits with reflection stats
    for habit in habits:
        habit_name_lower = habit["name"].lower().replace(" ", "_")
        for status in habit_statuses:
            if status.get("habit", "").lower() == habit_name_lower:
                habit["reflection_stats"] = {
                    "correct": status.get("correct_attempts", 0),
                    "total": status.get("total_attempts", 0),
                    "consecutive": status.get("consecutive_correct", 0),
                    "status": status.get("status", "active")
                }
                break

    # Correlate rating to habit if possible
    if rating_data.get("change") and rating_data["change"] > 0 and habits:
        rating_data["habit_correlation"] = f"Reduced {habits[0]['name'].lower()} may have contributed."

    # Check for any failed analyses that need retry
    failed_analyses = await db.game_analyses.find(
        {"user_id": user.user_id, "stockfish_failed": True},
        {"_id": 0, "game_id": 1}
    ).to_list(10)

    failed_game_ids = [f["game_id"] for f in failed_analyses]

    return {
        "rating": rating_data,
        "accuracy": accuracy_data,
        "blunders": blunders_data,
        "habits": habits,
        "resolved_habits": resolved_habits,
        "failed_analyses": failed_game_ids,
        "failed_analysis_count": len(failed_game_ids),
        "valid_analysis_count": valid_count,
        "total_analysis_count": len(recent_analyses)
    }


@router.get("/progress/v2")
async def get_progress_v2(user: User = Depends(get_current_user)):
    """
    NEW Progress Page - Chess DNA Badges + Coach Assessment + Before/After Comparison

    Returns:
    - Coach's honest assessment (not just stats)
    - Rating reality (framed constructively)
    - 8 skill badges with trends
    - Proof from games
    - Memorable rules
    - Next 10 games plan
    - Before Coach vs After Coach comparison (stats AND patterns)
    """
    from coach_assessment_service import generate_full_progress_data
    from baseline_service import (
        get_or_create_baseline,
        get_baseline_patterns,
        calculate_current_stats,
        calculate_progress,
        calculate_pattern_snapshot,
        compare_patterns,
        MIN_GAMES_FOR_BASELINE
    )

    try:
        progress_data = await generate_full_progress_data(db, user.user_id)

        # Add Before/After Coach comparison
        all_analyses = await db.game_analyses.find(
            {"user_id": user.user_id},
            # PERF: drop the ~126KB decryption blobs (game-review only, unused here).
            {"decryption_v5_data": 0, "decryption_data": 0, "decryption_block": 0}
        ).sort("created_at", -1).to_list(200)

        all_games = await db.games.find(
            {"user_id": user.user_id}
        ).sort("imported_at", -1).to_list(200)

        # Get or create baseline (snapshot from when user started)
        baseline = await get_or_create_baseline(db, user.user_id, all_analyses, all_games)

        # Get baseline patterns (weaknesses, blunder context from first games)
        baseline_patterns = await get_baseline_patterns(db, user.user_id)

        # If baseline exists but patterns don't (legacy user), create patterns now
        if baseline and not baseline_patterns:
            baseline_analyses = sorted(all_analyses, key=lambda x: x.get('created_at', ''))[:MIN_GAMES_FOR_BASELINE]
            baseline_games = sorted(all_games, key=lambda x: x.get('imported_at', ''))[:MIN_GAMES_FOR_BASELINE]
            baseline_patterns = calculate_pattern_snapshot(baseline_analyses, baseline_games)

            # Save it for future use
            await db.users.update_one(
                {'user_id': user.user_id},
                {'$set': {'baseline_patterns': baseline_patterns}}
            )

        # Calculate current stats from recent 25 games
        recent_analyses = all_analyses[:25] if len(all_analyses) > 25 else all_analyses
        recent_games = all_games[:25] if len(all_games) > 25 else all_games
        current_stats = calculate_current_stats(recent_analyses, recent_games)

        # Calculate current patterns
        current_patterns = calculate_pattern_snapshot(recent_analyses, recent_games) if recent_analyses else None

        # Calculate progress (stats comparison)
        comparison = None
        if baseline and current_stats:
            comparison = calculate_progress(baseline, current_stats)

        # Calculate pattern comparison (weaknesses comparison)
        pattern_comparison = None
        if baseline_patterns and current_patterns:
            pattern_comparison = compare_patterns(baseline_patterns, current_patterns)

        # Add to response
        progress_data['coaching_comparison'] = {
            'has_baseline': baseline is not None,
            'games_until_baseline': max(0, MIN_GAMES_FOR_BASELINE - len(all_analyses)) if not baseline else 0,
            'baseline': baseline,
            'current': current_stats,
            'progress': comparison,
            # NEW: Pattern data for Before/After tabs
            'baseline_patterns': baseline_patterns,
            'current_patterns': current_patterns,
            'pattern_comparison': pattern_comparison
        }

        return progress_data
    except Exception as e:
        logger.error(f"Progress v2 error: {e}")
        raise HTTPException(status_code=500, detail="Failed to generate progress data")


@router.get("/badges")
async def get_chess_badges(user: User = Depends(get_current_user)):
    """Get just the badge scores for quick display"""
    from badge_service import calculate_all_badges, get_badge_history, calculate_badge_trends

    try:
        badges = await calculate_all_badges(db, user.user_id)
        history = await get_badge_history(db, user.user_id)
        trends = calculate_badge_trends(badges, history)

        # Add trends to badges
        for key in badges.get("badges", {}):
            badges["badges"][key]["trend"] = trends.get(key, "stable")

        return badges
    except Exception as e:
        logger.error(f"Badges error: {e}")
        raise HTTPException(status_code=500, detail="Failed to calculate badges")



@router.get("/badges/{badge_key}/details")
async def get_badge_details_endpoint(badge_key: str, user: User = Depends(get_current_user)):
    """
    Get detailed drill-down for a specific badge.

    Returns:
    - Badge score and insight
    - Last 5 relevant games with specific moves
    - Each move includes FEN for board display (fen_after shows position AFTER the move)
    - Badge-specific commentary adjusted for user's rating level
    """
    from badge_service import get_badge_details, BADGES

    if badge_key not in BADGES:
        raise HTTPException(status_code=400, detail=f"Unknown badge: {badge_key}")

    try:
        # Get user's rating for rating-appropriate explanations
        user_doc = await db.users.find_one({"user_id": user.user_id}, {"_id": 0, "rating": 1})
        user_rating = user_doc.get("rating", 1200) if user_doc else 1200

        details = await get_badge_details(db, user.user_id, badge_key, user_rating)
        return details
    except Exception as e:
        logger.error(f"Badge details error for {badge_key}: {e}")
        raise HTTPException(status_code=500, detail="Failed to get badge details")



# ==================== WEAKNESS/PATTERN ROUTES ====================

@router.get("/patterns")
async def get_patterns(user: User = Depends(get_current_user)):
    """Get all mistake patterns for the current user"""
    patterns = await db.mistake_patterns.find(
        {"user_id": user.user_id},
        {"_id": 0}
    ).sort("occurrences", -1).to_list(50)
    return patterns

# ==================== PLAYER PROFILE ROUTES ====================

@router.get("/profile")
async def get_player_profile(user: User = Depends(get_current_user)):
    """Get the player's coaching profile"""
    profile = await get_or_create_profile(db, user.user_id, user.name)
    return profile


@router.get("/motif-profile")
async def get_motif_profile(user: User = Depends(get_current_user)):
    """Two-sided tactical-motif profile card: patterns you find (strengths) vs patterns
    that catch you (weaknesses) — each weakness with a lesson + a motif-tagged drill link
    (own games first, then community). docs/motif_profile_scope.md"""
    from services.motif_profile_service import render_motif_card
    prof = await db.player_profiles.find_one(
        {"user_id": user.user_id}, {"_id": 0, "motif_profile": 1, "games_analyzed_count": 1}) or {}
    return render_motif_card(prof.get("motif_profile"), prof.get("games_analyzed_count") or 0)


@router.get("/motif-recognition")
async def get_motif_recognition(user: User = Depends(get_current_user)):
    """Per-opportunity OFFENSE recognition card: when a fork/pin/skewer WAS the engine's
    best move, how often did you play it? Headline rate = last 15 days; verdict + percentile
    = stable all-time sample vs the population. docs/motif_recognition_card_scope.md"""
    import os as _os
    if _os.environ.get("MOTIF_RECOGNITION_CARD", "true").lower() == "false":
        return {"recent_games": 0, "total_games": 0, "window_days": 15, "rows": []}
    from services.motif_profile_service import render_recognition_card
    prof = await db.player_profiles.find_one(
        {"user_id": user.user_id},
        {"_id": 0, "motif_recognition": 1, "motif_anticipation": 1}) or {}
    return render_recognition_card(prof.get("motif_recognition"),
                                   motif_anticipation=prof.get("motif_anticipation"))


MOTIF_DRILL_SIZE = 20


@router.get("/motif-drill/{motif}")
async def get_motif_drill(
    motif: str,
    mix: bool = False,
    user: User = Depends(get_current_user),
):
    """Serve only source-verified motif sequences from the user's own games.

    `mix=1` is the graded training page (/training/pattern/{motif}): own
    games, then proven community positions, then Lichess, never a solved
    puzzle, and no answer fields -- the server grades. Without it the payload
    is unchanged for the study page (/training/motif/{motif}), which shows the
    solution and replays the player's own blunder, so it takes own rows only.
    """
    from services.motif_profile_service import (
        count_unresolved_drills,
        get_drills,
        motif_drill_sequence_is_verified,
    )

    # ── GATE (2026-08-23) ────────────────────────────────────────────────
    # The legacy motif drill tells the user, verbatim:
    #     "This move avoids the {motif} your opponent creates."
    # That sentence is NOT proven by anything we serve. `solution` is the
    # ENGINE'S BEST MOVE, and measurement showed the engine's best move
    # sometimes ACCEPTS the motif because it is best overall -- 2 of 18
    # stratified fork positions. Legality was fixed in 25e0114c; legality is
    # not the same claim as avoidance.
    #
    # Gated until either (a) the pattern-learning flow replaces this surface,
    # or (b) every served row is automatically proven to avoid the named motif
    # and failing rows are dropped. See docs/pattern_learning_system_scope.md.
    #
    # Granular by motif so a proven one can be re-enabled alone. Default: all
    # gated. Set MOTIF_DRILL_ENABLED_MOTIFS="fork,pin" to allow specific ones.
    #
    # Gating server-side covers BOTH consumers -- this route and
    # PrescribedTraining's motif branch -- without a frontend rebuild.
    _enabled = {
        m.strip().lower()
        for m in os.environ.get("MOTIF_DRILL_ENABLED_MOTIFS", "").split(",")
        if m.strip()
    }
    from services.puzzle_extraction_service import verified_puzzle_admission_enforced
    enforced = verified_puzzle_admission_enforced()
    if not enforced and motif.lower() not in _enabled:
        return {
            "motif": motif,
            "count": 0,
            "unresolved_own_positions": 0,
            "drills": [],
            "gated": True,
            "gated_reason": (
                "This drill is paused. It claimed the engine's best move avoids "
                "the motif, which we have not verified for every position."
            ),
            "coaching_intro": None,
        }

    # Motif-specific coaching lessons
    MOTIF_LESSONS = {
        "pin": {
            "lesson": "Pinned Pieces",
            "what_to_look_for": "A pinned piece can't move without exposing a more valuable piece behind it.",
            "why_this_matters": "You walk into pins. Learn to spot pieces lined up on files and diagonals.",
        },
        "fork": {
            "lesson": "Forks (Double Attack)",
            "what_to_look_for": "One piece attacking two enemy pieces at once.",
            "why_this_matters": "You miss forks. Before each move, scan for one enemy piece hitting two of yours.",
        },
        "skewer": {
            "lesson": "Skewers",
            "what_to_look_for": "A valuable piece forced to move, exposing a weaker piece behind it.",
            "why_this_matters": "You walk into skewers. Learn to recognize when your pieces are vulnerable.",
        },
    }

    coaching = MOTIF_LESSONS.get(motif, MOTIF_LESSONS["pin"])

    prof = await db.player_profiles.find_one(
        {"user_id": user.user_id}, {"_id": 0, "motif_profile": 1}) or {}
    candidate_drills = get_drills(prof.get("motif_profile"), motif)
    unresolved = count_unresolved_drills(prof.get("motif_profile"), motif)
    drills = []
    source_counts = {"own": 0, "community": 0, "lichess": 0}
    if enforced:
        import chess
        from services.coaching_puzzle_service import CoachingPuzzleService
        from services.verified_puzzle_runtime import resolve_verified_puzzle

        # Own games first, then proven community positions, then Lichess.
        # Shares mirror /training/prescribed (own ~40%, community ~20%) and an
        # unused share cascades to the next source. A puzzle the player has
        # already solved is never served again, from any source.
        puzzle_service = CoachingPuzzleService(db)
        solved_ids = await puzzle_service._get_solved_ids(user.user_id) if mix else set()
        own_limit, community_limit = (8, 4) if mix else (MOTIF_DRILL_SIZE, 0)

        for candidate in candidate_drills:
            game_id = candidate.get("game_id")
            move_number = candidate.get("move_number")
            if candidate.get("provenance") != "exact" or not game_id or move_number is None:
                unresolved += 1
                continue
            puzzle_id = f"{game_id}_m{move_number}"
            if puzzle_id in solved_ids:
                continue
            resolved = await resolve_verified_puzzle(
                db,
                puzzle_id,
                user_id=user.user_id,
            )
            if not resolved:
                unresolved += 1
                continue
            try:
                candidate_board = chess.Board(str(candidate.get("position_fen") or ""))
                resolved_board = chess.Board(str(resolved.get("fen") or ""))
                if candidate_board.fen().split()[:4] != resolved_board.fen().split()[:4]:
                    unresolved += 1
                    continue
                solution = str(resolved.get("best_move_san") or "")
                if not solution and resolved.get("best_move_uci"):
                    solution = candidate_board.san(
                        chess.Move.from_uci(str(resolved["best_move_uci"]))
                    )
            except (TypeError, ValueError, AssertionError):
                unresolved += 1
                continue
            # The page grades with `puzzle_id || game_id`. Without the id it
            # was resolved under, it sent the bare game id, which never
            # resolves: every served drill 404'd on every move (2026-12-07,
            # 20 of 20 skewer drills for one account).
            verified = {
                **candidate,
                "puzzle_id": puzzle_id,
                "solution_san": solution,
                "source": "own_verified",
            }
            if not motif_drill_sequence_is_verified(
                    verified, motif, resolved.get("pv_after_played")):
                unresolved += 1
                continue
            drills.append(verified)
            if len(drills) >= own_limit:
                break
        source_counts["own"] = len(drills)

        def _board_fen(fen):
            try:
                return chess.Board(str(fen or "")).board_fen()
            except ValueError:
                return None

        served_boards = {b for b in (_board_fen(d.get("position_fen")) for d in drills) if b}
        community = [] if not mix else await puzzle_service.get_proven_motif_community_puzzles(
            user.user_id,
            motif,
            limit=community_limit + (own_limit - len(drills)),
            solved_ids=solved_ids,
            exclude_board_fens=served_boards,
        )
        drills.extend(community)
        source_counts["community"] = len(community)

        remaining = MOTIF_DRILL_SIZE - len(drills)
        if mix and remaining > 0:
            from services.rating_resolver import get_coaching_rating

            rating = await get_coaching_rating(db, user.user_id)
            lichess = await puzzle_service._get_lichess_puzzles(
                user_id=user.user_id,
                weakness_pattern=motif,
                rating_range=(max(600, rating - 200), rating + 200),
                limit=remaining,
                solved_ids=solved_ids,
            )
            served_boards |= {
                b for b in (_board_fen(d.get("position_fen")) for d in drills) if b
            }
            for puzzle in lichess:
                if _board_fen(puzzle.get("fen")) in served_boards:
                    continue
                drills.append({**puzzle, "position_fen": puzzle.get("fen"), "motif": motif})
                source_counts["lichess"] += 1
        if mix:
            from services.verified_puzzle_runtime import public_puzzle_payload

            drills = [public_puzzle_payload(d) for d in drills]
    else:
        drills = candidate_drills
        # Unsafe compatibility mode remains explicitly opt-in and is used only
        # for rollback. Community rows do not carry the defensive sequence, so
        # they are never mixed into the verified motif lesson.
        async for p in db.community_puzzles.find(
                {"motif": motif}, {"_id": 0, "fen": 1, "best_move_san": 1}).limit(20):
            if not p.get("fen") or not p.get("best_move_san"):
                continue
            drills.append({
                "position_fen": p.get("fen"),
                "solution_san": p.get("best_move_san"),
                "fen_after": None,
                "user_blunder_move": None,
                "opp_creates_motif": None,
                "game_id": None,
                "move_number": None,
                "source": "community_legacy",
            })

    return {
        "motif": motif,
        "count": len(drills),
        "unresolved_own_positions": unresolved,
        "sources": source_counts,
        "drills": drills,
        "gated": False,
        "coaching_intro": {
            "lesson": coaching["lesson"],
            "what_to_look_for": coaching["what_to_look_for"],
            "why_this_matters": coaching["why_this_matters"],
        }
    }


@router.post("/profile/recalculate")
async def recalculate_profile_stats(user: User = Depends(get_current_user)):
    """
    Recalculate player profile stats from all game analyses.
    Use this to fix stale/out-of-sync profile data.
    """
    from datetime import datetime, timezone

    user_id = user.user_id
    current_time = datetime.now(timezone.utc)

    # Get all game analyses for user
    analyses = await db.game_analyses.find(
        {"user_id": user_id},
        {"_id": 0, "game_id": 1, "stockfish_analysis": 1, "analyzed_at": 1}
    ).to_list(1000)

    if not analyses:
        return {"error": "No analyzed games found", "games_count": 0}

    # Calculate totals
    total_blunders = 0
    total_mistakes = 0
    total_best_moves = 0
    total_inaccuracies = 0

    weakness_counts = {}

    for analysis in analyses:
        sf = analysis.get("stockfish_analysis", {})
        total_blunders += sf.get("blunders", 0)
        total_mistakes += sf.get("mistakes", 0)
        total_best_moves += sf.get("best_moves", 0)
        total_inaccuracies += sf.get("inaccuracies", 0)

        # Extract weaknesses from move evaluations
        for m in sf.get("move_evaluations", []):
            eval_type = m.get("evaluation")
            cp_loss = m.get("cp_loss", 0)

            # Only count actual blunders as one-move blunders (not mistakes or inaccuracies)
            if eval_type == "blunder" and 150 <= cp_loss <= 600:
                key = "tactical:one_move_blunder"
                weakness_counts[key] = weakness_counts.get(key, 0) + 1
            elif eval_type == "blunder" and cp_loss > 600:
                key = "tactical:complex_tactical_miss"
                weakness_counts[key] = weakness_counts.get(key, 0) + 1

    # Build top weaknesses list
    top_weaknesses = []
    for key, count in sorted(weakness_counts.items(), key=lambda x: x[1], reverse=True)[:10]:
        category, subcategory = key.split(":")
        top_weaknesses.append({
            "category": category,
            "subcategory": subcategory,
            "occurrence_count": count,
            "last_occurrence": current_time.isoformat(),
            "decayed_score": round(count * 1.0, 2)
        })

    # Update profile
    await db.player_profiles.update_one(
        {"user_id": user_id},
        {"$set": {
            "games_analyzed_count": len(analyses),
            "total_blunders": total_blunders,
            "total_mistakes": total_mistakes,
            "total_best_moves": total_best_moves,
            "total_inaccuracies": total_inaccuracies,
            "top_weaknesses": top_weaknesses,
            "last_updated": current_time.isoformat(),
            "last_recalculated": current_time.isoformat()
        }}
    )

    return {
        "success": True,
        "games_analyzed": len(analyses),
        "total_blunders": total_blunders,
        "total_mistakes": total_mistakes,
        "total_best_moves": total_best_moves,
        "top_weaknesses": top_weaknesses[:3]
    }

@router.get("/profile/weaknesses")
async def get_ranked_weaknesses(user: User = Depends(get_current_user)):
    """Get player's top weaknesses with time decay applied"""
    profile = await db.player_profiles.find_one(
        {"user_id": user.user_id},
        {"_id": 0}
    )

    if not profile:
        return {"top_weaknesses": [], "message": "No profile found. Analyze some games first."}

    return {
        "top_weaknesses": profile.get("top_weaknesses", [])[:5],
        "improvement_trend": profile.get("improvement_trend", "stuck"),
        "games_analyzed": profile.get("games_analyzed_count", 0)
    }

@router.get("/profile/strengths")
async def get_player_strengths(user: User = Depends(get_current_user)):
    """Get player's identified strengths"""
    profile = await db.player_profiles.find_one(
        {"user_id": user.user_id},
        {"_id": 0}
    )

    if not profile:
        return {"strengths": [], "message": "No profile found. Analyze some games first."}

    return {
        "strengths": profile.get("strengths", []),
        "estimated_level": profile.get("estimated_level", "intermediate"),
        "estimated_elo": profile.get("estimated_elo", 1200)
    }

@router.get("/profile/strength-profile")
async def get_strength_profile(user: User = Depends(get_current_user)):
    """
    Get comprehensive strength profile — what the user is GOOD at.

    Returns per-domain scores (0-100):
    - tactical_vision: brilliant moves, sacrifices, tactical accuracy
    - calculation_depth: deep calculation, defense under pressure
    - positional_sense: quiet position accuracy, middlegame quality
    - endgame_technique: endgame accuracy
    - opening_knowledge: opening accuracy
    - pressure_handling: performance when winning/losing/equal

    Each domain includes a score, estimated rating, and evidence.
    """
    from services.strength_profile_service import build_strength_profile_for_user

    profile = await build_strength_profile_for_user(db, user.user_id, max_games=30)

    return profile


@router.patch("/profile/preferences")
async def update_coaching_preferences(
    req: UpdateCoachingPreferencesRequest,
    user: User = Depends(get_current_user)
):
    """Update coaching preferences (user override)"""
    update_data = {"last_updated": datetime.now(timezone.utc).isoformat()}

    if req.learning_style:
        if req.learning_style not in [LearningStyle.CONCISE.value, LearningStyle.DETAILED.value]:
            raise HTTPException(status_code=400, detail="Invalid learning_style. Use 'concise' or 'detailed'")
        update_data["learning_style"] = req.learning_style

    if req.coaching_tone:
        if req.coaching_tone not in [CoachingTone.FIRM.value, CoachingTone.ENCOURAGING.value, CoachingTone.BALANCED.value]:
            raise HTTPException(status_code=400, detail="Invalid coaching_tone. Use 'firm', 'encouraging', or 'balanced'")
        update_data["coaching_tone"] = req.coaching_tone

    await db.player_profiles.update_one(
        {"user_id": user.user_id},
        {"$set": update_data}
    )

    return {"message": "Preferences updated", "updated": update_data}

@router.get("/weakness-categories")
async def get_weakness_categories():
    """Get all predefined weakness categories"""
    return {"categories": WEAKNESS_CATEGORIES}

@router.post("/profile/challenge-result")
async def record_challenge_result_endpoint(
    req: RecordChallengeResultRequest,
    user: User = Depends(get_current_user)
):
    """Retired: browser-asserted success may not mutate weakness state."""
    raise HTTPException(
        status_code=410,
        detail=(
            "This legacy challenge recorder is retired. Submit the puzzle ID "
            "and played move to /api/training/puzzle-attempt instead."
        ),
    )


# ==================== LOSS STREAK + BLIND SPOTS + RECOMMENDATIONS ====================


@router.get("/loss-streak-status")
async def get_loss_streak_status(user: User = Depends(get_current_user)):
    """
    Check if user is on a losing streak and should be shown the Plateau Breaker.

    Trigger conditions:
    - 3+ consecutive losses

    Returns:
    - show_plateau_breaker: bool
    - consecutive_losses: int
    - last_games: summary of recent results
    """
    try:
        # Get last 10 games sorted by date (most recent first)
        games = await db.games.find(
            {"user_id": user.user_id},
            {"_id": 0, "game_id": 1, "result": 1, "user_color": 1, "played_at": 1}
        ).sort("played_at", -1).to_list(10)

        if not games:
            return {
                "show_plateau_breaker": False,
                "consecutive_losses": 0,
                "message": "No games found",
                "last_games": []
            }

        # Count consecutive losses from most recent
        consecutive_losses = 0
        last_games_summary = []

        for game in games:
            result = game.get("result", "")
            user_color = game.get("user_color", "white")

            # Determine if user won, lost, or drew
            is_white_win = result == "1-0"
            is_black_win = result == "0-1"

            user_won = (user_color == "white" and is_white_win) or (user_color == "black" and is_black_win)
            user_lost = (user_color == "white" and is_black_win) or (user_color == "black" and is_white_win)

            game_summary = {
                "game_id": game.get("game_id"),
                "result": "win" if user_won else "loss" if user_lost else "draw"
            }
            last_games_summary.append(game_summary)

            # Count streak (only consecutive losses from the start)
            if len(last_games_summary) <= 5:  # Only check last 5 for streak
                if user_lost and consecutive_losses == len(last_games_summary) - 1:
                    consecutive_losses += 1
                elif not user_lost and consecutive_losses == len(last_games_summary) - 1:
                    # Streak broken - stop counting
                    pass

        # Trigger Plateau Breaker after 3+ consecutive losses
        show_plateau_breaker = consecutive_losses >= 3

        # Build message
        if consecutive_losses >= 3:
            message = f"You've lost {consecutive_losses} games in a row. Time to identify what's going wrong."
        elif consecutive_losses == 2:
            message = "Two losses in a row. One more and we need to talk."
        elif consecutive_losses == 1:
            message = "Shake off that last loss."
        else:
            message = "You're doing fine. Keep playing!"

        return {
            "show_plateau_breaker": show_plateau_breaker,
            "consecutive_losses": consecutive_losses,
            "message": message,
            "last_games": last_games_summary[:5]
        }

    except Exception as e:
        logger.error(f"Loss streak check failed: {e}")
        return {
            "show_plateau_breaker": False,
            "consecutive_losses": 0,
            "message": "Could not check loss streak",
            "last_games": []
        }


@router.get("/blind-spots")
async def get_blind_spots(user: User = Depends(get_current_user)):
    """
    Get user's blind spots - recurring turning point patterns across games.

    Returns categorized patterns that cost the user games, for home page display.
    """

    # Get recent game analyses with turning points
    analyses = await db.game_analyses.find(
        {"user_id": user.user_id},
        {"_id": 0, "game_id": 1, "turning_point": 1, "stockfish_analysis": 1}
    ).sort("analyzed_at", -1).to_list(20)

    if not analyses:
        return {
            "blind_spots": [],
            "total_games_analyzed": 0,
            "games_with_turning_points": 0
        }

    # Count turning point categories
    category_counts = {}
    games_with_tp = 0

    for analysis in analyses:
        tp = analysis.get("turning_point")
        if not tp:
            continue

        games_with_tp += 1
        category = tp.get("category", "unknown")
        category_label = tp.get("category_label", category.replace("_", " ").title())
        pattern_name = tp.get("pattern_name", "")

        if category not in category_counts:
            category_counts[category] = {
                "count": 0,
                "label": category_label,
                "patterns": [],
                "game_ids": []
            }

        category_counts[category]["count"] += 1
        category_counts[category]["game_ids"].append(analysis.get("game_id"))

        if pattern_name and pattern_name not in category_counts[category]["patterns"]:
            category_counts[category]["patterns"].append(pattern_name)

    # Sort by count and build response
    sorted_categories = sorted(
        category_counts.items(),
        key=lambda x: x[1]["count"],
        reverse=True
    )

    # Training focus mapping
    training_focus_map = {
        "tactical_blindness": "tactics",
        "threat_ignorance": "threat_awareness",
        "positional_mistake": "positional",
        "calculation_error": "calculation",
        "piece_coordination": "piece_coordination",
        "king_safety": "king_safety",
        "one_move_blunder": "blunder_check"
    }

    blind_spots = []
    for category, data in sorted_categories[:5]:  # Top 5 blind spots
        # Generate description based on patterns
        patterns_str = ", ".join(data["patterns"][:3]) if data["patterns"] else "various patterns"

        blind_spots.append({
            "category": category,
            "label": data["label"],
            "count": data["count"],
            "total_games": len(analyses),
            "percentage": round(data["count"] / len(analyses) * 100),
            "patterns": data["patterns"][:3],
            "description": f"Lost {data['count']} games to {patterns_str.lower()}",
            "training_focus": training_focus_map.get(category, "general"),
            "severity": "high" if data["count"] >= 3 else "medium" if data["count"] >= 2 else "low"
        })

    return {
        "blind_spots": blind_spots,
        "total_games_analyzed": len(analyses),
        "games_with_turning_points": games_with_tp
    }


@router.get("/training-recommendations")
async def get_training_recommendations(user: User = Depends(get_current_user)):
    """Get AI-generated training recommendations based on weaknesses"""

    patterns = await db.mistake_patterns.find(
        {"user_id": user.user_id},
        {"_id": 0}
    ).sort("occurrences", -1).to_list(10)

    if not patterns:
        return {
            "recommendations": [
                {
                    "title": "Import Your Games",
                    "description": "Start by importing games from Chess.com or Lichess to get personalized recommendations.",
                    "priority": "high"
                }
            ]
        }

    patterns_text = "\n".join([
        f"- {p['subcategory']} ({p['category']}): {p['occurrences']} occurrences - {p['description']}"
        for p in patterns
    ])

    system_message = """You are a chess coach creating a personalized training plan.
Based on the player's mistake patterns, suggest 3-5 specific training exercises.
Be specific and actionable. Respond in JSON format:
{
    "recommendations": [
        {"title": "...", "description": "...", "priority": "high/medium/low", "estimated_time": "15 mins"}
    ]
}"""

    try:
        response = await call_llm_fn(
            system_message=system_message,
            user_message=f"Create training recommendations for a player with these weakness patterns:\n{patterns_text}",
            model="gpt-4o-mini"
        )

        response_clean = response.strip()
        if response_clean.startswith("```json"):
            response_clean = response_clean[7:]
        if response_clean.startswith("```"):
            response_clean = response_clean[3:]
        if response_clean.endswith("```"):
            response_clean = response_clean[:-3]

        return json.loads(response_clean)

    except Exception as e:
        logger.error(f"Recommendation error: {e}")
        return {
            "recommendations": [
                {
                    "title": "Practice Tactical Puzzles",
                    "description": "Based on your patterns, focus on tactical awareness exercises.",
                    "priority": "high"
                }
            ]
        }

# ==================== RATING & TRAINING ENDPOINTS ====================

@router.get("/rating/trajectory")
async def get_rating_trajectory(user: User = Depends(get_current_user)):
    """
    Get rating prediction and trajectory for the user.
    Includes platform ratings, projected ratings, and time to milestones.
    """
    # Get user data
    user_doc = await db.users.find_one({"user_id": user.user_id}, {"_id": 0})
    chess_com_username = user_doc.get("chess_com_username")
    lichess_username = user_doc.get("lichess_username")

    # Fetch platform ratings
    platform_ratings = await fetch_platform_ratings(chess_com_username, lichess_username)

    # Get current best rating
    current_rating = DEFAULT_RATING  # Default
    rating_source = "estimated"

    if platform_ratings.get('chess_com', {}).get('rapid'):
        current_rating = platform_ratings['chess_com']['rapid']
        rating_source = "chess_com_rapid"
    elif platform_ratings.get('lichess', {}).get('rapid'):
        current_rating = platform_ratings['lichess']['rapid']
        rating_source = "lichess_rapid"
    elif platform_ratings.get('chess_com', {}).get('blitz'):
        current_rating = platform_ratings['chess_com']['blitz']
        rating_source = "chess_com_blitz"
    elif platform_ratings.get('lichess', {}).get('blitz'):
        current_rating = platform_ratings['lichess']['blitz']
        rating_source = "lichess_blitz"

    # Get game analyses for improvement velocity
    analyses = await db.game_analyses.find(
        {"user_id": user.user_id},
        {"_id": 0, "blunders": 1, "mistakes": 1, "best_moves": 1, "analyzed_at": 1}
    ).to_list(50)

    # Calculate improvement velocity
    velocity = calculate_improvement_velocity(analyses)

    # Get weaknesses
    profile = await db.player_profiles.find_one(
        {"user_id": user.user_id},
        {"_id": 0, "top_weaknesses": 1, "estimated_elo": 1}
    )
    weaknesses = profile.get("top_weaknesses", []) if profile else []

    # If we don't have platform rating, use profile estimate
    if rating_source == "estimated" and profile:
        current_rating = profile.get("estimated_elo", 1200)

    # Generate trajectory prediction
    trajectory = predict_rating_trajectory(current_rating, velocity, weaknesses)

    return {
        "platform_ratings": platform_ratings,
        "current_rating": current_rating,
        "rating_source": rating_source,
        "improvement_velocity": velocity,
        "trajectory": trajectory,
        "linked_accounts": {
            "chess_com": chess_com_username,
            "lichess": lichess_username
        }
    }

@router.get("/training/time-management")
async def get_time_management_analysis(user: User = Depends(get_current_user)):
    """
    Analyze time management patterns from recent games.
    Shows clock usage, time trouble patterns, and recommendations.
    """
    # Get recent games with PGN
    games = await db.games.find(
        {"user_id": user.user_id},
        {"_id": 0, "pgn": 1, "user_color": 1, "time_control": 1, "result": 1}
    ).sort("imported_at", -1).to_list(30)

    if not games:
        return {
            "has_data": False,
            "message": "Import some games first to analyze your time management."
        }

    # Analyze time usage
    analysis = analyze_time_usage(games, user.user_id)

    return analysis

@router.get("/training/fast-thinking")
async def get_fast_thinking_analysis(user: User = Depends(get_current_user)):
    """
    Get analysis of calculation speed and pattern recognition.
    Includes tips for thinking faster and spotting tactics.
    """
    # Get analyses with move-by-move data
    analyses = await db.game_analyses.find(
        {"user_id": user.user_id},
        {"_id": 0, "move_by_move": 1, "analyzed_at": 1}
    ).sort("analyzed_at", -1).to_list(20)

    # Generate calculation analysis
    calc_analysis = generate_calculation_analysis(analyses)

    # Get weaknesses for targeted tips
    profile = await db.player_profiles.find_one(
        {"user_id": user.user_id},
        {"_id": 0, "top_weaknesses": 1}
    )
    weaknesses = profile.get("top_weaknesses", []) if profile else []

    # Add weakness-specific tips
    if weaknesses and calc_analysis.get("has_data"):
        top_weakness = weaknesses[0].get('subcategory', '')
        calc_analysis["focus_weakness"] = top_weakness
        calc_analysis["weakness_tip"] = f"Focus on spotting {top_weakness.replace('_', ' ')} patterns faster"

    return calc_analysis


@router.get("/training/puzzles")
async def get_training_puzzles(
    limit: int = 10,
    user: User = Depends(get_current_user)
):
    """
    Get personalized puzzles from user's own mistakes.
    """
    from interactive_training_service import get_user_puzzles

    candidates = await get_user_puzzles(db, user.user_id, limit * 3)
    from services.verified_puzzle_runtime import (
        public_puzzle_payload,
        resolve_verified_puzzle,
    )
    puzzles = []
    for candidate in candidates:
        puzzle_id = f"{candidate.get('game_id')}_m{candidate.get('move_number')}"
        resolved = await resolve_verified_puzzle(db, puzzle_id, user_id=user.user_id)
        if not resolved:
            continue
        puzzles.append(public_puzzle_payload({
            **resolved,
            "puzzle_id": puzzle_id,
            "context": candidate.get("principle") or candidate.get("critical_detail"),
        }))
        if len(puzzles) >= limit:
            break

    return {
        "puzzles": puzzles,
        "total": len(puzzles),
        "source": "your_games"
    }

@router.post("/training/puzzles/{puzzle_index}/solve")
async def submit_puzzle_solution(
    puzzle_index: int,
    puzzle_id: str,
    played_uci: str,
    time_taken_seconds: int = 0,
    submission_id: Optional[str] = None,
    user: User = Depends(get_current_user)
):
    """
    Submit a puzzle solution and track progress.
    """
    from services.verified_puzzle_attempt_service import record_verified_puzzle_attempt
    from services.verified_puzzle_runtime import resolve_verified_puzzle
    puzzle = await resolve_verified_puzzle(db, puzzle_id, user_id=user.user_id)
    if not puzzle:
        raise HTTPException(status_code=404, detail="Verified puzzle not found")
    grade = await record_verified_puzzle_attempt(
        db,
        user_id=user.user_id,
        puzzle_id=puzzle_id,
        puzzle=puzzle,
        played_uci=played_uci,
        time_taken_ms=max(0, time_taken_seconds) * 1000,
        attempt_context="legacy_player_training",
        submission_id=submission_id,
    )
    if grade.get("quality") == "invalid":
        raise HTTPException(status_code=400, detail=grade.get("feedback"))
    return grade


# ==================== PROGRESS PLAYER PROFILE ====================


@router.get("/progress/player-profile")
async def get_player_profile_endpoint(user: User = Depends(get_current_user)):
    """Get player's coaching narrative profile."""
    from services.player_profile_service import get_player_profile
    profile = await get_player_profile(db, user.user_id)
    return profile


# ==================== PROGRESS EVOLUTION + KNOWLEDGE BASE ====================



@router.get("/progress/improvement-proof")
async def get_improvement_proof(user: User = Depends(get_current_user)):
    """
    Proof of Improvement — visual, emotional evidence the player is getting better.
    One primary pattern. Before/after board positions. Streaks.

    2026-07-14 (+training_causal): the old before/after matched ANY clean
    same-phase move — a coincidence, not proof. training_causal is the honest
    join: for each prescription the user actually TRAINED, the per-game gap
    rate before training vs after (same single-source math the auto-close
    uses), i.e. "since training piece safety: 2.1 → 0.7 per game (4 games)".
    """
    from services.improvement_proof_engine import compute_improvement_proof
    proof = await compute_improvement_proof(db, user.user_id)

    try:
        from services.prescription_tracking_service import compute_prescription_progress
        causal = {}
        # Most-recent-first: a gap can be prescribed more than once (trained,
        # completed, then re-prescribed after it recurred), and each
        # prescription independently qualifies once it has 3+ baseline and
        # current games. Without dedup that renders the same pattern as two
        # identical "proof" cards. Keep only the most recent evidence per gap.
        async for pres in db.user_coaching_prescriptions.find(
            {"user_id": user.user_id, "status": {"$in": ["active", "completed"]},
             "started_at": {"$ne": None}}, {"_id": 0}
        ).sort("started_at", -1):
            prog = await compute_prescription_progress(db, pres)
            gap = prog["cognitive_gap"]
            if gap in causal:
                continue
            if prog["baseline_games"] >= 3 and prog["current_games"] >= 3 and prog["baseline_avg"] > 0:
                causal[gap] = {
                    "cognitive_gap": gap,
                    "label": gap.replace("_", " ").title(),
                    "status": pres.get("status"),
                    "baseline_per_game": prog["baseline_avg"],
                    "current_per_game": prog["current_avg"],
                    "improvement_pct": int(round(prog["improvement"] * 100)),
                    "games_measured": prog["current_games"],
                }
        proof["training_causal"] = sorted(
            causal.values(), key=lambda c: -c["improvement_pct"])
    except Exception as causal_err:
        logger.warning(f"training_causal enrich failed (non-fatal): {causal_err}")
        proof["training_causal"] = []

    return proof


@router.get("/progress/narrative")
async def get_progress_narrative(user: User = Depends(get_current_user)):
    """
    Human-readable player profile narrative.
    No scores, no percentages — stories from their actual data.
    """
    user_id = user.user_id
    sections = {}

    # ─── 1. WHO YOU ARE (style + identity) ───
    try:
        identity = await db.player_identities.find_one(
            {"user_id": user_id},
            {"_id": 0, "style_profile": 1, "blunder_taxonomy": 1,
             "games_analyzed": 1, "total_wins": 1, "total_losses": 1, "total_draws": 1}
        )
        if identity:
            style = identity.get("style_profile", {})
            primary = style.get("primary_style", "").replace("_", " ")
            games = identity.get("games_analyzed", 0)
            wins = identity.get("total_wins", 0)
            losses = identity.get("total_losses", 0)
            win_pct = round(wins / games * 100) if games > 0 else 0

            # Build style description
            tactical = style.get("tactical_tendency", 0)
            aggressive = style.get("aggressive_tendency", 0)
            if tactical > 60 and aggressive > 60:
                style_text = "You're an aggressive player who loves tactical battles. You look for sharp positions and fight for the initiative."
            elif tactical > 60:
                style_text = "You have a good eye for tactics. You spot combinations and aren't afraid to sacrifice material when it works."
            elif aggressive > 60:
                style_text = "You play actively and push for the attack. You prefer open positions where your pieces can be aggressive."
            elif style.get("positional_tendency", 0) > 60:
                style_text = "You're a solid, positional player. You build advantages slowly and prefer structure over chaos."
            else:
                style_text = "You have a balanced style — sometimes tactical, sometimes positional. You adapt to what the position needs."

            record_text = f"Across {games} games, you've won {win_pct}% ({wins} wins, {losses} losses)."
            sections["who_you_are"] = {
                "style": style_text,
                "record": record_text,
            }
    except Exception:
        pass

    # ─── 2. WHAT YOU DO WELL (strengths) ───
    try:
        strength_doc = await db.player_strength_profiles.find_one(
            {"user_id": user_id},
            {"_id": 0, "domains": 1, "strongest": 1}
        )
        memory = await db.coach_memory.find_one(
            {"user_id": user_id},
            {"_id": 0, "strengths": 1, "avg_accuracy": 1}
        )

        strengths = []
        if strength_doc:
            strongest = strength_doc.get("strongest")
            domains = strength_doc.get("domains", {})
            if strongest and strongest in domains:
                score = domains[strongest].get("score", 0) if isinstance(domains[strongest], dict) else 0
                name = strongest.replace("_", " ")
                if score >= 70:
                    strengths.append(f"Your {name} is strong — this is consistently one of your best areas.")
                elif score >= 50:
                    strengths.append(f"Your {name} is developing well.")

        # Check thinking habits for strengths
        thinking_docs = await db.thinking_scores.find(
            {"user_id": user_id}, {"_id": 0, "habit_scores": 1}
        ).sort("calculated_at", -1).limit(10).to_list(10)

        if thinking_docs:
            habit_avgs = {}
            for habit in ["threat_awareness", "tactical_vision", "king_safety", "patience"]:
                scores = []
                for doc in thinking_docs:
                    hs = doc.get("habit_scores", {}).get(habit)
                    if isinstance(hs, dict):
                        scores.append(hs.get("score", 0))
                    elif isinstance(hs, (int, float)):
                        scores.append(hs)
                if scores:
                    habit_avgs[habit] = sum(scores) / len(scores)

            HABIT_NAMES = {
                "threat_awareness": "seeing what your opponent is threatening",
                "tactical_vision": "spotting tactics and combinations",
                "king_safety": "keeping your king safe",
                "patience": "taking your time on critical moves",
            }
            for habit, avg in sorted(habit_avgs.items(), key=lambda x: -x[1]):
                if avg >= 80 and len(strengths) < 3:
                    strengths.append(f"You're good at {HABIT_NAMES.get(habit, habit.replace('_', ' '))}.")

        if not strengths:
            strengths.append("Keep playing — your strengths will become clear with more games.")

        sections["strengths"] = strengths
    except Exception:
        sections["strengths"] = []

    # ─── 3. WHAT COSTS YOU GAMES (weaknesses — from real data) ───
    try:
        problems = await db.problem_lifecycle.find(
            {"user_id": user_id, "state": "active"},
            # updated_at + last_seen included so the recency stamp at
            # the bottom of this block has source data to work with.
            # Without these in the projection, days_since_last_seen
            # always read None on the response (Mohit caught this
            # one — recency labels never reached the UI).
            {"_id": 0, "category": 1, "count": 1, "anger": 1,
             "updated_at": 1, "last_seen": 1}
        ).sort("count", -1).to_list(5)

        # Also check thinking habits for weak areas
        weaknesses = []
        PROBLEM_DESCRIPTIONS = {
            "one_move_blunder": "You leave pieces undefended. This is the #1 thing costing you games.",
            "tactical_miss": "You miss tactics — forks, pins, skewers that win material.",
            "calculation_error": "In sharp positions, you don't calculate deep enough. You see 1 move ahead but miss what happens after.",
            "piece_safety": "You move pieces to squares where they can be captured for free.",
            "king_safety": "Your king gets into trouble — either you don't castle or your pawn shield gets weakened.",
            "threw_winning": "You get good positions but then throw them away. Conversion is the issue.",
            "opening_disaster": "Your games sometimes go wrong in the first 10 moves. Opening preparation would help.",
            "time_collapse": "You run out of time and blunder in the last few moves.",
            "positional": "You make positional mistakes — bad piece placement, weak pawns, passive positions.",
            "endgame_collapse": "Your endgames need work. You struggle to convert advantages.",
            "ignore_threat": "You don't always check what your opponent is threatening before moving.",
            # Mohit 2026-05-30: descriptions for cognitive_gap-derived
            # weaknesses (see Source-2 aggregation block below). These
            # categories ride in from move_evaluations and don't have
            # problem_lifecycle entries today.
            "missed_tactic": "You miss tactics — forks, pins, skewers that win material.",
            "tactical_oversight": "You see one move ahead but miss what comes after — opponent's reply turns the position.",
            "piece_activity": "Your pieces sit on passive squares. They're not contributing to the plan.",
            "opening_knowledge": "Early-game moves wander off-book. The position drifts before you've finished developing.",
            "pawn_structure": "Pawn-break choices hurt you — weak squares, isolated or doubled pawns from the trade.",
            "endgame_technique": "The endgame technique slips. Positions you should hold or convert escape.",
            "calculation_depth": "When the position gets sharp, your calculation breaks down before the line resolves.",
        }

        # Mohit 2026-05-29: the narrative used to carry only category +
        # description, leaving the Progress page with nothing to fall
        # back on when improvement_proof had no reduction% for the
        # bucket. Result: a weakness with 13 recent occurrences read
        # "no signal yet" in the decay column — a contradiction. Stamp
        # count + days_since_last_seen so the frontend can show a real
        # activity / recency label instead of empty signal.
        from datetime import datetime as _dt, timezone as _tz
        _now = _dt.now(_tz.utc)
        for p in problems[:3]:
            cat = p.get("category", "")
            count = p.get("count", 0)
            anger = p.get("anger", "first_time")
            updated_at = p.get("updated_at")
            days_since_last_seen = None
            _ua_dt = None  # kept for the clean-streak query below
            if updated_at:
                try:
                    if isinstance(updated_at, str):
                        _ua = _dt.fromisoformat(updated_at.replace("Z", "+00:00"))
                    else:
                        _ua = updated_at if updated_at.tzinfo else updated_at.replace(tzinfo=_tz.utc)
                    _ua_dt = _ua
                    days_since_last_seen = max((_now - _ua).days, 0)
                except Exception:
                    days_since_last_seen = None

            # Mohit 2026-05-29: per-pattern clean-game streak. Frontend
            # used to hardcode tracked-row streaks to 0, which read as
            # "you've never had a clean game of this pattern" even when
            # the row said "quiet · 24d since last." Count analyzed
            # games imported AFTER updated_at — each represents a game
            # the user played without this pattern firing. Cap at 5 (the
            # graduation target). Falls back to 0 when we have no
            # last-seen timestamp.
            clean_games_since = 0
            if _ua_dt is not None:
                try:
                    # imported_at is stored as ISO string in this collection.
                    _ua_str = _ua_dt.isoformat()
                    clean_count = await db.games.count_documents({
                        "user_id": user_id,
                        "is_analyzed": True,
                        "imported_at": {"$gt": _ua_str},
                    })
                    clean_games_since = min(clean_count, 5)
                except Exception:
                    clean_games_since = 0

            desc = PROBLEM_DESCRIPTIONS.get(cat, f"Your {cat.replace('_', ' ')} needs improvement.")

            if anger == "chronic":
                desc += f" This has come up {count} times — it's a persistent pattern."
            elif anger == "returned":
                desc += " This problem came back after improving for a while."
            elif count >= 5:
                desc += f" It's happened {count} times in recent games."

            weaknesses.append({
                "category": cat,
                "description": desc,
                "count": count,
                "days_since_last_seen": days_since_last_seen,
                "clean_games_since": clean_games_since,
                "anger": anger,
            })

        # Mohit 2026-05-30: supplement with move-level cognitive_gap
        # aggregation. The audit on his data showed problem_lifecycle
        # had 3 categories (43+13+9 occurrences), but move_evaluations
        # had piece_safety=522 / king_safety=311 / piece_activity=196 /
        # missed_tactic=157 sitting unused. We aggregate the gap
        # column from the last 50 analyzed games and surface any gap
        # NOT already in problem_lifecycle. Active card stays on
        # problem_lifecycle (the curated coaching focus); gap entries
        # join the tracked list ranked by occurrence count.
        try:
            GAP_LOOKBACK_GAMES = 50
            GAP_MIN_COUNT = 10  # below this, not worth surfacing
            existing_categories = {w["category"] for w in weaknesses}
            recent_games = await db.games.find(
                {"user_id": user_id, "is_analyzed": True},
                {"_id": 0, "game_id": 1, "imported_at": 1}
            ).sort("imported_at", -1).to_list(GAP_LOOKBACK_GAMES)
            gid_imported = {g["game_id"]: g.get("imported_at") for g in recent_games}

            # Perf (2026-06-22): this used to do one find_one PER game (50
            # sequential round-trips → ~27s on /progress, the page's bottleneck).
            # Batch into a SINGLE $in query, then iterate recent_games in their
            # original newest-first order (preserves the most-recent-occurrence
            # stamp below) by looking each analysis up from the batch.
            _gids = [g["game_id"] for g in recent_games]
            _analyses = await db.game_analyses.find(
                {"game_id": {"$in": _gids}},
                {"_id": 0, "game_id": 1,
                 "stockfish_analysis.move_evaluations.cognitive_gap": 1,
                 "stockfish_analysis.move_evaluations.cp_loss": 1}
            ).to_list(len(_gids))
            _ana_by_gid = {a.get("game_id"): a for a in _analyses}

            gap_data: Dict[str, Dict] = {}
            for g in recent_games:
                gid = g["game_id"]
                ga = _ana_by_gid.get(gid)
                if not ga: continue
                for ev in (ga.get("stockfish_analysis") or {}).get("move_evaluations") or []:
                    gap = ev.get("cognitive_gap")
                    cp = ev.get("cp_loss", 0) or 0
                    if not gap or cp < 100: continue
                    if gap not in gap_data:
                        gap_data[gap] = {
                            "count": 0, "severe": 0,
                            "last_imported_at": gid_imported.get(gid),
                        }
                    gap_data[gap]["count"] += 1
                    if cp >= 300:
                        gap_data[gap]["severe"] += 1
                    # Games are iterated newest-first; first hit IS
                    # the most recent occurrence, so don't overwrite.
                    if gap_data[gap].get("last_imported_at") is None:
                        gap_data[gap]["last_imported_at"] = gid_imported.get(gid)

            # Sort gap entries by count desc, take top 5 to consider.
            ranked_gaps = sorted(
                gap_data.items(),
                key=lambda kv: kv[1]["count"],
                reverse=True,
            )

            # Mohit 2026-07-23: the active card (weaknesses[0], from
            # problem_lifecycle) only refreshes when Lab is visited
            # (services/problem_lifecycle.py's writer lives in Lab's
            # coaching build). Progress reads it independently, so it can
            # show a superseded problem as the headline while this fresh
            # 50-game gap aggregation already knows better. Promote the
            # fresh top gap to the front ONLY when it unambiguously
            # dominates (>=3x the primary's own fresh count) — anything
            # softer than that stays exactly as it was (append-only,
            # per the 2026-05-30 supplement above).
            if weaknesses and ranked_gaps:
                primary_cat = weaknesses[0]["category"]
                primary_fresh_count = gap_data.get(primary_cat, {}).get("count", 0)
                top_fresh_cat, top_fresh_data = ranked_gaps[0]
                if (top_fresh_cat != primary_cat
                        and top_fresh_data["count"] >= GAP_MIN_COUNT
                        and top_fresh_data["count"] >= max(primary_fresh_count, 1) * 3):
                    promoted_desc = PROBLEM_DESCRIPTIONS.get(
                        top_fresh_cat, f"Your {top_fresh_cat.replace('_', ' ')} drops the score.",
                    )
                    promoted_desc += f" It's happened {top_fresh_data['count']} times in recent games."
                    weaknesses.insert(0, {
                        "category": top_fresh_cat,
                        "description": promoted_desc,
                        "count": top_fresh_data["count"],
                        "days_since_last_seen": 0,
                        "clean_games_since": 0,
                        "anger": "recurring",
                        "source": "cognitive_gap",
                    })
                    existing_categories.add(top_fresh_cat)
                    logger.info(
                        f"[narrative] promoted stale-card override: {top_fresh_cat} "
                        f"({top_fresh_data['count']}) over {primary_cat} ({primary_fresh_count}) "
                        f"for {user_id}"
                    )

            for gap_cat, d in ranked_gaps:
                if gap_cat in existing_categories:
                    continue
                if d["count"] < GAP_MIN_COUNT:
                    continue

                days = None
                _imp = d.get("last_imported_at")
                if _imp:
                    try:
                        if isinstance(_imp, str):
                            _ua = _dt.fromisoformat(_imp.replace("Z", "+00:00"))
                        else:
                            _ua = _imp if _imp.tzinfo else _imp.replace(tzinfo=_tz.utc)
                        days = max((_now - _ua).days, 0)
                    except Exception:
                        pass

                clean = 0
                if _imp:
                    try:
                        clean_count = await db.games.count_documents({
                            "user_id": user_id,
                            "is_analyzed": True,
                            "imported_at": {
                                "$gt": _imp if isinstance(_imp, str) else _imp.isoformat()
                            },
                        })
                        clean = min(clean_count, 5)
                    except Exception:
                        clean = 0

                desc = PROBLEM_DESCRIPTIONS.get(
                    gap_cat,
                    f"Your {gap_cat.replace('_', ' ')} drops the score.",
                )
                desc += f" It's happened {d['count']} times in recent games."

                weaknesses.append({
                    "category": gap_cat,
                    "description": desc,
                    "count": d["count"],
                    "days_since_last_seen": days,
                    "clean_games_since": clean,
                    "anger": "recurring",
                    "source": "cognitive_gap",
                })
        except Exception as gap_err:
            logger.debug(f"[narrative] cognitive_gap supplement failed: {gap_err}")

        # Mohit 2026-05-30: auto-archive. The active card's own copy
        # said "We'll close this chapter once the pattern stays quiet
        # for 5 games," but we kept tracked weaknesses on the page
        # forever even after they hit 5/5 clean and 25d quiet
        # (literally his Time discipline row).
        #
        # Rule (BOTH must hold to archive — not either-or):
        #   clean_games_since >= 5  AND  days_since_last_seen >= 14
        #
        # The AND matters. A weakness with count=43 + clean=5 +
        # days=1 means the user played 5+ games today without it
        # firing — that's NOT a recovered chronic pattern, it's just
        # a lucky session. We require BOTH "enough clean games" and
        # "enough quiet time" so genuinely recovered patterns
        # (time_collapse 9× / 25d quiet) archive but the active
        # weakness (threw_winning 43× / 1d quiet) stays in focus.
        ARCHIVE_CLEAN_THRESHOLD = 5
        ARCHIVE_QUIET_DAYS = 14
        archived_weaknesses = []
        still_active = []
        for w in weaknesses:
            quiet_enough = (
                (w.get("days_since_last_seen") or 0) >= ARCHIVE_QUIET_DAYS
            )
            clean_enough = w.get("clean_games_since", 0) >= ARCHIVE_CLEAN_THRESHOLD
            if quiet_enough and clean_enough:
                archived_weaknesses.append(w)
            else:
                still_active.append(w)
        weaknesses = still_active

        # Add from thinking habits (weak areas)
        if thinking_docs:
            for habit, avg in sorted(habit_avgs.items(), key=lambda x: x[1]):
                if avg < 40 and len(weaknesses) < 3:
                    HABIT_WEAKNESS = {
                        "threat_awareness": "You often miss what your opponent is threatening. Before each move, ask: what did their last move attack?",
                        "tactical_vision": "You're missing tactics in your games. Practice looking for forks, pins, and skewers.",
                        "king_safety": "Your king safety needs attention. Prioritize castling early.",
                        "patience": "You're rushing moves. Take an extra few seconds on important decisions.",
                    }
                    desc = HABIT_WEAKNESS.get(habit, f"Your {habit.replace('_', ' ')} needs work.")
                    weaknesses.append({"category": habit, "description": desc})

        # Cap at top 5 active by count. The active card is rank-0,
        # tracked rows are rank 1-4. Beyond that the page drowns the
        # user. problem_lifecycle items keep their rank (curated
        # coaching focus); gap items rank by raw count among the
        # remaining slots. Mohit 2026-05-30.
        weaknesses.sort(
            key=lambda w: (
                0 if w.get("source") != "cognitive_gap" else 1,
                -(w.get("count") or 0),
            )
        )
        # Within each source-bucket items already sorted by count desc
        # (problem_lifecycle came pre-sorted; gap items appended in
        # ranked order). The two-level key above just keeps
        # problem_lifecycle in front, then gap items.
        WEAKNESS_DISPLAY_CAP = 5
        weaknesses = weaknesses[:WEAKNESS_DISPLAY_CAP]
        sections["weaknesses"] = weaknesses
        sections["archived_weaknesses"] = archived_weaknesses
    except Exception:
        sections["weaknesses"] = []
        sections["archived_weaknesses"] = []

    # ─── 3a-bis. PLAYER-ACCEPTED PROVENANCE ───
    # Everything above is INFERRED by a detector. Where the player has told us
    # the cause themselves -- picked before any reveal, against an
    # engine-verified mistake -- say so, and say it separately. The accepted
    # cause LEADS but never replaces the inferred one: overwriting would
    # destroy the disagreement, and the disagreement is the signal worth
    # keeping. Purely additive, so a player who has answered nothing sees the
    # page exactly as before.
    try:
        from services.accepted_cause_service import (
            accepted_causes_for_user,
            summarize_accepted_causes,
        )

        _accepted = summarize_accepted_causes(
            await accepted_causes_for_user(db, user_id)
        )
        if _accepted:
            for _bucket in (
                sections.get("weaknesses") or [],
                sections.get("archived_weaknesses") or [],
            ):
                for _w in _bucket:
                    _match = _accepted.get(str(_w.get("category") or ""))
                    if _match:
                        _w["accepted_by_player"] = True
                        _w["accepted_games"] = _match["accepted_games"]
                        _w["accepted_events"] = _match["accepted_events"]
                        _w["provenance"] = "player_accepted"
            # Causes the player accepted that no detector surfaced. Kept out
            # of the ranked list so they cannot displace measured weaknesses,
            # but not discarded -- the player did tell us.
            _shown = {
                str(_w.get("category") or "")
                for _b in (
                    sections.get("weaknesses") or [],
                    sections.get("archived_weaknesses") or [],
                )
                for _w in _b
            }
            sections["accepted_causes"] = [
                _match for _key, _match in _accepted.items()
            ]
            sections["accepted_only_causes"] = [
                _match
                for _key, _match in _accepted.items()
                if _key not in _shown
            ]
    except Exception as _accepted_exc:
        logger.warning(
            f"[narrative] accepted-cause join skipped for {user_id}: "
            f"{_accepted_exc}"
        )

    # ─── 3b. PERSONAL CONCEPT SHELF (UnifiedProgress v2, Path A) ───
    # Locked Formula C 2026-06-05 via 10-user bake-off
    # (docs/unified_progress_v2_scope.md §Q1). One concept per family,
    # ranked by decay_sum × max(median_cp, p75_cp/2), with most-recent
    # game metadata so the page can render "Review the game" CTA.
    try:
        from services.personal_concept_ranker import rank_top_concept_per_family
        from services.caption_principles import PRINCIPLES_BY_ID
        shelf_raw = await rank_top_concept_per_family(db, user_id, max_families=3)
        shelf = []
        for entry in shelf_raw:
            cid = entry["concept_id"]
            principle = PRINCIPLES_BY_ID.get(cid)
            label = (principle or {}).get("name") or cid.replace("_", " ").title()
            mr_gid = entry.get("most_recent_game_id")
            opponent = None
            date_played = None
            result = None
            if mr_gid:
                g = await db.games.find_one(
                    {"game_id": mr_gid, "user_id": user_id},
                    {"_id": 0, "opponent": 1, "date_played": 1, "result": 1,
                     "user_color": 1, "white": 1, "black": 1},
                )
                if g:
                    opponent = (
                        g.get("opponent")
                        or (g.get("black") if g.get("user_color") == "white" else g.get("white"))
                    )
                    date_played = g.get("date_played") or entry.get("most_recent_imported_at")
                    result = g.get("result")
            shelf.append({
                "concept_id": cid,
                "family": entry["family"],
                "headline": label,
                "recurrence": entry["recurrence"],
                "most_recent_game_id": mr_gid,
                "most_recent_opponent": opponent,
                "most_recent_date": date_played,
                "most_recent_result": result,
                "earlier_game_ids": entry.get("earlier_game_ids", []),
                "score": entry["score"],
            })
        sections["concept_shelf"] = shelf
    except Exception as ranker_err:
        logger.debug(f"[narrative] concept_shelf ranker failed: {ranker_err}")
        sections["concept_shelf"] = []

    # ─── 4. YOUR OPENINGS ───
    try:
        mastery_docs = await db.user_opening_mastery.find(
            {"user_id": user_id}, {"_id": 0}
        ).to_list(20)

        from services.opening_mastery_tracker import OPENING_BRANCH_DATA, OPENING_MOVE_IDEAS

        opening_stories = []
        seen_keys = set()
        for m in mastery_docs:
            key = m.get("opening_key", "")
            if key in seen_keys:
                continue  # Skip duplicate mastery docs
            seen_keys.add(key)
            name = key.replace("_", " ").title()
            phase = m.get("phase", "introduction")
            games = m.get("games_played", 0)
            branches_seen = m.get("branches_seen", [])
            acc_history = m.get("accuracy_history", [])

            # How well do they know it?
            if phase == "mastered":
                knowledge = f"You've mastered the {name}. You play it accurately and consistently."
            elif phase == "free_play":
                knowledge = f"You know the {name} well. Playing without guidance now."
            elif phase == "awareness":
                knowledge = f"You're getting familiar with the {name}. {games} game{'s' if games != 1 else ''} so far."
            else:
                knowledge = f"You're just starting to learn the {name}."

            # Branch awareness
            bd = OPENING_BRANCH_DATA.get(key)
            if bd:
                total_branches = len(bd["branches"])
                seen_count = len(branches_seen)
                branch_names = [bd["branches"][k]["name"] for k in branches_seen if k in bd["branches"]]
                unseen = [bd["branches"][k]["name"] for k in bd["branches"] if k not in branches_seen]

                if seen_count == 0 and total_branches > 1:
                    if phase == "mastered":
                        knowledge += f" You know the main line. {total_branches} other variations to explore."
                    else:
                        knowledge += f" It has {total_branches} variations to learn."
                elif seen_count < total_branches and unseen:
                    knowledge += f" You've seen the {', '.join(branch_names)}."
                    knowledge += f" Try the {', '.join(unseen)} next."
                elif seen_count >= total_branches:
                    knowledge += f" You've covered all {total_branches} variations."

            # Accuracy trend
            if len(acc_history) >= 2:
                recent = acc_history[-1]
                older = acc_history[0]
                if recent > older + 0.1:
                    knowledge += " Your accuracy is improving."
                elif recent < older - 0.1:
                    knowledge += " Your accuracy has dipped recently."

            opening_stories.append({"name": name, "key": key, "story": knowledge, "phase": phase, "games": games})

        sections["openings"] = opening_stories
    except Exception:
        sections["openings"] = []

    # ─── 5. YOUR JOURNEY (improvement over time) ───
    try:
        recent_analyses = await db.game_analyses.find(
            {"user_id": user_id},
            {"_id": 0, "stockfish_analysis.accuracy": 1, "stockfish_analysis.blunders": 1, "created_at": 1}
        ).sort("created_at", -1).limit(20).to_list(20)

        if len(recent_analyses) >= 6:
            recent_5 = recent_analyses[:5]
            older_5 = recent_analyses[-5:]

            recent_acc = [a.get("stockfish_analysis", {}).get("accuracy", 0) for a in recent_5]
            older_acc = [a.get("stockfish_analysis", {}).get("accuracy", 0) for a in older_5]
            recent_blunders = [a.get("stockfish_analysis", {}).get("blunders", 0) for a in recent_5]
            older_blunders = [a.get("stockfish_analysis", {}).get("blunders", 0) for a in older_5]

            avg_recent_acc = sum(recent_acc) / len(recent_acc) if recent_acc else 0
            avg_older_acc = sum(older_acc) / len(older_acc) if older_acc else 0
            avg_recent_blunders = sum(recent_blunders) / len(recent_blunders) if recent_blunders else 0
            avg_older_blunders = sum(older_blunders) / len(older_blunders) if older_blunders else 0

            improving_parts = []
            declining_parts = []

            acc_diff = avg_recent_acc - avg_older_acc
            if acc_diff >= 5:
                improving_parts.append(f"Your accuracy went from {avg_older_acc:.0f}% to {avg_recent_acc:.0f}%.")
            elif acc_diff <= -5:
                declining_parts.append(f"Your accuracy dipped from {avg_older_acc:.0f}% to {avg_recent_acc:.0f}%.")

            blunder_diff = avg_older_blunders - avg_recent_blunders
            if blunder_diff >= 1:
                improving_parts.append(f"You went from {avg_older_blunders:.1f} blunders per game to {avg_recent_blunders:.1f}.")
            elif blunder_diff <= -1:
                declining_parts.append(f"Blunders increased from {avg_older_blunders:.1f} to {avg_recent_blunders:.1f} per game.")

            if improving_parts and not declining_parts:
                verdict = "improving"
                story = "You're improving. " + " ".join(improving_parts) + " Keep playing and this trend will continue."
            elif declining_parts and not improving_parts:
                verdict = "slipping"
                story = "Your recent games haven't been as strong. " + " ".join(declining_parts) + " Slow down and focus on one thing at a time."
            elif improving_parts and declining_parts:
                verdict = "mixed"
                story = "Mixed results. " + " ".join(improving_parts) + " But " + " ".join(declining_parts).lower() + " Focus on consistency."
            else:
                verdict = "steady"
                story = "Your play is consistent. You're not getting worse, but you'll need to push yourself to improve. Try harder positions or new openings."

            sections["journey"] = {
                "verdict": verdict,
                "story": story,
                "games_analyzed": len(recent_analyses),
            }
        elif len(recent_analyses) > 0:
            sections["journey"] = {
                "verdict": "early",
                "story": f"You have {len(recent_analyses)} games analyzed. Play a few more and we'll track your improvement.",
                "games_analyzed": len(recent_analyses),
            }
    except Exception:
        pass

    # ─── 6. NEXT STEP ───
    try:
        next_step = None
        if sections.get("weaknesses"):
            top_weakness = sections["weaknesses"][0]["category"]
            NEXT_STEPS = {
                "one_move_blunder": "Play with Coach and before every move, count attackers vs defenders on every piece.",
                "tactical_miss": "Practice tactical puzzles. 10 minutes a day makes a real difference.",
                "calculation_error": "In your next game, on every capture, look one move deeper. What happens AFTER?",
                "piece_safety": "Before moving, check: is every one of my pieces defended?",
                "king_safety": "Make castling your priority in the next 3 games. Don't start attacking until your king is safe.",
                "threw_winning": "When you're ahead, trade pieces not pawns. Simplify to win.",
                "opening_disaster": "Pick one opening and play it 5 times with Coach.",
                "time_collapse": "Practice with 15+10 time control. Use the increment.",
            }
            next_step = NEXT_STEPS.get(top_weakness,
                f"Play with Coach and focus on {top_weakness.replace('_', ' ')}.")
        elif sections.get("openings"):
            # Suggest learning a new variation
            for o in sections["openings"]:
                if o["phase"] == "introduction":
                    next_step = f"Continue learning the {o['name']} with Coach."
                    break
        if not next_step:
            next_step = "Play a game with Coach. The more you play, the more we learn about your game."

        sections["next_step"] = next_step
    except Exception:
        sections["next_step"] = "Play with Coach to get personalized recommendations."

    return sections


@router.get("/progress/full-profile")
async def get_full_profile(user: User = Depends(get_current_user)):
    """
    Comprehensive player profile for the Progress page.
    Aggregates all player data into one response.
    """
    user_id = user.user_id
    result = {}

    # 1. Player identity (style, blunder taxonomy)
    try:
        identity = await db.player_identities.find_one(
            {"user_id": user_id},
            {"_id": 0, "style_profile": 1, "blunder_taxonomy": 1,
             "games_analyzed": 1, "total_wins": 1, "total_losses": 1, "total_draws": 1,
             "current_rating": 1, "peak_rating": 1}
        )
        if identity:
            result["identity"] = identity
    except Exception:
        pass

    # 2. Strength profile (domains, strongest, weakest)
    try:
        strength = await db.player_strength_profiles.find_one(
            {"user_id": user_id},
            {"_id": 0, "domains": 1, "strongest": 1, "weakest": 1,
             "overall_score": 1, "overall_label": 1}
        )
        if strength:
            result["strength"] = strength
    except Exception:
        pass

    # 3. Thinking habits (last 10 games averaged)
    try:
        thinking_docs = await db.thinking_scores.find(
            {"user_id": user_id}, {"_id": 0, "habit_scores": 1, "overall_score": 1}
        ).sort("calculated_at", -1).limit(10).to_list(10)

        if thinking_docs:
            # Average each habit across games
            habit_names = ["threat_awareness", "tactical_vision", "move_verification", "king_safety", "patience"]
            habit_avgs = {}
            for habit in habit_names:
                scores = []
                for doc in thinking_docs:
                    hs = doc.get("habit_scores", {}).get(habit)
                    if isinstance(hs, dict):
                        scores.append(hs.get("score", 0))
                    elif isinstance(hs, (int, float)):
                        scores.append(hs)
                if scores:
                    habit_avgs[habit] = round(sum(scores) / len(scores))

            overall_scores = [d.get("overall_score", 0) for d in thinking_docs if d.get("overall_score")]
            result["thinking_habits"] = {
                "habits": habit_avgs,
                "overall": round(sum(overall_scores) / len(overall_scores)) if overall_scores else 0,
                "games_sampled": len(thinking_docs),
            }
    except Exception:
        pass

    # 4. Problem lifecycle (active patterns with decay state)
    try:
        problems = await db.problem_lifecycle.find(
            {"user_id": user_id},
            {"_id": 0, "category": 1, "state": 1, "count": 1, "anger": 1}
        ).to_list(20)
        if problems:
            result["patterns"] = [
                {"category": p["category"], "state": p.get("state", "active"),
                 "count": p.get("count", 0), "anger": p.get("anger", "first_time")}
                for p in problems
            ]
    except Exception:
        pass

    # 5. Opening mastery (all openings user has played with coach)
    try:
        mastery_docs = await db.user_opening_mastery.find(
            {"user_id": user_id}, {"_id": 0}
        ).to_list(20)
        if mastery_docs:
            result["opening_mastery"] = [
                {"opening_key": m.get("opening_key"), "phase": m.get("phase", "introduction"),
                 "games_played": m.get("games_played", 0),
                 "branches_seen": m.get("branches_seen", []),
                 "accuracy_history": m.get("accuracy_history", [])[-5:],
                 "last_played": m.get("last_played")}
                for m in mastery_docs
            ]
    except Exception:
        pass

    # 6. Coach memory (what the coach remembers about you)
    try:
        memory = await db.coach_memory.find_one(
            {"user_id": user_id},
            {"_id": 0, "weaknesses": 1, "strengths": 1, "games_played": 1,
             "avg_accuracy": 1, "avg_blunders_per_game": 1,
             "improvement_rate": 1, "recent_results": 1,
             "current_focus": 1}
        )
        if memory:
            result["coach_memory"] = {
                "games_played": memory.get("games_played", 0),
                "avg_accuracy": memory.get("avg_accuracy", 0),
                "avg_blunders": memory.get("avg_blunders_per_game", 0),
                "improvement_rate": memory.get("improvement_rate"),
                "recent_results": memory.get("recent_results", [])[-10:],
                "current_focus": memory.get("current_focus"),
                "strengths_count": len(memory.get("strengths", [])),
                "weaknesses_count": len(memory.get("weaknesses", [])),
            }
    except Exception:
        pass

    # 7. Recent game accuracy trend (last 15 games)
    try:
        recent_analyses = await db.game_analyses.find(
            {"user_id": user_id},
            {"_id": 0, "stockfish_analysis.accuracy": 1, "stockfish_analysis.blunders": 1,
             "stockfish_analysis.mistakes": 1, "created_at": 1}
        ).sort("created_at", -1).limit(15).to_list(15)

        if recent_analyses:
            accuracies = []
            for a in reversed(recent_analyses):  # oldest first
                acc = a.get("stockfish_analysis", {}).get("accuracy")
                blunders = a.get("stockfish_analysis", {}).get("blunders", 0)
                if acc is not None:
                    accuracies.append({"accuracy": round(acc, 1), "blunders": blunders})
            result["accuracy_trend"] = accuracies
    except Exception:
        pass

    # 8. Phase accuracy (from recent coach sessions postgame)
    try:
        recent_postgames = await db.postgame_analyses.find(
            {"user_id": user_id},
            {"_id": 0, "phase_analysis": 1}
        ).sort("created_at", -1).limit(5).to_list(5)

        if recent_postgames:
            phase_totals = {"opening": [], "middlegame": [], "endgame": []}
            for pg in recent_postgames:
                pa = pg.get("phase_analysis", {})
                for phase in phase_totals:
                    if phase in pa and pa[phase].get("accuracy") is not None:
                        phase_totals[phase].append(pa[phase]["accuracy"])
            result["phase_accuracy"] = {
                phase: round(sum(scores) / len(scores)) if scores else None
                for phase, scores in phase_totals.items()
            }
    except Exception:
        pass

    return result


@router.get("/positional-insight/{structure_id}")
async def get_structure_deep_dive(structure_id: str, user: User = Depends(get_current_user)):
    """
    Get detailed positional insight for a specific pawn structure.

    Returns complete knowledge base entry with:
    - Plans for both sides
    - Typical errors
    - Conversion patterns
    - Key squares and piece placement
    """
    try:
        from positional_coaching_service import get_structure_deep_dive as get_deep_dive
        deep_dive = get_deep_dive(structure_id, "white")  # Color context added dynamically

        if not deep_dive:
            raise HTTPException(status_code=404, detail="Structure not found in knowledge base")

        return deep_dive
    except ImportError:
        raise HTTPException(status_code=500, detail="Positional coaching service not available")


@router.get("/knowledge-base/structures")
async def get_all_structures(user: User = Depends(get_current_user)):
    """
    Get summary of all pawn structures in the knowledge base.
    """
    try:
        from positional_coaching_service import get_all_structures_summary
        return {"structures": get_all_structures_summary()}
    except ImportError:
        raise HTTPException(status_code=500, detail="Knowledge base not available")


@router.get("/knowledge-base/imbalances")
async def get_all_imbalances(user: User = Depends(get_current_user)):
    """
    Get summary of all strategic imbalances in the knowledge base.
    """
    try:
        from positional_coaching_service import get_all_imbalances_summary
        return {"imbalances": get_all_imbalances_summary()}
    except ImportError:
        raise HTTPException(status_code=500, detail="Knowledge base not available")


# ==================== BLUNDER INTELLIGENCE ====================


@router.get("/weakness-ranking")
async def get_weakness_ranking(user: User = Depends(get_current_user)):
    """
    Get dominant weakness ranking.

    Returns:
    - #1 Rating Killer
    - Secondary Weakness
    - Stable Strength
    """
    analyses = await db.game_analyses.find(
        {"user_id": user.user_id},
        # PERF: drop the ~126KB decryption blobs (game-review only, unused here).
        {"decryption_v5_data": 0, "decryption_data": 0, "decryption_block": 0}
    ).sort("created_at", -1).limit(15).to_list(15)

    return get_dominant_weakness_ranking(analyses)


@router.get("/win-state")
async def get_win_state(user: User = Depends(get_current_user)):
    """
    Get win-state analysis.

    Returns when blunders happen:
    - When winning (with evidence)
    - When equal (with evidence)
    - When losing (with evidence)
    """
    analyses = await db.game_analyses.find(
        {"user_id": user.user_id},
        # PERF: drop the ~126KB decryption blobs (game-review only, unused here).
        {"decryption_v5_data": 0, "decryption_data": 0, "decryption_block": 0}
    ).sort("created_at", -1).limit(15).to_list(15)

    games = await db.games.find(
        {"user_id": user.user_id}
    ).sort("imported_at", -1).limit(15).to_list(15)

    # Remove MongoDB _id
    for game in games:
        if "_id" in game:
            del game["_id"]

    return get_win_state_analysis(analyses, games)


@router.get("/heatmap")
async def get_heatmap(user: User = Depends(get_current_user)):
    """
    Get mistake heatmap data.

    Returns:
    - Squares where mistakes occurred
    - Board region analysis
    - Hot squares
    """
    analyses = await db.game_analyses.find(
        {"user_id": user.user_id},
        # PERF: drop the ~126KB decryption blobs (game-review only, unused here).
        {"decryption_v5_data": 0, "decryption_data": 0, "decryption_block": 0}
    ).sort("created_at", -1).limit(15).to_list(15)

    return get_mistake_heatmap(analyses)


@router.post("/drill/positions")
async def get_drill_positions_endpoint(req: DrillRequest, user: User = Depends(get_current_user)):
    """
    Get positions for Pattern Drill Mode.

    Returns positions where user made mistakes, for training.
    Filter by:
    - pattern: Behavioral pattern (e.g., "attacks_before_checking_threats")
    - state: Game state when blunder occurred ("winning", "equal", "losing")
    """
    analyses = await db.game_analyses.find(
        {"user_id": user.user_id},
        # PERF: drop the ~126KB decryption blobs (game-review only, unused here).
        {"decryption_v5_data": 0, "decryption_data": 0, "decryption_block": 0}
    ).sort("created_at", -1).limit(20).to_list(20)

    games = await db.games.find(
        {"user_id": user.user_id}
    ).sort("date", -1).limit(20).to_list(20)

    # Remove MongoDB _id
    for game in games:
        if "_id" in game:
            del game["_id"]

    positions = get_drill_positions(
        analyses,
        games,
        pattern=req.pattern,
        state=req.state,
        limit=req.limit
    )

    return {
        "positions": positions,
        "total": len(positions),
        "pattern": req.pattern,
        "state": req.state
    }


@router.get("/rating-impact")
async def get_rating_impact(user: User = Depends(get_current_user)):
    """
    Get rating impact estimate.

    Returns:
    - Potential rating gain if dominant weakness fixed
    - Confidence level
    """
    analyses = await db.game_analyses.find(
        {"user_id": user.user_id},
        # PERF: drop the ~126KB decryption blobs (game-review only, unused here).
        {"decryption_v5_data": 0, "decryption_data": 0, "decryption_block": 0}
    ).sort("created_at", -1).limit(15).to_list(15)

    return estimate_rating_impact(analyses)


@router.get("/identity")
async def get_identity(user: User = Depends(get_current_user)):
    """
    Get chess identity profile.

    Returns:
    - Identity label (e.g., "Aggressive but careless")
    - Description
    """
    analyses = await db.game_analyses.find(
        {"user_id": user.user_id},
        # PERF: drop the ~126KB decryption blobs (game-review only, unused here).
        {"decryption_v5_data": 0, "decryption_data": 0, "decryption_block": 0}
    ).sort("created_at", -1).limit(15).to_list(15)

    return get_identity_profile(analyses)



@router.get("/milestones")
async def get_milestones(user: User = Depends(get_current_user)):
    """
    Get achievement milestones.

    Returns list of achieved and available milestones.
    """
    analyses = await db.game_analyses.find(
        {"user_id": user.user_id}
    ).sort("created_at", -1).limit(50).to_list(50)

    # Get user stats for milestone tracking
    user_stats = await db.user_stats.find_one({"user_id": user.user_id})

    return {
        "achieved": check_milestones(analyses, user_stats),
        "total_games": len(analyses)
    }


@router.get("/opening/resolve/{opening_name}")
async def resolve_opening_variation(opening_name: str):
    """
    Resolve a specific game opening to its base curriculum opening.

    Maps specific variations like "Caro Kann Defense Exchange Variation 3...cxd5 4.Nf3"
    to base "Caro Kann Defense" for teaching fundamentals.

    Returns:
    {
        "base_opening": "Caro Kann Defense",
        "game_opening": "Caro Kann Defense Exchange Variation 3...cxd5 4.Nf3",
        "is_exact_match": false,
        "variation_count": 188,
        "game_count": 605
    }
    """
    from services.opening_variation_resolver import get_resolver

    resolver = get_resolver()
    result = resolver.resolve(opening_name)

    if result is None:
        return {
            "base_opening": None,
            "game_opening": opening_name,
            "is_mapped": False,
            "message": "Opening not found in curriculum"
        }

    return {
        **result,
        "is_mapped": True
    }


@router.get("/opening/variations/{base_opening}")
async def get_opening_variations(base_opening: str):
    """
    Get all variations of a base curriculum opening from analyzed games.

    Example: base_opening="Caro Kann Defense"
    Returns all Caro Kann variations played in the game database.
    """
    from services.opening_variation_resolver import get_resolver

    resolver = get_resolver()
    variations = resolver.get_variations(base_opening)

    return {
        "base_opening": base_opening,
        "total_variations": len(variations),
        "variations": variations
    }
