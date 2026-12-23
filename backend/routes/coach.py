"""
Coach Routes
============

Handles all coach-related functionality including:
- Coach state and analytics
- Play with Coach mode
- Deep session management
- Coach memory and summaries
- Maturity tracking
- Focus lock

This is a large module covering the AI coaching features.
"""

from fastapi import APIRouter, HTTPException, Depends, Body, Query, Response
from pydantic import BaseModel
from typing import Optional, List, Dict
from datetime import datetime, timezone
import json
import logging
import os
import uuid

logger = logging.getLogger(__name__)

# Create router for coach endpoints
router = APIRouter(prefix="/coach", tags=["Coach"])

# Database reference - will be set by server.py
db = None

# LLM function reference
call_llm = None

def set_db(database):
    """Set the database reference for coach routes"""
    global db
    db = database

def set_llm(llm_func):
    """Set the LLM function reference"""
    global call_llm
    call_llm = llm_func


# Import User model and get_current_user from auth routes
from routes.auth import User, get_current_user
from routes.admin import require_admin
from db_filters import ACTIVE_GAMES_FILTER
from routes.game_access import require_game_access
from services.access_scope import user_scope_filter


# ==================== MODELS ====================

class CoachMoveRequest(BaseModel):
    session_id: str
    move: str
    thinking_time_ms: Optional[int] = None


class CoachFeedbackRequest(BaseModel):
    session_id: str
    move_number: int
    feedback_type: str  # helpful, not_helpful, wrong
    comment: Optional[str] = ""


class GameReviewValidationRequest(BaseModel):
    presentation_variant: str
    ratings: Dict[str, str]
    notes: Optional[str] = ""


# ==================== CORE STATE ENDPOINTS ====================

@router.get("/state")
async def get_coach_state(user: User = Depends(get_current_user)):
    """
    Get current coach state including:
    - Active focus area
    - Session status
    - Maturity level
    """
    global db
    
    user_doc = await db.users.find_one({"user_id": user.user_id})
    if not user_doc:
        return {"state": "new_user", "focus": None}
    
    # Get active focus
    focus_lock = await db.focus_locks.find_one({
        "user_id": user.user_id,
        "active": True
    })
    
    # Get maturity
    maturity = await db.coach_maturity.find_one({"user_id": user.user_id})
    
    return {
        "state": "active",
        "focus": focus_lock.get("focus_type") if focus_lock else None,
        "maturity_level": maturity.get("level", 1) if maturity else 1,
        "rating": user_doc.get("assessed_rating", 1200)
    }


# /today and /habits moved to routes/coach_advanced.py


# ==================== MEMORY & SUMMARIES ====================

@router.get("/memory-summary")
async def get_memory_summary(user: User = Depends(get_current_user)):
    """
    Get coach's memory of the user - what patterns have been observed.
    """
    global db
    
    # Get recent analyses — PERF: this handler only reads `blunders`, so project
    # just that. Pulling full docs was ~176KB each (move_evaluations + decryption
    # blobs) for nothing.
    analyses = await db.game_analyses.find(
        {"user_id": user.user_id},
        {"_id": 0, "blunders": 1}
    ).sort("created_at", -1).limit(20).to_list(20)
    
    # Aggregate patterns
    patterns = {}
    for analysis in analyses:
        for blunder in analysis.get("blunders", []):
            category = blunder.get("mistake_category", "unknown")
            patterns[category] = patterns.get(category, 0) + 1
    
    # Sort by frequency
    sorted_patterns = sorted(patterns.items(), key=lambda x: x[1], reverse=True)
    
    return {
        "games_analyzed": len(analyses),
        "top_patterns": sorted_patterns[:5],
        "total_patterns": len(patterns)
    }


# /game-summary/{game_id} moved to routes/coach_advanced.py


# ==================== MISTAKE EXPLANATION ====================

class ExplainMistakeRequest(BaseModel):
    fen_before: str
    played_move: str = ""  # SAN notation
    played_move_uci: str
    best_move: str = ""  # SAN notation
    best_move_uci: str
    eval_before: int = 0
    eval_after: int = 0
    move_number: int = 1
    pv_after_played: List[str] = []
    pv_after_best: List[str] = []
    user_color: str = "white"


@router.post("/explain-mistake")
async def explain_mistake_endpoint(
    request: ExplainMistakeRequest,
    user: User = Depends(get_current_user),
):
    """
    Generate a human-readable explanation for why a move was a mistake.
    
    Parses ACTUAL Stockfish PV lines - NO LLM, no hallucination.
    
    The explanation comes from:
    1. Parsing each move in the PV line
    2. Detecting captures, checks, material changes
    3. Mapping patterns to golden rules
    4. Generating clear English from parsed data
    """
    from services.line_parser import explain_line
    
    try:
        # Calculate eval loss
        eval_loss = abs(request.eval_after - request.eval_before)
        
        explanation = explain_line(
            fen_before=request.fen_before,
            played_move=request.played_move,
            played_move_uci=request.played_move_uci,
            best_move=request.best_move,
            best_move_uci=request.best_move_uci,
            pv_after_played=request.pv_after_played,
            pv_after_best=request.pv_after_best,
            eval_loss=eval_loss
        )
        
        return explanation
    except Exception as e:
        logger.error(f"Error explaining mistake: {e}")
        return {
            "headline": "Analysis unavailable",
            "explanation": "Could not analyze this position. Please try another move.",
            "rule": "Review the suggested move to understand what was missed.",
            "arrows": [],
            "category": "unknown"
        }


# ==================== THEORY DATABASE (Admin) ====================

@router.get("/theory/stats")
async def get_theory_stats():
    """Get statistics about the theory database."""
    from services.chess_theory_service import get_theory_service
    
    service = get_theory_service()
    return {
        "stats": service.get_theory_stats(),
        "status": "ok"
    }


@router.get("/theory/openings")
async def get_opening_patterns():
    """Get all opening theory patterns (admin view)."""
    from services.chess_theory_service import get_theory_service
    
    service = get_theory_service()
    return {
        "patterns": service.get_all_opening_patterns(),
        "count": len(service.get_all_opening_patterns())
    }


@router.get("/theory/endgames")
async def get_endgame_patterns():
    """Get all endgame theory patterns (admin view)."""
    from services.chess_theory_service import get_theory_service
    
    service = get_theory_service()
    return {
        "patterns": service.get_all_endgame_patterns(),
        "count": len(service.get_all_endgame_patterns())
    }


@router.get("/theory/tactical")
async def get_tactical_patterns():
    """Get all tactical patterns (admin view)."""
    from services.chess_theory_service import get_theory_service
    
    service = get_theory_service()
    return {
        "patterns": service.get_all_tactical_patterns(),
        "count": len(service.get_all_tactical_patterns())
    }


@router.get("/theory/rules")
async def get_positional_rules():
    """Get all positional rules / golden rules (admin view)."""
    from services.chess_theory_service import get_theory_service

    service = get_theory_service()
    return {
        "rules": service.get_all_positional_rules(),
        "count": len(service.get_all_positional_rules())
    }


@router.get("/trap-intelligence")
async def get_trap_intelligence(user: User = Depends(get_current_user)):
    """
    Return the user's trap encounter intelligence — which opening traps
    they've hit in their games, which they executed, which they fell for.

    Powers the Lab-page "Trap Intelligence" card. Returns `has_data: False`
    when the user has no trap encounters (card is hidden by the frontend).
    """
    from services.trap_intelligence import get_user_trap_intelligence
    global db

    try:
        result = await get_user_trap_intelligence(db, user.user_id)
        return result
    except Exception as e:
        logger.warning(f"trap-intelligence failed for {user.user_id}: {e}")
        return {"has_data": False, "top_insight": None, "all_insights": [], "total_encounters": 0}


@router.get("/opening-report")
async def get_opening_report(user: User = Depends(get_current_user)):
    """
    Per-user opening repertoire report — games/wins/losses/accuracy
    grouped by canonical opening + color. Identifies the one opening
    where the user is frequently losing.
    """
    from services.opening_report_card import get_user_opening_report
    global db

    try:
        return await get_user_opening_report(db, user.user_id)
    except Exception as e:
        logger.warning(f"opening-report failed for {user.user_id}: {e}")
        return {
            "has_data": False, "total_games": 0,
            "as_white": {}, "as_black": {},
            "problem_opening": None, "all_openings_flat": [],
        }


@router.get("/graduation-insight")
async def get_graduation(user: User = Depends(get_current_user)):
    """
    Per-user graduation classifier. Returns 'graduate' (celebrate — blunder
    rate dropped ≥25%), 'struggler' (≥20 games, no improvement — surface
    fleet graduate paths), or 'new' (hidden).
    """
    from services.peer_learning import get_graduation_insight
    global db

    try:
        return await get_graduation_insight(db, user.user_id)
    except Exception as e:
        logger.warning(f"graduation-insight failed for {user.user_id}: {e}")
        return {"has_data": False, "status": "new", "headline": "", "subline": ""}


@router.get("/mirror-session")
async def mirror_session(user: User = Depends(get_current_user)):
    """Return the current open Mirror window — same data the home page
    Evidence section uses, but exposed as a dedicated endpoint so the
    Lab session panel can render without coupling to /home/coach-home.

    Side-effect-free. The window is only closed (snapshot persisted +
    pointer advanced) when the frontend POSTs /coach/mirror-engaged.
    """
    from services.game_mirror import build_game_mirror
    global db
    try:
        mirror = await build_game_mirror(db, user.user_id)
        return mirror or {"window_size": 0, "game_ids": [], "story": ""}
    except Exception as e:
        logger.warning(f"mirror-session failed for {user.user_id}: {e}")
        return {"window_size": 0, "game_ids": [], "story": ""}


class MirrorEngagedRequest(BaseModel):
    reason: str  # "lab_open" | "game_open" | "train_click" | "opening_click"


@router.post("/mirror-engaged")
async def mirror_engaged(
    body: MirrorEngagedRequest,
    user: User = Depends(get_current_user),
):
    """Frontend pings this when the user takes an action that proves
    they engaged with the Mirror's call-out: opens Lab session view,
    clicks through to a specific game, clicks a Train CTA, etc.

    We snapshot the current window's state so the next Mirror can ask
    "did the flagged pattern actually disappear?" — then advance the
    pointer so the next window is fresh.

    Idempotent — calling this when there's nothing in the window just
    advances opened_at without snapshotting.
    """
    from services.game_mirror import build_game_mirror
    from services.mirror_engagement import close_window
    global db

    try:
        # Compute the current window's contents so we can persist the
        # exact patterns_flagged snapshot. We re-use build_game_mirror
        # so frontend and snapshot see the same state.
        mirror = await build_game_mirror(db, user.user_id)
        if not mirror:
            await close_window(
                db, user.user_id,
                closed_reason=body.reason,
                game_ids=[],
                patterns_flagged=[],
                outcomes={"won": 0, "lost": 0, "drawn": 0},
            )
            return {"closed": True, "snapshotted": False}

        await close_window(
            db, user.user_id,
            closed_reason=body.reason,
            game_ids=mirror.get("game_ids") or [],
            patterns_flagged=mirror.get("patterns_repeated") or [],
            outcomes=mirror.get("outcomes") or {},
        )
        return {
            "closed": True,
            "snapshotted": True,
            "game_count": mirror.get("window_size"),
            "patterns_snapshotted": mirror.get("patterns_repeated") or [],
        }
    except Exception as e:
        logger.warning(f"mirror-engaged failed for {user.user_id}: {e}")
        return {"closed": False, "error": "internal"}


@router.get("/opening-fit")
async def get_opening_fit(user: User = Depends(get_current_user)):
    """Per-user opening fit: which openings to play more, which to
    avoid for now. Combines win rate + Mirror's weakness patterns +
    per-opening theory burden, scaled by the user's rating so the
    same logic works for a 1200 or an 1800.
    """
    from services.opening_fit import build_opening_fit
    global db
    try:
        return await build_opening_fit(db, user.user_id)
    except Exception as e:
        logger.warning(f"opening-fit failed for {user.user_id}: {e}")
        return {"has_data": False, "rating_used": 1500,
                "play_more": [], "avoid": []}


@router.get("/opening-benchmark")
async def get_opening_benchmark(user: User = Depends(get_current_user)):
    """
    Compare user's opening_knowledge mistake share vs their rating band
    average. Only surfaces when user is meaningfully above band avg.
    """
    from services.peer_learning import get_opening_benchmark_insight
    global db

    try:
        return await get_opening_benchmark_insight(db, user.user_id)
    except Exception as e:
        logger.warning(f"opening-benchmark failed for {user.user_id}: {e}")
        return {"has_data": False, "user_pct": 0, "band_pct": 0, "band": ""}


@router.get("/repeat-mistakes")
async def get_repeat_mistakes(user: User = Depends(get_current_user)):
    """
    Cross-game repeat-mistake detection — identifies recurring mistake
    patterns (same cognitive gap, same piece type, same phase) across
    ≥3 distinct games. The "you do this every time" signal.
    """
    from services.repeat_mistake_detector import get_user_repeat_mistakes
    global db

    try:
        return await get_user_repeat_mistakes(db, user.user_id)
    except Exception as e:
        logger.warning(f"repeat-mistakes failed for {user.user_id}: {e}")
        return {
            "has_data": False, "top_pattern": None,
            "all_patterns": [], "total_games_analyzed": 0,
        }


@router.post("/theory/reload")
async def reload_theory(user: User = Depends(require_admin)):
    """Reload theory database from JSON (after admin edits). Admin only.

    Mutates in-process server state and was previously reachable with no
    authentication at all.
    """
    from services.chess_theory_service import get_theory_service
    
    service = get_theory_service()
    service.reload_theory()
    
    return {
        "status": "reloaded",
        "stats": service.get_theory_stats()
    }


# ==================== PATTERN MEMORY ====================

@router.get("/patterns/summary")
async def get_patterns_summary(user: User = Depends(get_current_user)):
    """
    Get aggregated pattern summary for Pattern Memory feature.
    
    This is the core "confrontation" data:
    - "You've ignored opponent threats 23 times in your last 20 games"
    - "Overall: 113 times"
    
    Returns:
        {
            "patterns": [
                {
                    "pattern_type": "ignore_threat",
                    "label": "Ignoring Opponent Threats",
                    "total_count": 113,
                    "recent_count": 23,
                    "recent_games": 20,
                    "severity": "critical",
                    "sample_games": ["game_abc", ...]
                },
                ...
            ],
            "total_games_analyzed": 50,
            "worst_pattern": "ignore_threat"
        }
    """
    global db
    from services.pattern_memory_service import get_pattern_summary
    
    try:
        summary = await get_pattern_summary(db, user.user_id)
        return summary
    except Exception as e:
        logger.error(f"Error getting pattern summary: {e}")
        return {
            "patterns": [],
            "total_games_analyzed": 0,
            "worst_pattern": None,
            "error": str(e)
        }


@router.get("/patterns/top")
async def get_top_patterns_endpoint(
    limit: int = 3,
    user: User = Depends(get_current_user)
):
    """
    Get user's top N worst patterns for dashboard display.
    
    Simple endpoint for the "Your Patterns" dashboard section.
    Returns patterns sorted by severity and count.
    """
    global db
    from services.pattern_memory_service import get_top_patterns
    
    try:
        patterns = await get_top_patterns(db, user.user_id, limit)
        return {"patterns": patterns}
    except Exception as e:
        logger.error(f"Error getting top patterns: {e}")
        return {"patterns": [], "error": str(e)}


@router.get("/patterns/for-mistake/{cognitive_gap}")
async def get_pattern_for_mistake_endpoint(
    cognitive_gap: str,
    user: User = Depends(get_current_user)
):
    """
    Get pattern data for a specific cognitive gap/mistake type.
    
    Used on the review page when showing a mistake:
    "You've made this mistake 23 times in your last 20 games. Overall: 113 times."
    
    Args:
        cognitive_gap: The cognitive gap type (e.g., "ignore_threat", "tactical_oversight")
    
    Returns:
        Pattern data with confrontation message, or null if not found.
    """
    global db
    from services.pattern_memory_service import get_pattern_for_mistake
    
    try:
        pattern = await get_pattern_for_mistake(db, user.user_id, cognitive_gap)
        return {"pattern": pattern}
    except Exception as e:
        logger.error(f"Error getting pattern for mistake: {e}")
        return {"pattern": None, "error": str(e)}


# ==================== GAME DECRYPTION ====================

class FeedbackRequest(BaseModel):
    """Request model for submitting coaching feedback."""
    game_id: str
    move_number: int
    fen: str
    coach_explanation: str
    user_feedback: str  # "not_helpful" or "helpful"
    user_correction: Optional[str] = None  # User's suggested correction
    is_user_move: bool = True


async def _analysis_not_ready_payload(db, game_id: str):
    """Tell the page the game is still being read, instead of erroring at it.

    A game_analyses document is written when the Stockfish worker FINISHES, so
    a game that is merely queued has none. Both decryption endpoints used to
    answer that with {"error": "Game analysis not found"}, which put an amber
    warning triangle and a manual "Try Again" button on the first screen of
    every new account: onboarding imports the games, bumps one to the front of
    the queue, and sends the player straight to it, so the analysis is always
    still running when they arrive. Measured on production, 348 of 400
    not-yet-complete queue rows (87%) had no document, and analysis takes
    1.7 min at the median, 3.0 at p90.

    The frontend already polls every 5 seconds while status == "generating".
    It only ever needed to be told the truth.

    Returns a payload to send, or None when the game genuinely is not queued.
    """
    try:
        queued = await db.analysis_queue.find_one(
            {"game_id": game_id},
            {"_id": 0, "status": 1},
        )
    except Exception:
        return None
    status = str((queued or {}).get("status") or "").strip().lower()
    if status in ("pending", "processing"):
        return {
            "decryption_data": None,
            "status": "generating",
            "message": (
                "Your coach is reading this game. "
                "It usually takes a minute or two."
            ),
        }
    if status == "failed":
        # Terminal. Polling would spin forever, so say so plainly instead.
        return {
            "error": (
                "I could not finish reading this game. "
                "Pick another game and I will start there."
            ),
            "decryption_data": None,
        }
    return None


@router.get("/decryption/{game_id}")
async def get_game_decryption(
    game_id: str,
    user: User = Depends(get_current_user)
):
    """
    Get the complete move-by-move coaching decryption for a game.
    
    This data is pre-computed during analysis and stored in game_analyses.
    Returns coaching narratives for every move in the game.
    
    Returns:
        {
            "decryption_data": [
                {
                    "move_number": 1,
                    "is_user_move": true,
                    "move_san": "e4",
                    "phase": "opening",
                    "what_happened": "Advanced the king pawn two squares",
                    "move_idea": "Fighting for central control",
                    "opponent_last_idea": null,
                    "your_focus": "Focus on developing pieces...",
                    "is_mistake": false,
                    ...
                },
                ...
            ],
            "summary": {
                "total_moves": 45,
                "mistakes": 3,
                "key_moments": [...],
                "overall_message": "..."
            }
        }
    """
    global db

    # Outside the try below, which would turn the refusal into a 200.
    await require_game_access(db, user, game_id)

    try:
        logger.info(f"[DECRYPTION] Looking for analysis for game_id: {game_id}")
        analysis = await db.game_analyses.find_one(
            {"game_id": game_id},
            {"_id": 0, "game_id": 1, "decryption_data": 1, "decryption_summary": 1, "decryption_generated_at": 1}
        )
        
        logger.info(f"[DECRYPTION] Analysis query result: {analysis}")
        
        if not analysis or "game_id" not in analysis:
            waiting = await _analysis_not_ready_payload(db, game_id)
            if waiting is not None:
                return waiting
            total = await db.game_analyses.count_documents({})
            logger.info(f"[DECRYPTION] Total game_analyses documents: {total}")
            return {"error": "Game analysis not found", "decryption_data": None}
        
        if not analysis.get("decryption_data"):
            # Check if generation is already in progress
            if analysis.get("decryption_generating"):
                return {
                    "decryption_data": None,
                    "status": "generating",
                    "message": "Your game is being analyzed by the coach. This takes about 30 seconds..."
                }
            
            # Kick off background generation
            logger.info(f"[DECRYPTION] No decryption_data, starting background generation")
            
            full_analysis = await db.game_analyses.find_one(
                {"game_id": game_id}, {"_id": 0}
            )
            game = await db.games.find_one(
                {"game_id": game_id},
                {"_id": 0, "pgn": 1, "user_color": 1, "user_plays_as": 1}
            )
            
            if full_analysis and game:
                # Mark as generating
                await db.game_analyses.update_one(
                    {"game_id": game_id},
                    {"$set": {"decryption_generating": True}}
                )
                
                import asyncio
                
                async def _background_generate():
                    try:
                        from services.game_decryption_service import (
                            generate_game_decryption, generate_game_summary,
                            detect_opening_from_pgn, get_opening_data
                        )
                        user_color = game.get("user_color") or game.get("user_plays_as", "white")
                        pgn = game.get("pgn", "")
                        move_evaluations = full_analysis.get("stockfish_analysis", {}).get("move_evaluations", [])
                        
                        loop = asyncio.get_event_loop()
                        decryption_data = await loop.run_in_executor(
                            None, generate_game_decryption, pgn, user_color, move_evaluations
                        )
                        
                        if decryption_data:
                            opening_name, eco_code = detect_opening_from_pgn(pgn)
                            opening_data = get_opening_data(eco_code, opening_name)
                            decryption_summary = generate_game_summary(decryption_data, user_color, opening_data)
                            
                            from datetime import datetime, timezone
                            await db.game_analyses.update_one(
                                {"game_id": game_id},
                                {"$set": {
                                    "decryption_data": decryption_data,
                                    "decryption_summary": decryption_summary,
                                    "decryption_generated_at": datetime.now(timezone.utc).isoformat(),
                                    "decryption_generating": False
                                }}
                            )
                            logger.info(f"[DECRYPTION] Background generation complete for {game_id}")
                        else:
                            await db.game_analyses.update_one(
                                {"game_id": game_id},
                                {"$set": {"decryption_generating": False}}
                            )
                    except Exception as e:
                        logger.error(f"[DECRYPTION] Background generation failed: {e}")
                        await db.game_analyses.update_one(
                            {"game_id": game_id},
                            {"$set": {"decryption_generating": False}}
                        )
                
                asyncio.create_task(_background_generate())
                
                return {
                    "decryption_data": None,
                    "status": "generating",
                    "message": "Your game is being analyzed by the coach. This takes about 30 seconds..."
                }
            
            return {
                "error": "Decryption data not available. Game may need re-analysis.",
                "decryption_data": None,
                "needs_reanalysis": True
            }
        
        return {
            "decryption_data": analysis.get("decryption_data", []),
            "summary": analysis.get("decryption_summary", {}),
            "generated_at": analysis.get("decryption_generated_at")
        }
        
    except Exception as e:
        logger.error(f"Error getting game decryption: {e}")
        return {"error": str(e), "decryption_data": None}


@router.post("/decryption/feedback")
async def submit_coaching_feedback(
    request: FeedbackRequest,
    user: User = Depends(get_current_user)
):
    """
    Submit feedback on a coaching explanation.
    
    Users can mark explanations as "not helpful" and provide corrections.
    This data is stored for improving the coaching system.
    """
    global db
    
    try:
        feedback_doc = {
            "user_id": user.user_id,
            "game_id": request.game_id,
            "move_number": request.move_number,
            "fen": request.fen,
            "is_user_move": request.is_user_move,
            "coach_explanation": request.coach_explanation,
            "user_feedback": request.user_feedback,
            "user_correction": request.user_correction,
            "created_at": datetime.now(timezone.utc).isoformat()
        }
        
        await db.coaching_feedback.insert_one(feedback_doc)
        
        logger.info(f"Coaching feedback submitted for game {request.game_id}, move {request.move_number}")
        
        return {
            "success": True,
            "message": "Thank you for your feedback! This helps improve the coaching."
        }
        
    except Exception as e:
        logger.error(f"Error submitting coaching feedback: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/decryption/feedback/{game_id}")
async def get_feedback_for_game(
    game_id: str,
    user: User = Depends(get_current_user)
):
    """Get all feedback submitted for a game by the current user."""
    global db
    
    try:
        feedback_cursor = db.coaching_feedback.find(
            {"game_id": game_id, "user_id": user.user_id},
            {"_id": 0}
        )
        feedback_list = await feedback_cursor.to_list(100)
        
        return {"feedback": feedback_list}
        
    except Exception as e:
        logger.error(f"Error getting feedback: {e}")
        return {"feedback": [], "error": str(e)}


# ==================== DECRYPTION V5 (Thinking Simulator) ====================

@router.get("/decryption/v5/{game_id}")
async def get_game_decryption_v5(
    game_id: str,
    review_variant: Optional[str] = Query(default=None),
    try_again: bool = False,
    user: User = Depends(get_current_user)
):
    """
    Get V5 "Thinking Simulator" coaching for a game.
    
    V5 Key Features:
    - Coaches EVERY move (user + opponent)
    - Extracts PLANS (transferable knowledge, not just moves)
    - Tracks concept acknowledgment
    - Simple, 1200-friendly language
    
    Returns:
        {
            "decryption_data": [...],  # V5 coaching for each move
            "status": "complete" | "generating",
            "concepts_to_acknowledge": [...],  # Concepts with "I understand" buttons
        }
    """
    global db
    
    try:
        from services.game_review_contracts import (
            FEATURE_FLAG,
            QUALITY_V2_FEATURE_FLAG,
            ReviewContractViolation,
            ReviewPresentationMode,
            personalized_game_review_access,
            personalized_review_quality_v2_enabled,
            resolve_review_presentation_mode,
        )
        from services.game_review_validation_service import (
            blind_variant_modes,
            resolve_blind_variant,
        )
        review_user_doc = await db.users.find_one(
            {"user_id": user.user_id},
            {"_id": 0, "feature_flags.personalized_game_review_coach": 1},
        ) or {}
        review_access = personalized_game_review_access(review_user_doc)
        await require_game_access(db, user, game_id)
        active_variant = None
        try:
            if review_access.comparison_allowed or review_variant is not None:
                active_variant = resolve_blind_variant(
                    comparison_allowed=review_access.comparison_allowed,
                    requested_variant=review_variant,
                )
                presentation_mode = blind_variant_modes(
                    user.user_id,
                    game_id,
                )[active_variant]
            else:
                presentation_mode = resolve_review_presentation_mode(
                    review_access,
                )
        except ReviewContractViolation as mode_exc:
            status_code = 400 if "unknown" in str(mode_exc) else 403
            raise HTTPException(status_code=status_code, detail=str(mode_exc))

        logger.info(f"[DECRYPTION V5] Looking for analysis for game_id: {game_id}")
        
        # Check for existing V5 data
        analysis = await db.game_analyses.find_one(
            {"game_id": game_id},
            {"_id": 0, "game_id": 1, "decryption_v5_data": 1, "decryption_v5_generated_at": 1, "decryption_v5_version": 1, "decryption_v5_plan_tried": 1, "habits_report": 1, "cct_narrative": 1, "truth_line": 1, "player_decryption": 1, "decryption_block": 1, "pattern_evidence": 1, "motif_blindspot": 1, "game_teaching_plan": 1}
        )
        
        if not analysis or "game_id" not in analysis:
            waiting = await _analysis_not_ready_payload(db, game_id)
            if waiting is not None:
                return waiting
            return {"error": "Game analysis not found", "decryption_data": None}
        
        # Auto-regenerate if V5 coaching version is outdated
        from services import review_build
        from services.game_decryption_v5_service import V5_COACHING_VERSION
        stored_version = analysis.get("decryption_v5_version", 1)
        from services.game_review_planner import QUALITY_V2_FORMULA, SHADOW_FORMULA
        expected_review_formula = (
            QUALITY_V2_FORMULA
            if personalized_review_quality_v2_enabled()
            else SHADOW_FORMULA
        )
        stored_review_formula = (
            (analysis.get("game_teaching_plan") or {}).get("formula_id")
        )
        review_formula_stale = bool(
            review_access.enabled
            and stored_review_formula != expected_review_formula
            # Some games give no plan. Without this they are "outdated" again
            # the moment they are built, and the page never stops building.
            and analysis.get(review_build.PLAN_TRIED) != expected_review_formula
        )
        if analysis.get("decryption_v5_data") and (
            stored_version < V5_COACHING_VERSION or review_formula_stale
        ):
            logger.info(
                "[DECRYPTION V5] Outdated coaching/plan "
                f"v{stored_version}, formula={stored_review_formula!r} → "
                f"v{V5_COACHING_VERSION}, formula={expected_review_formula!r} "
                f"for {game_id}, building again"
            )
            # Saved until the new ones replace them, but not shown: a build
            # that dies must not cost the student the game's review.
            analysis["decryption_v5_data"] = None  # Force regeneration below
        
        # If V5 data exists, return it
        if analysis.get("decryption_v5_data"):
            # Get concepts that need acknowledgment
            concepts_to_acknowledge = []
            for move_data in analysis.get("decryption_v5_data", []):
                if move_data.get("needs_acknowledgment") and not move_data.get("already_acknowledged"):
                    if move_data.get("concept_id"):
                        concepts_to_acknowledge.append({
                            "concept_id": move_data["concept_id"],
                            "concept_type": move_data.get("concept_type"),
                            "move_number": move_data.get("move_number"),
                            "prompt": move_data.get("acknowledgment_prompt")
                        })

            # [PART B] Enrich with active training plan context
            # Check each move against active training plans
            active_plans = await db.user_coaching_prescriptions.find({
                "user_id": user.user_id,
                "status": "active"
            }).to_list(None)

            # Map plan_id → training_plan details
            plan_map = {}
            for plan in active_plans:
                plan_doc = await db.training_plans.find_one({"plan_id": plan.get("plan_id")})
                if plan_doc:
                    plan_map[plan.get("plan_id")] = {
                        "plan_id": plan.get("plan_id"),
                        "plan_name": plan_doc.get("name"),
                        "cognitive_gap": plan_doc.get("cognitive_gap"),
                        "description": plan_doc.get("description")
                    }

            # Enrich decryption_v5_data with training plan links
            enriched_data = []
            personalized_enriched_data = []
            for move_data in analysis.get("decryption_v5_data", []):
                enriched_move = dict(move_data)
                # Stored Phase 5 contracts are projected separately only
                # when the server flag is enabled. They never leak into the
                # legacy move payload.
                enriched_move.pop("teachable_event", None)
                enriched_move.pop("reflection_prompt", None)

                # Check if this move's cognitive_gap matches any active training plan
                move_gap = move_data.get("cognitive_gap")
                related_plans = []

                if move_gap and move_data.get("is_user_move"):  # Only show for user's mistakes
                    for plan_info in plan_map.values():
                        if plan_info["cognitive_gap"] == move_gap:
                            related_plans.append({
                                "plan_id": plan_info["plan_id"],
                                "plan_name": plan_info["plan_name"],
                                "description": plan_info["description"]
                            })

                # Board Geometry was wired into Game Review on 2026-09-15 and
                # taken back out on 2026-09-29. Mohit, on the Bg5 card of
                # d75acb09: "i first need this shape thing removed, it's not
                # doing anything there, okay?"
                #
                # He is right twice. The block said "The queen on d1, knight on
                # f3, and pawn on g4 share one line" -- the d1-e2-f3-g4 DIAGONAL
                # -- while the board drew a vertical red line down the d-file,
                # so the picture contradicted its own sentence. And even read
                # charitably it names a shape instead of the thing that lost the
                # game: the queen on d1 was the only defender of the knight on
                # f3, so trading queens drops the knight.
                #
                # Nothing is deleted. board_geometry_service still powers the
                # /training/geometry lessons and PWC moments; only the review
                # card stops carrying it, because a card gets ONE thing to say
                # and this was not it.

                # Add training context
                if related_plans:
                    enriched_move["related_training_plans"] = related_plans
                    logger.info(f"[GAME-REVIEW] Move {move_data.get('move_number')} ({move_gap}) matches {len(related_plans)} active training plan(s)")

                # Candidate comparisons belong only to the personalized
                # presentation. Keeping a separate projection prevents the
                # validation control from receiving the new content through
                # the shared stored move document.
                personalized_move = dict(enriched_move)
                try:
                    from services.candidate_caption_evidence import (
                        VISIBLE_FLAG as candidate_visible_flag,
                        candidate_experience_allowed,
                    )
                    # Kill switch AND per-account enrollment. The except below
                    # already fails closed, and so does the resolver itself.
                    if not await candidate_experience_allowed(
                        db, user.user_id, candidate_visible_flag
                    ):
                        personalized_move.pop("candidate_comparison", None)
                except Exception:
                    # The feature is an additive teaching surface. A missing
                    # flag owner or malformed environment must fail closed.
                    personalized_move.pop("candidate_comparison", None)
                personalized_enriched_data.append(personalized_move)
                enriched_move.pop("candidate_comparison", None)
                enriched_data.append(enriched_move)

            # Every mistake and blunder in the game, both sides, derived
            # from the same list being returned -- so the section can never
            # disagree with the cards next to it.
            try:
                from services.game_summary_service import build_move_scoreboard
                move_scoreboard = build_move_scoreboard(enriched_data)
            except Exception:
                logger.exception("move scoreboard failed for %s", game_id)
                move_scoreboard = None

            legacy_response = {
                "decryption_data": enriched_data,
                "move_scoreboard": move_scoreboard,
                "status": "complete",
                "generated_at": analysis.get("decryption_v5_generated_at"),
                "concepts_to_acknowledge": concepts_to_acknowledge,
                "habits_report": analysis.get("habits_report"),
                # CCT discipline narrative — null when no signal worth
                # surfacing (silence > filler per voice rules).
                "cct_narrative": analysis.get("cct_narrative"),
                # Voice layer (project_decryption_voice.md).
                # truth_line:        3-line headline (mutterable)
                # player_decryption: story / pattern / carry-forward (identity)
                # decryption_block:  Plan Decryption — board-grounded prose
                # All three null when the user won the game.
                "truth_line": analysis.get("truth_line"),
                "player_decryption": analysis.get("player_decryption"),
                "decryption_block": analysis.get("decryption_block"),
                # pattern_evidence: structured board geometry per pattern
                # (king square + exposed zone + threat arrows + caption)
                # for the visual evidence surface on the post-game page.
                "pattern_evidence": analysis.get("pattern_evidence"),
                # motif_blindspot: one deterministic, memory-carrying line --
                # the player's top recurring tactical pattern (fork/pin/
                # skewer/discovered/loose), anchored to this game when it
                # applies. Null when no weakness clears the bar (2026-08-07).
                "motif_blindspot": analysis.get("motif_blindspot"),
            }
            # Phase 2 is a pure, default-off projection. With the flag off,
            # the helper returns this exact object unchanged. With it on, it
            # only collects precomputed, authorized event contracts; this
            # route never infers chess meaning from caption text.
            from services.game_review_event_adapter import (
                maybe_attach_phase5_review_fields,
            )
            personalized_response = legacy_response
            if review_access.enabled:
                personalized_response = maybe_attach_phase5_review_fields(
                    legacy_response,
                    stored_moves=tuple(analysis.get("decryption_v5_data") or []),
                    stored_plan=analysis.get("game_teaching_plan"),
                    env={
                        FEATURE_FLAG: "true",
                        QUALITY_V2_FEATURE_FLAG: (
                            "true"
                            if personalized_review_quality_v2_enabled()
                            else "false"
                        ),
                    },
                )
                personalized_response["decryption_data"] = (
                    personalized_enriched_data
                )
                # docs/review_tap_reflection_scope.md: moments the board can
                # grade get the tap reflection. Board facts only, from this
                # game's stored rows; a failure keeps the button question.
                try:
                    from services.review_tap_reflection import (
                        attach_tap_moments,
                    )
                    attach_tap_moments(
                        personalized_response,
                        tuple(analysis.get("decryption_v5_data") or []),
                    )
                except Exception as tap_exc:
                    logger.warning(
                        "[review-tap] attach failed for %s: %s", game_id, tap_exc
                    )
                    personalized_response["tap_moments"] = []
            response = (
                personalized_response
                if presentation_mode == ReviewPresentationMode.PERSONALIZED
                else legacy_response
            )
            if response.get("game_teaching_plan"):
                try:
                    from services.review_reflection_service import (
                        public_reflection_history,
                    )
                    reflection_documents = await db.reflection_sessions.find(
                        {
                            "user_id": user.user_id,
                            "game_id": game_id,
                            "reflection_kind": "game_review_event",
                        },
                        {
                            "_id": 0,
                            "event.event_id": 1,
                            "response.prompt_id": 1,
                            "response.selected_option_id": 1,
                            "response.answered_before_reveal": 1,
                        },
                    ).to_list(length=None)
                    response["reflection_responses"] = (
                        public_reflection_history(reflection_documents)
                    )
                    from services.review_tap_reflection import (
                        KIND as TAP_KIND,
                        public_tap_history,
                    )
                    tap_documents = await db.reflection_sessions.find(
                        {
                            "user_id": user.user_id,
                            "game_id": game_id,
                            "reflection_kind": TAP_KIND,
                        },
                        {"_id": 0, "event.event_id": 1, "response": 1},
                    ).to_list(length=None)
                    response["tap_responses"] = public_tap_history(tap_documents)
                except Exception as reflection_history_exc:
                    logger.warning(
                        "[personalized-review] reflection history failed: %s",
                        reflection_history_exc,
                    )
                    response["reflection_responses"] = []
            if review_access.comparison_allowed:
                from services.game_review_validation_service import (
                    VALIDATION_COLLECTION,
                    public_validation_packet,
                )
                active_plan_id = (
                    (response.get("game_teaching_plan") or {}).get("plan_id")
                    if presentation_mode == ReviewPresentationMode.PERSONALIZED
                    else None
                )
                existing_submission = await db[VALIDATION_COLLECTION].find_one(
                    {
                        "reviewer_user_id": user.user_id,
                        "game_id": game_id,
                        "presentation_variant": active_variant,
                        "source_v5_version": analysis.get("decryption_v5_version", 1),
                        "plan_id": active_plan_id,
                    },
                    {"_id": 0},
                )
                response["review_validation"] = public_validation_packet(
                    active_variant=active_variant,
                    personalized_available=bool(
                        personalized_response.get("game_teaching_plan")
                    ),
                    existing_submission=existing_submission,
                )
            from services.phase8_release_evidence import record_phase8_reach_event
            routed_events = response.get("teachable_events") or []
            authorized_events = [
                event
                for event in routed_events
                if isinstance(event, dict)
                and (event.get("display") or {}).get("authorized") is True
            ]
            await record_phase8_reach_event(
                db,
                user.user_id,
                step="review_served",
                source_id=game_id,
                metadata={
                    "authorized_event_count": len(authorized_events),
                    "outcome": (
                        "authorized_event"
                        if authorized_events
                        else "no_authorized_event"
                    ),
                },
            )
            return response
        
        # Start background generation. `result` and `termination` feed the
        # end-of-game words: without them every game read as "*" / "unknown",
        # so a won game got the "why you lost" texts and a time loss was never
        # seen (182 of 242 won games, 41 of 42 time losses, local cohort).
        game = await db.games.find_one(
            {"game_id": game_id},
            {"_id": 0, "pgn": 1, "user_color": 1, "user_plays_as": 1,
             "result": 1, "termination": 1}
        )
        
        if game:
            # One build at a time, and a dead one is taken over.
            state, build_token = await review_build.claim(
                db, game_id, V5_COACHING_VERSION, again=try_again)
            if state == "failed":
                return {
                    "decryption_data": None,
                    "status": "failed",
                    "error": review_build.FAILED_WORDS,
                }
            if state == "building":
                return {
                    "decryption_data": None,
                    "status": "generating",
                    "message": review_build.BUILDING_WORDS,
                }
            # After the claim: a waiting page asks every five seconds, and the
            # whole row is large.
            full_analysis = await db.game_analyses.find_one(
                {"game_id": game_id}, {"_id": 0}
            ) or {}
            
            import asyncio
            
            async def _background_generate_v5():
                try:
                    from services.game_decryption_v5_service import generate_game_decryption_v5
                    
                    # The student whose game it is, not whoever opened it. A
                    # reviewer may open any game, and the cards are saved: built
                    # as the reviewer's, they carried the reviewer's rating and
                    # habits, and the game was counted in the reviewer's profile.
                    owner_id = full_analysis.get("user_id") or user.user_id
                    user_color = game.get("user_color") or game.get("user_plays_as", "white")
                    pgn = game.get("pgn", "")
                    move_evaluations = full_analysis.get("stockfish_analysis", {}).get("move_evaluations", [])
                    
                    # 2026-06-06 fix: pass game_id so authored_caption_overrides
                    # lookup actually runs. Previously omitted → game_id defaulted
                    # to None → override block silently skipped on every regen
                    # (bug confirmed via fb_4899b11157fa Nbd7 case where the
                    # override row existed in mongo but never reached the
                    # stored caption). See feedback_query_engine_before_authoring.
                    _game_teaching_plan = {}
                    decryption_data = await generate_game_decryption_v5(
                        pgn, user_color, move_evaluations, owner_id, db,
                        game_id=game_id,
                        game_teaching_plan_output=_game_teaching_plan,
                        persist_learning_side_effects=False,
                        allow_llm_polish=False,
                    )
                    
                    if decryption_data:
                        # Phase 5: surface CCT discipline as a top-level
                        # narrative line. When the analyzer detected
                        # held-initiative-after-miss segments OR a
                        # strong CCT streak, the line celebrates that
                        # specifically. When no CCT signal, returns None
                        # and the field stays empty — frontend treats
                        # null as "don't render."
                        cct_narrative = None
                        try:
                            from services.cct_voice import game_review_cct_line
                            cct_narrative = game_review_cct_line(
                                full_analysis.get("cct"),
                                full_analysis.get("cct_held_initiative"),
                            )
                        except Exception as cct_voice_err:
                            logger.warning(f"CCT narrative failed (non-fatal): {cct_voice_err}")

                        # Motif blind-spot callout (2026-08-07) -- the
                        # player's top recurring tactical pattern (fork/
                        # pin/skewer/discovered/loose), from the existing
                        # two-sided motif_profile, anchored to this game
                        # when it applies. Same null-safe convention as
                        # cct_narrative: None means "don't render."
                        motif_blindspot = None
                        try:
                            from services.motif_profile_service import build_motif_blindspot_callout
                            _mp_doc = await db.player_profiles.find_one(
                                {"user_id": owner_id},
                                {"_id": 0, "motif_profile": 1, "games_analyzed_count": 1},
                            )
                            if _mp_doc:
                                motif_blindspot = build_motif_blindspot_callout(
                                    _mp_doc.get("motif_profile"),
                                    _mp_doc.get("games_analyzed_count") or 0,
                                    move_evaluations,
                                )
                        except Exception as motif_err:
                            logger.warning(f"Motif blind-spot callout failed (non-fatal): {motif_err}")

                        # Generate habits analysis for the game
                        habits_report = None
                        try:
                            from services.player_habits_service import analyze_game_habits, count_game_once
                            
                            # Build move_history from decryption data for habits analysis
                            move_history_for_habits = []
                            for md in decryption_data:
                                if md.get("is_user_move"):
                                    move_history_for_habits.append({
                                        "by": "player",
                                        "move": md.get("move_san"),
                                        "time_spent": md.get("time_spent", 0),
                                        "evaluation": md.get("severity", "good"),
                                        "fen_before": md.get("fen_before")
                                    })
                            
                            habits_report = analyze_game_habits(
                                move_history=move_history_for_habits,
                                evaluations=move_evaluations,
                                behavior_events=[],
                                user_color=user_color
                            )
                            
                            # Once per game, however often it is rebuilt
                            if habits_report:
                                await count_game_once(db, owner_id, game_id, habits_report)
                        except Exception as e:
                            logger.warning(f"Habits analysis failed (non-critical): {e}")
                        
                        # Truth line + Decryption block for the post-game
                        # screen. Orchestrator handles user-won skip,
                        # scenario classification, LLM call + validation
                        # + retry + fallback. Failure here is non-critical.
                        truth_line = None
                        player_decryption = None
                        decryption_block = None
                        pattern_evidence = None
                        try:
                            from services.decryption_voice.orchestrator import generate_post_game_voice
                            truth_line, player_decryption, decryption_block, pattern_evidence = await generate_post_game_voice(
                                decryption_v5_data=decryption_data,
                                move_evaluations=move_evaluations,
                                game_id=game_id,
                                game_result=game.get("result", "*") or "*",
                                user_color=user_color,
                                termination=game.get("termination", "unknown"),
                                accuracy=full_analysis.get("stockfish_analysis", {}).get("accuracy", 0),
                            )
                        except Exception as voice_err:
                            logger.warning(
                                f"[DECRYPTION] Voice orchestration failed (non-critical): {voice_err}"
                            )

                        saved = await review_build.save(
                            db, game_id, build_token,
                            {
                                "decryption_v5_data": decryption_data,
                                "decryption_v5_generated_at": datetime.now(timezone.utc).isoformat(),
                                "decryption_v5_version": V5_COACHING_VERSION,
                                # Never blank a saved report: it is also the
                                # mark that this game has been counted.
                                **({"habits_report": habits_report} if habits_report else {}),
                                "cct_narrative": cct_narrative,
                                "motif_blindspot": motif_blindspot,
                                "truth_line": truth_line,
                                "player_decryption": player_decryption,
                                "decryption_block": decryption_block,
                                "pattern_evidence": pattern_evidence,
                                review_build.PLAN_TRIED: expected_review_formula,
                                **(
                                    {"game_teaching_plan": _game_teaching_plan}
                                    if _game_teaching_plan else {}
                                ),
                            },
                            # The old plan quotes the old cards.
                            unset=() if _game_teaching_plan else ("game_teaching_plan",),
                        )
                        if not saved:
                            logger.info(f"[DECRYPTION V5] A newer build has {game_id}; this one is dropped")
                            return
                        logger.info(f"[DECRYPTION V5] Background generation complete for {game_id}")
                        
                        # Compute and store game summary for Lab list
                        try:
                            from services.game_summary_service import compute_and_store_summary
                            await compute_and_store_summary(db, game_id, owner_id)
                        except Exception as summary_err:
                            logger.warning(f"[GAME SUMMARY] Failed to compute summary: {summary_err}")
                    else:
                        # The builder catches its own errors and returns nothing.
                        logger.error(f"[DECRYPTION V5] No cards built for {game_id}")
                        await review_build.failed(
                            db, game_id, build_token, V5_COACHING_VERSION)
                except Exception as e:
                    logger.error(f"[DECRYPTION V5] Background generation failed: {e}")
                    import traceback
                    traceback.print_exc()
                    await review_build.failed(
                        db, game_id, build_token, V5_COACHING_VERSION)
            
            review_build.keep(asyncio.create_task(_background_generate_v5()))
            
            return {
                "decryption_data": None,
                "status": "generating",
                "message": review_build.BUILDING_WORDS,
            }
        
        return {
            "error": "Game data not available for V5 analysis.",
            "decryption_data": None
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error getting game decryption V5: {e}")
        import traceback
        traceback.print_exc()
        return {"error": str(e), "decryption_data": None}


@router.get("/why/{game_id}/{move_number}")
async def get_move_why(
    game_id: str,
    move_number: int,
    san: Optional[str] = Query(default=None),
    opponent: bool = Query(default=False),
    user: User = Depends(get_current_user),
):
    """Work out, on demand, why one move was a mistake.

    This is the only coaching path allowed to take seconds, because it is
    the only one behind a button. That budget is what lets us ask the
    engine for several good moves and keep one we can actually explain,
    instead of taking its single best move and inventing a reason for it.

    `found: false` is a real, intended answer. The caller shows the board
    facts and says we cannot explain this one. It must never fall back to
    a generated sentence -- that fallback is the bug this endpoint exists
    to remove.
    """
    global db

    from services.why_on_demand import (
        CANDIDATE_COUNT,
        CANDIDATE_DEPTH,
        explain,
    )

    game = await db.games.find_one(
        {"game_id": game_id, **user_scope_filter(user)},
        {"_id": 0, "game_id": 1},
    )
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")

    analysis = await db.game_analyses.find_one(
        {"game_id": game_id},
        {"_id": 0,
         "stockfish_analysis.move_evaluations": 1,
         "stockfish_analysis.opponent_move_evaluations": 1,
         "decryption_v5_data.move_number": 1,
         "decryption_v5_data.move_san": 1,
         "decryption_v5_data.is_user_move": 1,
         "decryption_v5_data.caption": 1,
         "decryption_v5_data.caption_arrows": 1,
         "decryption_v5_data.card_reason": 1},
    )
    _sf = (analysis or {}).get("stockfish_analysis") or {}

    # Their mistakes get the same button as ours.
    #
    # Mohit 2026-10-28: "for move from both sides, inaccuracy, mistakes or
    # blunders". This endpoint read only move_evaluations and then filtered
    # `not is_opponent_move` on top, so asking about their move returned
    # "Move not analysed" -- the only on-demand explanation in the product
    # could never speak about half the moves in the game.
    #
    # Which side is an argument, never a guess: both sides share a move
    # number, and at move 5 both may have played "O-O", so inferring the
    # side from the SAN would explain the wrong move on exactly the
    # positions where it matters.
    evaluations = (_sf.get("opponent_move_evaluations") if opponent
                   else _sf.get("move_evaluations")) or []

    # move_number alone is NOT a key. Measured on 300 games: 31 of them
    # (10%) carry a duplicate move_number among the user's evaluations,
    # so first-match-wins would explain a different move than the card
    # the player clicked -- silently, and only on some games.
    candidates_for_move = [
        m for m in evaluations
        if m.get("move_number") == move_number
        and bool(m.get("is_opponent_move")) == bool(opponent)
    ]
    target = None
    if san:
        target = next(
            (m for m in candidates_for_move if m.get("move") == san), None)
    if target is None:
        if san and len(candidates_for_move) > 1:
            # Ambiguous and the move we were asked about is not here:
            # refuse rather than explain the wrong move.
            raise HTTPException(status_code=404, detail="Move not analysed")
        target = candidates_for_move[0] if candidates_for_move else None
    if not target:
        raise HTTPException(status_code=404, detail="Move not analysed")

    fen_before = target.get("fen_before")
    played_san = target.get("move")
    if not fen_before or not played_san:
        return {"found": False, "reason": "no_position"}

    # The card already gave its reason; the Why must be that reason. A proved
    # one answers straight away. A live answer about something else gives way to
    # what is certainly true, the better move and its line
    # (services/card_reason.py), and is logged: that list is what to fix next.
    from services import card_reason
    card = next(
        (c for c in ((analysis or {}).get("decryption_v5_data") or [])
         if isinstance(c, dict) and c.get("move_number") == move_number
         and c.get("move_san") == played_san
         and bool(c.get("is_user_move")) != bool(opponent)), None) or {}
    card_caption = (card.get("caption") or "").strip()
    _better = target.get("best_move")

    async def _if_it_agrees(answer: dict) -> dict:
        if opponent or not card_caption or card_reason.same_reason(
                card_caption, answer.get("text"),
                played_san=played_san, best_san=_better):
            return answer
        logger.warning("[why_differs] %s", json.dumps({
            "game_id": game_id, "move_number": move_number, "played": played_san,
            "better": _better, "fen": fen_before, "card": card_caption,
            "why": answer.get("text")}, ensure_ascii=False))
        from services.why_queue import note_differs
        await note_differs(
            db, fen_before=fen_before, played_san=played_san, game_id=game_id,
            move_number=move_number, user_id=user.user_id, better=_better,
            card=card_caption, why=answer.get("text"))
        return {"found": False, "reason": "differs_from_card", "better_move": _better,
                "line": card_reason.better_line(
                    fen_before, _better, target.get("pv_after_best") or []),
                "move_number": move_number,
                "played_san": played_san, "fen_before": fen_before}

    async def _pair_better(answer: dict) -> dict:
        # "Better was X" sits under a reason about THEIR reply only when the board proves X stops
        # that reply (Step 3b; GAME_REVIEW_WHY_ISSUES.md item 2: "...forced to move away after b3.
        # Better was Nd7" never said why Nd7 stops b3). Not proved: X is not shown under it.
        if answer.get("direction") != "received" or not answer.get("better_move") \
                or not answer.get("move_san"):
            return answer

        def _check():
            from services.why_on_demand import better_stops_reply
            from stockfish_service import StockfishEngine
            with StockfishEngine(threads=1) as engine:
                return better_stops_reply(engine, fen_before, answer["better_move"], answer["move_san"],
                                          depth=CANDIDATE_DEPTH, mover_is_user=not opponent)
        try:
            proof = await asyncio.to_thread(_check)
        except Exception:                               # noqa: BLE001 - unproved, never a guess
            logger.exception("why: better-move proof failed for %s move %s", game_id, move_number)
            proof = None
        if proof:
            answer["better_reason"] = proof["text"]
        else:
            answer["unproved_better_move"] = answer.pop("better_move")
        return answer

    _proved_why = (card.get("card_reason") or {}).get("why")
    if _proved_why:
        return card_reason.why_answer(
            _proved_why, arrows=card.get("caption_arrows"), played_san=played_san,
            best_san=_better, move_number=move_number, fen_before=fen_before)

    import asyncio

    # The rating decides the class a gap earns (rating_resolver is the single
    # table) and is told to the words model. Never fatal.
    rating = None
    try:
        from services.rating_resolver import resolve_coaching_rating
        rating = (await resolve_coaching_rating(db, user.user_id)).get("rating")
    except Exception:                                   # noqa: BLE001
        logger.debug("why: rating unavailable for %s", game_id, exc_info=True)

    async def _after_nothing_found(out: dict) -> dict:
        # Mohit 2026-11-02: a position the button cannot explain is queued and
        # studied later on his machine (services/why_queue.py, scope in
        # docs/why_queue_claude_scope.md). A published study comes back as
        # the answer; otherwise the card learns it is being studied. The live
        # engine's own `found: true` answers never pass through here.
        from services import why_queue
        return await why_queue.on_nothing_found(
            db, out, fen_before=fen_before, played_san=played_san, game_id=game_id,
            move_number=move_number, opponent=opponent, user_id=user.user_id,
            stored_best=target.get("best_move"), stored_class=target.get("evaluation"),
            rating=rating, differential=out.get("differential"))

    # Mohit 2026-10-31: the differential engine first (services/reasoning/
    # differential.py, through services/why_differential.py). It measures both
    # branches, explains a punished move backwards from the located reply and a
    # missed one from the better move's line. Default off; when it finds
    # nothing the path below runs exactly as before, so nothing is silenced.
    # A position already in the why queue is answered from the store: the live
    # engine found nothing for it before and would only repeat that (93.5 s on
    # 6.e5 of 2d86e1f9, past nginx's limit, so every click there was a 504).
    from services.why_queue import known_answer as _known_answer
    _known = await _known_answer(
        db, fen_before=fen_before, played_san=played_san, game_id=game_id,
        move_number=move_number, opponent=opponent, user_id=user.user_id)
    if _known is not None:
        return _known

    from services.why_differential import (
        NO_FALLBACK_REASONS,
        WHY_DIFFERENTIAL_ENABLED,
        explain as explain_differential,
        old_answer_contradicts_eval,
        old_answer_is_an_exchange,
        summary as differential_summary,
        to_response as differential_response,
    )
    differential = None
    if WHY_DIFFERENTIAL_ENABLED:
        try:
            differential = await asyncio.to_thread(
                explain_differential, fen_before, played_san,
                mover_is_user=not opponent, rating=rating,
                alternative_san=target.get("best_move"))
        except Exception:                               # noqa: BLE001
            logger.exception("why differential failed for %s move %s", game_id, move_number)
            differential = None
        if differential and differential.get("found"):
            result = differential_response(differential)
            result["move_number"] = move_number
            result["played_san"] = played_san
            result["fen_before"] = fen_before
            await _attach_words(result, result.get("facts"), rating=rating)
            return await _if_it_agrees(await _pair_better(result))
        if differential and differential.get("reason") in NO_FALLBACK_REASONS:
            # The differential has a verdict the old path would contradict:
            # the move is the engine's own choice, or the better move allows
            # the same thing. Say so, name the better move, add nothing.
            return await _after_nothing_found({
                "found": False, "reason": differential["reason"],
                "better_move": differential.get("better_move"),
                "differential": differential_summary(differential),
                "move_number": move_number, "played_san": played_san, "fen_before": fen_before})

    def _run():
        # Sync engine work, kept off the event loop. threads=1 is not a
        # performance setting: multi-threaded Stockfish returns a
        # different line run to run, so a reason shown twice would differ.
        import chess

        from stockfish_service import StockfishEngine

        from stockfish_service import PUNISHMENT_PV_PLIES

        with StockfishEngine(threads=1) as engine:
            board = chess.Board(fen_before)
            candidates = engine.get_candidate_lines(
                board, num=CANDIDATE_COUNT, depth=CANDIDATE_DEPTH)

            # A FRESH line after the played move, not the stored one.
            # Measured 2026-10-05 on 3,692 stored mistakes: 91.9% carry
            # exactly 4 plies and 0.5% reach the 12 the config asks for.
            # So the "what their reply collects" half of this feature was
            # reading four plies while the "what you missed" half got a
            # fresh twelve -- and the shape distribution I measured was
            # largely that asymmetry, not chess. The button already pays
            # for an engine; one more analyse on the post-move board is
            # marginal next to the eight candidates above it.
            played_line: list = []
            try:
                after = chess.Board(fen_before)
                after.push_san(played_san)
                played_line = engine.get_principal_variation(
                    after, depth=CANDIDATE_DEPTH,
                    pv_length=PUNISHMENT_PV_PLIES)
            except Exception:
                logger.exception(
                    "fresh post-move line failed for %s move %s; "
                    "falling back to the stored PV", game_id, move_number)
                played_line = []

        return explain(
            fen_before,
            played_san,
            played_line or (target.get("pv_after_played") or []),
            candidates,
            cp_loss=target.get("cp_loss"),
            # Whose move this is, from the same flag that chose which
            # evaluation array to read. Without it every pronoun on an
            # opponent's card was inverted -- "your queen on d7 has no safe
            # square left" about the opponent's own queen -- on 20 of the 20
            # checkable answers in a 320-position audit.
            mover_is_user=not opponent,
        )

    try:
        result = await asyncio.to_thread(_run)
    except Exception:
        logger.exception("why-on-demand failed for %s move %s",
                         game_id, move_number)
        return {"found": False, "reason": "engine_error"}

    if result and differential is not None and (
            old_answer_is_an_exchange(fen_before, played_san, result)
            or old_answer_contradicts_eval(differential, result)):
        # The old path's recapture framing ("exf5 wins your knight" after
        # Nxf5) is true from the position after the move and wrong for the
        # reader; a material claim on an inaccuracy contradicts the engine.
        result = None

    if not result:
        out = {"found": False, "reason": "no_explainable_candidate",
               "move_number": move_number, "played_san": played_san, "fen_before": fen_before}
        if differential is not None:
            # The engine's choice is still a true thing to show when no
            # mechanism was found; the card names it and says no more.
            out["differential"] = differential_summary(differential)
            out["better_move"] = differential.get("better_move")
        return await _after_nothing_found(out)

    result["move_number"] = move_number
    result["played_san"] = played_san
    result["fen_before"] = fen_before
    result["engine"] = "on_demand"
    if differential is not None:
        result["differential"] = differential_summary(differential)
        result.setdefault("better_move", differential.get("better_move"))
    # The same words model for the resolver's finding, from its own facts.
    punishment = result.get("punishment")
    if punishment:
        from types import SimpleNamespace

        from services.why_words import build_facts as build_resolver_facts
        facts = build_resolver_facts(SimpleNamespace(**punishment), played_san,
                                     mover_is_user=not opponent)
        await _attach_words(result, facts, rating=rating)
    return await _if_it_agrees(await _pair_better(result))


async def _attach_words(result: dict, facts, *, rating) -> None:
    """Replace the template sentence with gpt-6-luna's when the words layer
    accepts it. The deterministic sentence is kept under `deterministic_text`
    and ships unchanged when the layer is off or refuses -- never silence.
    """
    from services import why_words
    if not facts:
        result["words"] = {"refused": "no facts"}
        return
    try:
        said = await why_words.write(facts, rating=rating)
    except Exception:                                   # noqa: BLE001
        logger.exception("why words failed")
        result["words"] = {"refused": "error"}
        return
    result["words"] = {"model": said.get("model"), "refused": said.get("refused")}
    if said.get("text"):
        result["deterministic_text"] = result.get("text")
        result["text"] = said["text"]


@router.post("/decryption/v5/{game_id}/validation-review")
async def submit_game_review_validation(
    game_id: str,
    request: GameReviewValidationRequest,
    user: User = Depends(get_current_user),
):
    """Store one private Phase 6 scorecard for an approved validator."""
    from services.game_review_contracts import (
        FEATURE_FLAG,
        QUALITY_V2_FEATURE_FLAG,
        ReviewContractViolation,
        ReviewPresentationMode,
        personalized_game_review_access,
        personalized_review_quality_v2_enabled,
    )
    from services.game_review_event_adapter import (
        maybe_attach_phase5_review_fields,
    )
    from services.game_review_validation_service import (
        VALIDATION_COLLECTION,
        blind_variant_modes,
        build_validation_review_document,
        public_validation_submission,
        resolve_blind_variant,
        store_validation_review,
    )

    user_doc = await db.users.find_one(
        {"user_id": user.user_id},
        {"_id": 0, "feature_flags.personalized_game_review_coach": 1},
    ) or {}
    access = personalized_game_review_access(user_doc)
    try:
        variant = resolve_blind_variant(
            comparison_allowed=access.comparison_allowed,
            requested_variant=request.presentation_variant,
        )
        mode = blind_variant_modes(user.user_id, game_id)[variant]
    except ReviewContractViolation as exc:
        status_code = 400 if "unknown" in str(exc) else 403
        raise HTTPException(status_code=status_code, detail=str(exc))

    validation_game = await db.games.find_one(
        {"game_id": game_id, **user_scope_filter(user)},
        {"_id": 0, "game_id": 1},
    )
    if not validation_game:
        raise HTTPException(status_code=404, detail="Game not found")

    analysis = await db.game_analyses.find_one(
        {"game_id": game_id},
        {
            "_id": 0,
            "decryption_v5_version": 1,
            "decryption_v5_data": 1,
            "game_teaching_plan": 1,
        },
    )
    if not analysis or not analysis.get("decryption_v5_data"):
        raise HTTPException(status_code=404, detail="Game review not found")

    plan_id = None
    if mode == ReviewPresentationMode.PERSONALIZED:
        projected = maybe_attach_phase5_review_fields(
            {"decryption_data": []},
            stored_moves=tuple(analysis.get("decryption_v5_data") or []),
            stored_plan=analysis.get("game_teaching_plan"),
            env={
                FEATURE_FLAG: "true",
                QUALITY_V2_FEATURE_FLAG: (
                    "true"
                    if personalized_review_quality_v2_enabled()
                    else "false"
                ),
            },
        )
        plan_id = (projected.get("game_teaching_plan") or {}).get("plan_id")
        if not plan_id:
            raise HTTPException(
                status_code=409,
                detail="This game has no complete verified personalized review",
            )

    try:
        document = build_validation_review_document(
            reviewer_user_id=user.user_id,
            game_id=game_id,
            presentation_variant=variant,
            presentation_mode=mode.value,
            ratings=request.ratings,
            notes=request.notes,
            source_v5_version=analysis.get("decryption_v5_version", 1),
            plan_id=plan_id,
        )
    except ReviewContractViolation as exc:
        raise HTTPException(status_code=422, detail=str(exc))

    stored = await store_validation_review(
        db[VALIDATION_COLLECTION],
        document,
    )
    return {
        "success": True,
        "submission": public_validation_submission(stored),
    }


@router.get("/decryption/gold/{game_id}")
async def get_game_gold_captions(
    game_id: str,
    user: User = Depends(get_current_user),
):
    """TESTER tool: per-move Claude GOLD captions for side-by-side evaluation on the
    game-review UI. Reads pre-baked gold from the SEPARATE gold_tester_captions
    store (kept apart from authored_caption_overrides so it never masks the served
    caption). Returns a map keyed by "{move_number}:{move_san}" so the frontend can
    show the gold next to the served caption. Empty for un-gold-baked games.

    Defect fix (2026-08-05 residency review): this had zero access control
    beyond being logged in -- any authenticated user opening a game that
    happened to be gold-baked would see internal tester-comparison UI.
    Confirmed live, not hypothetical: one real, non-admin user's game
    already had gold_tester_captions data attached. Gated to
    reviewer/admin now, same check subscription_service.py already uses."""
    global db
    user_doc = await db.users.find_one({"user_id": user.user_id}, {"_id": 0, "role": 1, "is_reviewer": 1})
    if not (user_doc and (user_doc.get("role") == "super_admin" or user_doc.get("is_reviewer") is True)):
        return {"gold": {}, "prefs": {}, "count": 0}
    try:
        # gold_tester_captions is a SEPARATE store (not authored_caption_overrides) so the gold
        # is shown only in the tester panel and does NOT mask the served (distilled/R12) caption.
        rows = await db.gold_tester_captions.find(
            {"game_id": game_id},
            {"_id": 0, "move_number": 1, "move_san": 1, "caption": 1},
        ).to_list(length=400)
    except Exception as e:
        return {"gold": {}, "count": 0, "error": str(e)[:80]}
    gold = {f"{r.get('move_number')}:{r.get('move_san')}": r.get("caption") for r in rows if r.get("caption")}
    # prior tester preferences (which caption the reviewer liked) so the panel can
    # show the current pick.
    prefs = {}
    try:
        prows = await db.caption_preference.find(
            {"game_id": game_id}, {"_id": 0, "move_number": 1, "move_san": 1, "preference": 1}
        ).to_list(length=400)
        prefs = {f"{r.get('move_number')}:{r.get('move_san')}": r.get("preference") for r in prows}
    except Exception:
        prefs = {}
    return {"gold": gold, "prefs": prefs, "count": len(gold)}


class CaptionPreferenceRequest(BaseModel):
    game_id: str
    move_number: int
    move_san: str
    preference: str          # "system" | "gold" | "neither"
    note: Optional[str] = None


@router.post("/decryption/gold/prefer")
async def set_caption_preference(req: CaptionPreferenceRequest, user: User = Depends(get_current_user)):
    """TESTER tool: record which caption the reviewer prefers on a move (system vs gold),
    for side-by-side evaluation. Upserts into caption_preference; read back by the GET
    above + by the dev when discussing feedback."""
    global db
    user_doc = await db.users.find_one({"user_id": user.user_id}, {"_id": 0, "role": 1, "is_reviewer": 1})
    if not (user_doc and (user_doc.get("role") == "super_admin" or user_doc.get("is_reviewer") is True)):
        return {"ok": False, "error": "not authorized"}
    if req.preference not in ("system", "gold", "neither"):
        return {"ok": False, "error": "preference must be system|gold|neither"}
    await db.caption_preference.update_one(
        {"game_id": req.game_id, "move_number": req.move_number, "move_san": req.move_san},
        {"$set": {"preference": req.preference, "note": (req.note or "").strip() or None,
                  "user_id": getattr(user, "user_id", None)}},
        upsert=True,
    )
    return {"ok": True}


@router.get("/decryption/per-move/{game_id}")
async def get_per_move_captions(
    game_id: str,
    user: User = Depends(get_current_user),
):
    """Per-move captions for the game analysis UI.

    Sources from the V5 caption pipeline (extractor → rules → renderer,
    see docs/caption_pipeline_design.md). Every move record in
    decryption_v5_data carries a pre-rendered `caption` + `rule_name`
    pair; this endpoint just surfaces them as the contract the frontend
    already expects: {move_number, move_san, is_user_move, text, source}.

    Older `caption_for_move` (decryption_voice/per_move_caption.py) is
    retired here in favour of the new pipeline. Same contract, new
    bytes flowing through it. 1200-test voice, perspective-aware,
    eval-gated, mutual-line-safe.

    decryption_block.moments[] still overrides for critical-moment
    text — that layer is LLM-authored "story" voice and lives on its
    own. The frontend already prefers per-move over V5 narrative; this
    keeps the per-move slot intact and switches its source.
    """
    global db
    await require_game_access(db, user, game_id)
    analysis = await db.game_analyses.find_one(
        {"game_id": game_id},
        {
            "_id": 0,
            "game_id": 1,
            "decryption_v5_data": 1,
            "decryption_block": 1,
            "user_id": 1,
        },
    )
    if not analysis:
        raise HTTPException(status_code=404, detail="game_analyses not found")

    v5 = analysis.get("decryption_v5_data") or []
    if not v5:
        return {"captions": [], "total": 0, "version": 2}

    decryption_block = analysis.get("decryption_block") or {}
    moments_index = {}
    for m in (decryption_block.get("moments") or []):
        key = (m.get("move_number"), m.get("move_san"))
        moments_index[key] = m

    # The one move the game turned on, for a reader that has to choose ONE
    # of these captions to lead with (the live result card does). It is the
    # same function the game's story calls, so the two name the same move
    # rather than arguing: on the 60 analysed games of the account this was
    # measured on, 17 had a turning move and the move agreed in 17 of 17
    # (one differed in cp_loss alone, a mate score the two stores clamp
    # differently; the move was the same).
    #
    # It is computed from the per-move records ALREADY fetched above, not
    # from stockfish_analysis.move_evaluations, so this costs no second
    # read of a game_analyses document. The records carry is_user_move
    # where the evaluations carry is_opponent_move; the rows are relabelled
    # for the shared function rather than the function being loosened.
    turning_key = None
    try:
        from services.student_evidence import turning_move

        game_row = await db.games.find_one(
            {"game_id": game_id},
            {"_id": 0, "user_color": 1, "result": 1},
        ) or {}
        turned = turning_move(
            [dict(r, is_opponent_move=not bool(r.get("is_user_move"))) for r in v5],
            game_row.get("user_color") or "white",
            game_row.get("result") or "",
        )
        if turned:
            turning_key = (turned.get("move_number"), turned.get("move_san"))
    except Exception as exc:  # a missing turning move is normal, not an error
        logger.warning(f"turning move unavailable for {game_id}: {exc}")

    out_captions = []
    for rec in v5:
        san = rec.get("move_san")
        mn = rec.get("move_number")
        if not san or mn is None:
            continue

        is_user_move = bool(rec.get("is_user_move"))

        # Teaching cue and originating principle. Available on every
        # move record regardless of which override path the caption
        # text comes from. Frontend renders cue as a styled second
        # line under the diagnosis.
        principle_cue = (rec.get("principle_cue") or "").strip()
        principle_id = rec.get("principle_id_used")

        # TIER 3 shape-pattern fields (visual danger language). At most
        # one pattern per move; once-per-game suppression in V5 wiring.
        shape_pattern_id = rec.get("shape_pattern_id")
        shape_pattern_name = rec.get("shape_pattern_name")
        shape_pattern_desc = rec.get("shape_pattern_desc")
        shape_pattern_targets = rec.get("shape_pattern_targets") or []
        # 2026-06-06 fix (fb_96c28ed0b759): when a shape pattern's
        # description is empty (authored silence — see shape_patterns.py
        # comments on double_attack_line and weak_squares), the frontend
        # still rendered the bare NAME ("Aligned Pieces") as a label
        # with no body. Honor the authored silence — suppress name +
        # id when desc is empty so the frontend's conditional render
        # gate fails.
        if shape_pattern_desc is not None and not str(shape_pattern_desc).strip():
            shape_pattern_id = None
            shape_pattern_name = None
            shape_pattern_targets = []

        # What a reader needs to choose ONE caption out of a game's worth
        # of them, carried on every record whichever path wrote its text.
        # `severity_word` is the pipeline's own grading of the move, so a
        # move it already called fine is not offered as a finding; what it
        # cost and whether it turned the game rank the rest. All three
        # come off the record in hand — no extra query, no extra document.
        choosing = {
            "cp_loss": rec.get("cp_loss"),
            "severity_word": (rec.get("caption_severity_word") or "").strip().lower(),
            "turned_the_game": turning_key == (mn, san),
        }

        # LLM caption (new V5.1 backfill, written by scripts/backfill_llm_captions.py).
        # Wins over moments and the deterministic caption when present.
        # Field-presence semantics: if `caption_llm` is in the record at all,
        # this game has been backfilled — surface its text (which may be "",
        # an intentional silence on forced-recapture / no-teaching positions).
        if "caption_llm" in rec:
            llm_text = (rec.get("caption_llm") or "").strip()
            out_captions.append({
                "move_number": mn,
                "move_san": san,
                "is_user_move": is_user_move,
                "text": llm_text,
                "source": "llm_v1" if llm_text else "llm_silent",
                "principle_cue": principle_cue,
                "principle_id": principle_id,
                "shape_pattern_id": shape_pattern_id,
                "shape_pattern_name": shape_pattern_name,
                "shape_pattern_desc": shape_pattern_desc,
                "shape_pattern_targets": shape_pattern_targets,
                **choosing,
            })
            continue

        # decryption_block moments still win — LLM "critical moment"
        # voice is a separate surface coach-approved per-game.
        override = moments_index.get((mn, san))
        if override and override.get("text"):
            out_captions.append({
                "move_number": mn,
                "move_san": san,
                "is_user_move": is_user_move,
                "text": override["text"],
                "source": override.get("source") or "decryption_block",
                "principle_cue": principle_cue,
                "principle_id": principle_id,
                "shape_pattern_id": shape_pattern_id,
                "shape_pattern_name": shape_pattern_name,
                "shape_pattern_desc": shape_pattern_desc,
                "shape_pattern_targets": shape_pattern_targets,
                **choosing,
            })
            continue

        # New V5 caption pipeline. `caption` is "" when no rule fires
        # (honest silence per design doc §7). `rule_name` carries the
        # firing-rule debug label.
        caption_text = (rec.get("caption") or "").strip()
        rule_name = rec.get("rule_name") or "R_FALLBACK"

        out_captions.append({
            "move_number": mn,
            "move_san": san,
            "is_user_move": is_user_move,
            "text": caption_text,
            "source": rule_name if caption_text else "silent",
            "principle_cue": principle_cue,
            "principle_id": principle_id,
            "shape_pattern_id": shape_pattern_id,
            "shape_pattern_name": shape_pattern_name,
            "shape_pattern_desc": shape_pattern_desc,
            "shape_pattern_targets": shape_pattern_targets,
            **choosing,
        })

    return {
        "captions": out_captions,
        "total": len(out_captions),
        "version": 2,
    }


@router.get("/decryption/facts/{game_id}")
async def get_per_move_facts(
    game_id: str,
    user: User = Depends(get_current_user),
):
    """Raw per-move records for authoring. Returns decryption_v5_data
    array unmapped, so caption authors (Parth's round) can see exactly
    which facts the extractor produced for each move alongside the board.

    Different from /decryption/per-move/{game_id}:
      - per-move returns the RENDERED caption + cue (consumer surface).
      - facts returns the full per-move record (authoring surface).

    Used by GameDecryptionV5.jsx when ?show_facts=1 is set on the URL.
    """
    global db
    await require_game_access(db, user, game_id)
    analysis = await db.game_analyses.find_one(
        {"game_id": game_id},
        {"_id": 0, "game_id": 1, "decryption_v5_data": 1, "user_id": 1},
    )
    if not analysis:
        raise HTTPException(status_code=404, detail="game_analyses not found")

    v5 = analysis.get("decryption_v5_data") or []
    return {
        "game_id": game_id,
        "moves": v5,
        "total": len(v5),
    }


class ConceptAcknowledgmentRequest(BaseModel):
    concept_id: str


@router.post("/decryption/acknowledge")
async def acknowledge_concept(
    request: ConceptAcknowledgmentRequest,
    user: User = Depends(get_current_user)
):
    """
    Mark a concept as understood by the user.
    
    Called when user clicks "I understand" button on a coaching insight.
    This affects future coaching - the coach won't explain this concept
    in detail again, just briefly reference it.
    """
    global db
    
    try:
        from services.game_decryption_v5_service import acknowledge_concept as ack_concept
        
        success = await ack_concept(db, user.user_id, request.concept_id)
        
        if success:
            logger.info(f"User {user.user_id} acknowledged concept: {request.concept_id}")
            return {
                "success": True,
                "message": "Got it! I'll remember you understand this concept."
            }
        else:
            return {
                "success": False,
                "message": "Concept not found or already acknowledged."
            }
        
    except Exception as e:
        logger.error(f"Error acknowledging concept: {e}")
        return {"success": False, "error": str(e)}


@router.get("/concepts/acknowledged")
async def get_acknowledged_concepts(
    user: User = Depends(get_current_user)
):
    """
    Get all concepts the user has acknowledged understanding.

    This shows what the user has learned over time.
    """
    global db

    try:
        cursor = db.user_concept_understanding.find(
            {"user_id": user.user_id, "acknowledged": True},
            {"_id": 0, "concept_id": 1, "concept_type": 1, "concept_text": 1, "acknowledged_at": 1}
        )
        concepts = await cursor.to_list(100)

        # Group by type
        by_type = {
            "opening": [],
            "endgame": [],
            "tactical": [],
            "positional": []
        }

        for c in concepts:
            ct = c.get("concept_type", "positional")
            if ct in by_type:
                by_type[ct].append(c)

        return {
            "total": len(concepts),
            "by_type": by_type,
            "concepts": concepts
        }

    except Exception as e:
        logger.error(f"Error getting acknowledged concepts: {e}")
        return {"total": 0, "by_type": {}, "concepts": [], "error": str(e)}


@router.get("/principles-catalog")
async def get_principles_catalog():
    """Catalog of all central-pipeline principles with human names.

    Built 2026-06-05 for the InGameMasteryPanel — the panel needs to
    render PRINCIPLES_BY_ID[id].name for each concept_id without
    bundling the full catalog in the frontend. Small (~2KB / 33
    entries today), cacheable, no per-user logic.
    """
    try:
        from services.caption_principles import PRINCIPLES
        out = [{"id": p["id"], "name": p.get("name") or p["id"]} for p in PRINCIPLES]
        return {"total": len(out), "principles": out}
    except Exception as e:
        logger.exception(f"[principles-catalog] failed: {e}")
        return {"total": 0, "principles": [], "error": str(e)}


@router.get("/concepts/evidence/{concept_id}")
async def get_concept_evidence(concept_id: str, user: User = Depends(get_current_user)):
    """Per-concept evidence audit trail — MasteryPanel V2 evidence modal.

    Built 2026-06-06 per docs/mastery_panel_cleanup_scope.md V2 section.
    Returns the user's in-game moves where this concept fired (both
    clean and violated). Lets the user verify "the coach credited me
    on these moves" with the actual game + position + outcome.

    Sibling to /engine2/skill-evidence/{skill_id} which works on the
    SkillProgress namespace. This endpoint works on the
    user_concept_understanding namespace (the gate's data source).
    """
    global db
    try:
        from services.caption_principles import PRINCIPLES_BY_ID

        # Fetch the user_concept_understanding row + game metadata
        row = await db.user_concept_understanding.find_one(
            {"user_id": user.user_id, "concept_id": concept_id},
            {"_id": 0},
        )
        if not row:
            return {
                "concept_id": concept_id,
                "label": (PRINCIPLES_BY_ID.get(concept_id) or {}).get("name") or concept_id,
                "found": False,
                "evidence": [],
                "counts": {"clean": 0, "violated": 0, "total": 0},
            }

        # Walk the user's recent analyzed games (cap at 50) and pull out
        # moves where this concept_id fired. Cheap enough for the modal.
        cursor = db.games.find(
            {"user_id": user.user_id, "is_analyzed": True},
            {"_id": 0, "game_id": 1, "imported_at": 1, "date_played": 1,
             "opponent": 1, "white": 1, "black": 1, "user_color": 1,
             "result": 1, "platform": 1, "opening_name": 1},
        ).sort("imported_at", -1).limit(50)
        recent_games = await cursor.to_list(50)

        evidence = []
        VIOLATING = {"mistake", "blunder", "serious"}
        for g in recent_games:
            gid = g["game_id"]
            ga = await db.game_analyses.find_one(
                {"game_id": gid},
                {"_id": 0, "decryption_v5_data": 1},
            )
            if not ga:
                continue
            v5 = ga.get("decryption_v5_data") or []
            if not isinstance(v5, list):
                continue
            for rec in v5:
                if not isinstance(rec, dict):
                    continue
                if not rec.get("is_user_move"):
                    continue
                # Concept fires when any of these reference it
                refs = set()
                pid = rec.get("principle_id_used")
                if pid:
                    refs.add(pid)
                plan = rec.get("plan") or {}
                if isinstance(plan, dict):
                    cid = plan.get("concept_id")
                    if cid:
                        refs.add(cid)
                for p in rec.get("caption_facts_principles_violated") or []:
                    if isinstance(p, dict):
                        ppid = p.get("principle_id")
                        if ppid:
                            refs.add(ppid)
                if concept_id not in refs:
                    continue
                severity = rec.get("severity") or "good"
                outcome = "violated" if severity in VIOLATING else "clean"
                opponent_name = (
                    g.get("opponent")
                    or (g.get("black") if g.get("user_color") == "white" else g.get("white"))
                )
                evidence.append({
                    "game_id": gid,
                    "move_number": rec.get("move_number"),
                    "move_san": rec.get("move_san"),
                    "fen_before": rec.get("fen_before"),
                    "fen_after": rec.get("fen_after"),
                    "outcome": outcome,
                    "severity": severity,
                    "cp_loss": rec.get("cp_loss") or 0,
                    "opponent": opponent_name,
                    "date_played": g.get("date_played") or g.get("imported_at"),
                    "result": g.get("result"),
                    "platform": g.get("platform"),
                    "opening_name": g.get("opening_name"),
                })
                if len(evidence) >= 30:
                    break
            if len(evidence) >= 30:
                break

        # Sort: most recent + clean first
        evidence.sort(key=lambda e: (
            0 if e["outcome"] == "clean" else 1,
            -(int(_iso_to_ts(e.get("date_played")) or 0)),
        ))

        clean_count = sum(1 for e in evidence if e["outcome"] == "clean")
        violated_count = sum(1 for e in evidence if e["outcome"] == "violated")

        return {
            "concept_id": concept_id,
            "label": (PRINCIPLES_BY_ID.get(concept_id) or {}).get("name") or concept_id,
            "found": True,
            "mastered_at": row.get("mastered_at"),
            "last_violation_at": row.get("last_violation_at"),
            "streak_clean": row.get("streak_clean", 0),
            "clean_games_total": row.get("clean_games_total", 0),
            "violations_total": row.get("violations_total", 0),
            "evidence": evidence,
            "counts": {
                "clean": clean_count,
                "violated": violated_count,
                "total": len(evidence),
            },
        }

    except Exception as e:
        logger.exception(f"[concepts/evidence/{concept_id}] failed: {e}")
        return {"concept_id": concept_id, "evidence": [], "error": str(e)}


def _iso_to_ts(s):
    """Helper: parse ISO date string to unix timestamp for sorting."""
    if not s:
        return 0
    try:
        from datetime import datetime
        if isinstance(s, str):
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
        else:
            dt = s
        return dt.timestamp()
    except Exception:
        return 0


@router.post("/concepts/demote/{concept_id}")
async def demote_concept(concept_id: str, user: User = Depends(get_current_user)):
    """User-triggered honest demotion — MasteryPanel V2 demote button.

    Built 2026-06-06 per docs/mastery_panel_cleanup_scope.md V2 section.
    Mirror of /engine2/skill-demote but for the user_concept_understanding
    namespace. When the user clicks "I don't really get this" on a
    demonstrated row, this clears the mastered_at stamp and resets the
    streak — surfacing the concept for fresh coaching attention.

    NOT a destructive operation: clean_games_total / violations_total
    history is preserved. Only the mastery STAMP is removed.
    """
    global db
    try:
        result = await db.user_concept_understanding.update_one(
            {"user_id": user.user_id, "concept_id": concept_id},
            {"$set": {
                "mastered_at": None,
                "acknowledged": False,
                "streak_clean": 0,
                "demoted_at": (await _now_iso_str()),
                "demoted_by_user": True,
            }},
        )
        if result.matched_count == 0:
            return {"success": False, "error": "concept_id not found for this user"}
        return {"success": True, "concept_id": concept_id, "demoted": True}
    except Exception as e:
        logger.exception(f"[concepts/demote/{concept_id}] failed: {e}")
        return {"success": False, "error": str(e)}


async def _now_iso_str():
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat()


@router.get("/concepts/mastery-detail")
async def get_mastery_detail(user: User = Depends(get_current_user)):
    """
    Per-concept mastery + the PWC Mastery Gate's verdict on each.

    Built 2026-06-05 to close the visibility gap on the gate Mohit just
    shipped. Returns every user_concept_understanding row with the
    gate's classification (mastered / slipping / learning) computed
    using the same logic the live coaching path uses. Useful as a
    debugging surface AND as a "what does the coach think I know"
    transparency view.

    2026-06-05 filter: only LIVE-namespace concepts are returned.
    `golden_*` and lowercase v5-plan-namespace rows (knight_fork,
    piece_without_purpose, etc.) are filtered out — they're from a
    deprecated taxonomy that the central pipeline doesn't emit
    anymore. They had `mastered_at` stamped by the 2026-06-04 backfill
    only because rows existed, not because the user demonstrated
    mastery. Surfacing them in the UI was misleading. The gate is
    already safe — PWC writes only TAC_/OP_/MID_/END_/DEF_/STR_
    concept_keys, so dead-namespace IDs never reach gate_decision in
    the live path.
    """
    global db
    try:
        from services.pwc_skill_gate import (
            get_concept_mastery_state,
            gate_decision_for_concept,
            SLIPPING_N_GAMES,
        )

        # LIVE namespace = central-pipeline prefixed IDs only. Anything
        # not matching is from the deprecated v5-plan taxonomy.
        LIVE_PREFIXES = ("TAC_", "OP_", "MID_", "END_", "DEF_", "STR_")

        cursor = db.user_concept_understanding.find(
            {"user_id": user.user_id},
            {"_id": 0, "concept_id": 1, "concept_type": 1,
             "mastered_at": 1, "last_violation_at": 1,
             "streak_clean": 1, "violations_total": 1,
             "clean_games_total": 1, "shown_count": 1},
        )
        rows = await cursor.to_list(500)

        out = []
        skipped_dead = 0
        for r in rows:
            cid = r.get("concept_id") or ""
            if not any(cid.startswith(p) for p in LIVE_PREFIXES):
                skipped_dead += 1
                continue
            state = await get_concept_mastery_state(db, user.user_id, cid)
            decision = gate_decision_for_concept(state, cid)
            out.append({
                "concept_id": cid,
                "concept_type": r.get("concept_type") or "general",
                "mastery_state": state,
                "gate_decision": decision["decision"],
                "mastered_at": r.get("mastered_at"),
                "last_violation_at": r.get("last_violation_at"),
                "streak_clean": r.get("streak_clean", 0),
                "violations_total": r.get("violations_total", 0),
                "clean_games_total": r.get("clean_games_total", 0),
            })

        out.sort(
            key=lambda c: (
                {"mastered": 0, "slipping": 1, "learning": 2, "unseen": 3}.get(
                    c["mastery_state"], 4
                ),
                -(c.get("clean_games_total") or 0),
            )
        )

        summary = {
            "total": len(out),
            "mastered": sum(1 for c in out if c["mastery_state"] == "mastered"),
            "slipping": sum(1 for c in out if c["mastery_state"] == "slipping"),
            "learning": sum(1 for c in out if c["mastery_state"] == "learning"),
            "slipping_window_games": SLIPPING_N_GAMES,
            "dead_namespace_skipped": skipped_dead,
        }

        return {"summary": summary, "concepts": out}

    except Exception as e:
        logger.exception(f"[concepts/mastery-detail] failed: {e}")
        return {"summary": {}, "concepts": [], "error": str(e)}


@router.get("/concepts/learning-progress")
async def get_learning_progress(
    user: User = Depends(get_current_user)
):
    """
    Get the user's learning progress - what they're getting better at.
    """
    global db
    
    try:
        from services.v5_learning_tracker import format_learning_summary_for_api
        
        summary = await format_learning_summary_for_api(db, user.user_id)
        return summary
        
    except ImportError:
        # Fallback to old method
        pipeline = [
            {"$match": {"user_id": user.user_id}},
            {"$group": {
                "_id": "$concept_type",
                "total_shown": {"$sum": "$shown_count"},
                "acknowledged": {"$sum": {"$cond": ["$acknowledged", 1, 0]}},
                "applied_correctly": {"$sum": "$applied_correctly_count"},
                "failed_to_apply": {"$sum": "$failed_to_apply_count"}
            }}
        ]
        
        stats = await db.user_concept_understanding.aggregate(pipeline).to_list(10)
        
        return {
            "summary": "Keep playing! Your coach is learning about you.",
            "stats": {},
            "by_type": {s["_id"]: s for s in stats}
        }
        
    except Exception as e:
        logger.error(f"Error getting learning progress: {e}")
        return {"summary": "", "stats": {}, "error": str(e)}


@router.get("/learning/insights")
async def get_learning_insights(
    user: User = Depends(get_current_user)
):
    """
    Get detailed learning insights including strengths and trends.
    """
    global db
    
    try:
        from services.v5_learning_tracker import get_learning_insights, get_user_strengths
        
        insights = await get_learning_insights(db, user.user_id)
        strengths = await get_user_strengths(db, user.user_id, limit=5)
        
        return {
            "message": insights.get("message", ""),
            "trend": insights.get("trend", "not_enough_data"),
            "stats": {
                "games_analyzed": insights.get("games_analyzed", 0),
                "best_move_rate": insights.get("overall_best_move_rate", 0),
                "concepts_learned": insights.get("concepts_learned", 0)
            },
            "strengths": strengths,
            "recent_accuracy": insights.get("recent_accuracy", [])
        }
        
    except Exception as e:
        logger.error(f"Error getting learning insights: {e}")
        return {"message": "Keep playing!", "stats": {}, "error": str(e)}
        
        # Get recent good moves (concepts applied)
        recent_good = await db.game_analyses.aggregate([
            {"$match": {"decryption_v5_data": {"$exists": True}}},
            {"$unwind": "$decryption_v5_data"},
            {"$match": {
                "decryption_v5_data.is_best_move": True,
                "decryption_v5_data.concept_applied": {"$ne": None}
            }},
            {"$group": {
                "_id": "$decryption_v5_data.concept_applied",
                "count": {"$sum": 1}
            }},
            {"$sort": {"count": -1}},
            {"$limit": 5}
        ]).to_list(5)
        
        return {
            "by_type": {s["_id"]: s for s in stats},
            "strengths": recent_good,
            "message": _generate_progress_message(stats, recent_good)
        }
        
    except Exception as e:
        logger.error(f"Error getting learning progress: {e}")
        return {"by_type": {}, "strengths": [], "error": str(e)}


def _generate_progress_message(stats: list, strengths: list) -> str:
    """Generate a personalized progress message."""
    if not stats:
        return "Keep playing! Your coach is learning about your chess understanding."
    
    total_ack = sum(s.get("acknowledged", 0) for s in stats)
    
    if total_ack == 0:
        return "You haven't acknowledged any concepts yet. Click 'I understand' when lessons are clear."
    
    if strengths:
        top = strengths[0]["_id"].replace("_", " ") if strengths[0]["_id"] else "good moves"
        return f"You're getting better at {top}! Keep it up."
    
    return f"You've learned {total_ack} concepts. Great progress!"


# ==================== MOVE Q&A ====================

class MoveQuestionRequest(BaseModel):
    fen: str
    question: str
    played_move: Optional[str] = None
    depth: int = 18


@router.post("/ask-move")
async def ask_move_question(
    request: MoveQuestionRequest,
    user: User = Depends(get_current_user),
):
    """
    Answer a question about a move, like "why Na5 and not Nf5?"

    Uses Stockfish to compare moves and explains the difference in coaching language.
    Also detects and logs the user's thinking pattern for personalization.
    """
    from services.move_qa_service import answer_move_question

    try:
        result = await answer_move_question(
            fen=request.fen,
            question=request.question,
            played_move=request.played_move,
            depth=request.depth
        )

        # Log the question as coaching data (non-blocking)
        if not result.get("error") and request.fen:
            try:
                from datetime import datetime, timezone
                await db.question_insights.insert_one({
                    "fen": request.fen,
                    "question": request.question,
                    "parsed_move": result.get("alternative_move"),
                    "comparison": result.get("comparison"),
                    "eval_difference": result.get("eval_difference"),
                    "thinking_pattern": result.get("thinking_pattern", {}).get("id", "unknown"),
                    "thinking_label": result.get("thinking_pattern", {}).get("label", "Unknown"),
                    "coaching_signal": result.get("thinking_pattern", {}).get("coaching_signal", "neutral"),
                    "severity": result.get("thinking_pattern", {}).get("severity", "unknown"),
                    "asked_at": datetime.now(timezone.utc).isoformat(),
                })
            except Exception as log_err:
                logger.warning(f"Failed to log question insight: {log_err}")

        return result
    except Exception as e:
        logger.error(f"Error answering move question: {e}")
        return {
            "error": "Could not process the question.",
            "details": str(e)
        }


@router.get("/last-game-summary")
async def get_last_game_summary(user: User = Depends(get_current_user)):
    """Get summary of the most recent game."""
    global db
    
    # Get most recent game
    game = await db.games.find_one(
        {"user_id": user.user_id},
        {"_id": 0}
    )
    
    if not game:
        return {"message": "No games found"}
    
    # Get analysis
    analysis = await db.game_analyses.find_one({
        "game_id": game["game_id"]
    }, {"_id": 0})
    
    return {
        "game_id": game["game_id"],
        "result": game.get("result"),
        "opponent": game.get("opponent_name", "Unknown"),
        "analysis_available": analysis is not None,
        "blunders": analysis.get("blunders", 0) if analysis else 0
    }


# ==================== MATURITY TRACKING ====================

@router.get("/maturity")
async def get_coach_maturity(user: User = Depends(get_current_user)):
    """Get user's coaching maturity level."""
    global db
    
    maturity = await db.coach_maturity.find_one({"user_id": user.user_id})
    
    if not maturity:
        return {
            "level": 1,
            "xp": 0,
            "next_level_xp": 100,
            "message": "Welcome! Let's start your chess journey."
        }
    
    return {
        "level": maturity.get("level", 1),
        "xp": maturity.get("xp", 0),
        "next_level_xp": maturity.get("next_level_xp", 100),
        "achievements": maturity.get("achievements", [])
    }


@router.post("/maturity/update")
async def update_coach_maturity(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """Update maturity based on activity."""
    global db
    
    xp_gained = request.get("xp", 10)
    activity = request.get("activity", "unknown")
    
    maturity = await db.coach_maturity.find_one({"user_id": user.user_id})
    
    if not maturity:
        maturity = {"user_id": user.user_id, "level": 1, "xp": 0, "next_level_xp": 100}
    
    new_xp = maturity.get("xp", 0) + xp_gained
    level = maturity.get("level", 1)
    next_level_xp = maturity.get("next_level_xp", 100)
    
    # Level up check
    leveled_up = False
    if new_xp >= next_level_xp:
        level += 1
        new_xp = new_xp - next_level_xp
        next_level_xp = int(next_level_xp * 1.5)
        leveled_up = True
    
    await db.coach_maturity.update_one(
        {"user_id": user.user_id},
        {"$set": {
            "level": level,
            "xp": new_xp,
            "next_level_xp": next_level_xp,
            "last_activity": activity,
            "updated_at": datetime.now(timezone.utc).isoformat()
        }},
        upsert=True
    )
    
    return {
        "level": level,
        "xp": new_xp,
        "xp_gained": xp_gained,
        "leveled_up": leveled_up
    }


# Focus lock endpoints moved to routes/coach_advanced.py


# ==================== PLAY WITH COACH ====================
# NOTE: The main /play/start and /play/move endpoints are in server.py
# which has the full implementation with coach opponent, guardian, etc.
# The endpoints below were simplified duplicates that caused routing conflicts.
# They have been removed to ensure the full implementation is used.

# Legacy endpoints removed - use server.py's /coach/play/start and /coach/play/move


# /play/identity and /play/feedback moved to routes/coach_play.py


# ==================== ANALYTICS ====================

@router.get("/analytics/summary")
async def get_analytics_summary(user: User = Depends(get_current_user)):
    """Get summary analytics for the user."""
    global db
    
    # Count games
    total_games = await db.games.count_documents({"user_id": user.user_id, **ACTIVE_GAMES_FILTER})
    analyzed_games = await db.game_analyses.count_documents({"user_id": user.user_id})
    
    # Get reflection count
    reflections = await db.reflections.count_documents({"user_id": user.user_id})
    
    # Get puzzle stats
    puzzles_attempted = await db.puzzle_attempts.count_documents({"user_id": user.user_id})
    puzzles_correct = await db.puzzle_attempts.count_documents({
        "user_id": user.user_id,
        "correct": True
    })
    
    return {
        "total_games": total_games,
        "analyzed_games": analyzed_games,
        "reflections": reflections,
        "puzzles_attempted": puzzles_attempted,
        "puzzles_correct": puzzles_correct,
        "accuracy": round(puzzles_correct / puzzles_attempted * 100, 1) if puzzles_attempted > 0 else 0
    }


@router.get("/analytics/theme-history")
async def get_theme_history(user: User = Depends(get_current_user)):
    """Get history of themes/weaknesses worked on."""
    global db
    
    # Get puzzle attempts by weakness type
    pipeline = [
        {"$match": {"user_id": user.user_id}},
        {"$group": {
            "_id": "$weakness_type",
            "count": {"$sum": 1},
            "correct": {"$sum": {"$cond": ["$correct", 1, 0]}}
        }},
        {"$sort": {"count": -1}},
        {"$limit": 10}
    ]
    
    results = await db.puzzle_attempts.aggregate(pipeline).to_list(10)
    
    themes = []
    for r in results:
        if r["_id"]:
            themes.append({
                "theme": r["_id"],
                "attempts": r["count"],
                "correct": r["correct"],
                "accuracy": round(r["correct"] / r["count"] * 100, 1) if r["count"] > 0 else 0
            })
    
    return {"themes": themes}


# ==================== IDENTITY FORMATION LAYER ====================

@router.get("/identity/evolution")
async def get_identity_evolution(user: User = Depends(get_current_user)):
    """
    Get the user's identity evolution over time.
    
    Returns:
    - Current identity snapshot
    - Changes since last snapshot
    - Long-term trajectory
    - Milestones achieved
    """
    global db
    from services.identity_formation_service import compute_identity_evolution
    
    evolution = await compute_identity_evolution(db, user.user_id)
    return evolution


@router.get("/identity/snapshots")
async def get_identity_snapshots(
    limit: int = 12,
    user: User = Depends(get_current_user)
):
    """
    Get historical identity snapshots.
    
    Returns list of snapshots showing how identity evolved.
    """
    global db
    from services.identity_formation_service import get_snapshot_history
    
    snapshots = await get_snapshot_history(db, user.user_id, limit)
    
    return {
        "snapshots": [{
            "snapshot_id": s.get("snapshot_id"),
            "created_at": s.get("created_at"),
            "games_analyzed": s.get("games_analyzed"),
            "stability_label": s.get("stability_label"),
            "primary_leak": s.get("primary_leak"),
            "risk_style": s.get("risk_style"),
            "collapsed_summary": s.get("collapsed_summary"),
        } for s in snapshots],
        "count": len(snapshots)
    }


@router.post("/identity/snapshot")
async def create_manual_snapshot(user: User = Depends(get_current_user)):
    """
    Manually create an identity snapshot.
    
    Useful for marking a point in time (e.g., after completing training).
    """
    global db
    from player_identity_engine import compute_player_identity
    from services.identity_formation_service import create_identity_snapshot
    
    # Compute current identity
    identity = await compute_player_identity(db, user.user_id)
    
    if not identity.get("has_identity"):
        raise HTTPException(
            status_code=400, 
            detail="Not enough games to create identity snapshot"
        )
    
    # Create snapshot
    snapshot = await create_identity_snapshot(db, user.user_id, identity)
    
    return {
        "success": True,
        "snapshot_id": snapshot.get("snapshot_id"),
        "message": "Identity snapshot created"
    }


@router.get("/identity/trajectory")
async def get_identity_trajectory(user: User = Depends(get_current_user)):
    """
    Get the long-term trajectory of identity evolution.
    
    Shows overall direction: improving, declining, or stable.
    """
    global db
    from services.identity_formation_service import get_snapshot_history, compute_trajectory
    
    snapshots = await get_snapshot_history(db, user.user_id, limit=12)
    
    if len(snapshots) < 3:
        return {
            "has_trajectory": False,
            "reason": "Need at least 3 snapshots for trajectory analysis",
            "snapshots_available": len(snapshots)
        }
    
    trajectory = compute_trajectory(snapshots)
    
    return {
        "has_trajectory": True,
        **trajectory
    }


@router.get("/identity/insight")
async def get_identity_insight(user: User = Depends(get_current_user)):
    """
    Get a human-readable insight about identity evolution.
    
    Returns a single paragraph summarizing recent changes and trajectory.
    """
    global db
    from services.identity_formation_service import (
        compute_identity_evolution,
        generate_evolution_insight
    )
    
    evolution = await compute_identity_evolution(db, user.user_id)
    insight = generate_evolution_insight(evolution)
    
    return {
        "insight": insight,
        "has_evolution": evolution.get("has_evolution", False),
        "snapshot_count": evolution.get("snapshot_count", 0)
    }


@router.get("/behavioral-profile")
async def get_behavioral_profile(user: User = Depends(get_current_user)):
    """
    Get player's behavioral coaching profile.
    
    Returns:
        - Primary issue (impatient, hope_chess, lazy_checking, etc.)
        - All behavioral insights with coaching messages
        - Personalized process checklists
        - Coaching approach (gentle, direct, encouraging)
        - Progress narrative if available
    """
    global db
    from services.behavioral_coaching_layer import diagnose_player_behavior
    from services.player_identity import PlayerIdentityService
    
    # Get player identity
    identity_service = PlayerIdentityService(db)
    player_identity = await identity_service.get_player_identity(user.user_id)
    
    if not player_identity or player_identity.get("games_analyzed", 0) < 5:
        return {
            "has_profile": False,
            "message": "Play at least 5 games to get your behavioral profile",
            "games_analyzed": player_identity.get("games_analyzed", 0) if player_identity else 0
        }
    
    # Diagnose behavior
    profile = diagnose_player_behavior(player_identity)
    
    if not profile.primary_issue:
        return {
            "has_profile": True,
            "primary_issue": None,
            "message": "Great! No major behavioral patterns detected. Keep playing consistently.",
            "games_analyzed": player_identity.get("games_analyzed", 0)
        }
    
    # Convert to serializable format
    insights_data = []
    for insight in profile.all_insights:
        insights_data.append({
            "problem_type": insight.problem_type.value,
            "severity": insight.severity,
            "evidence": insight.evidence,
            "coaching_message": insight.coaching_message,
            "process_checklist": insight.process_checklist,
            "when_to_coach": insight.when_to_coach,
            "priority": insight.priority
        })
    
    return {
        "has_profile": True,
        "primary_issue": profile.primary_issue.value,
        "coaching_approach": profile.coaching_approach,
        "all_insights": insights_data,
        "custom_checklist": profile.custom_checklist,
        "games_analyzed": player_identity.get("games_analyzed", 0)
    }



@router.get("/identity/summary")
async def get_identity_summary(user: User = Depends(get_current_user)):
    """
    Get a summarized identity trajectory for UI display.
    
    Returns:
        - Current archetype (e.g., "The Calculating Attacker")
        - Stability and style labels
        - Trajectory direction
        - Comparative insight ("You used to be X, now you're Y")
        - Coaching moments
    """
    global db
    from services.identity_formation_service import get_identity_trajectory_summary
    
    summary = await get_identity_trajectory_summary(db, user.user_id)
    return summary




@router.post("/analyze/phase")
async def analyze_game_phase(
    request: dict,
    user: User = Depends(get_current_user)
):
    """
    Analyze game phase for a position.
    
    Request body:
        {"fen": "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"}
    
    Returns:
        - Phase percentage (0=opening, 100=endgame)
        - Phase label (opening/middlegame/endgame)
        - Endgame type if applicable
        - Coaching priorities for this phase
        - Endgame-specific concepts and techniques
    """
    import chess
    from services.game_phase_service import GamePhaseCalculator, get_phase_coaching
    
    fen = request.get("fen", chess.STARTING_FEN)
    
    try:
        board = chess.Board(fen)
    except Exception as e:
        return {"error": f"Invalid FEN: {str(e)}"}
    
    calculator = GamePhaseCalculator()
    phase_info = calculator.calculate_phase(board)
    coaching = get_phase_coaching(phase_info)
    
    return {
        "phase_percent": phase_info.phase_percent,
        "phase_label": phase_info.phase_label.value,
        "endgame_weight": round(phase_info.endgame_weight, 2),
        "raw_phase": phase_info.raw_phase,
        "max_phase": 24,
        "white_material": phase_info.white_material,
        "black_material": phase_info.black_material,
        "coaching": coaching
    }



@router.post("/analyze/structure")
async def analyze_pawn_structure(
    request: dict,
    user: User = Depends(get_current_user)
):
    """
    Analyze pawn structure for a position.
    
    Request body:
        {"fen": "...", "for_color": "white"}
    
    Returns:
        - Structure type and name
        - Plans for both sides
        - Pawn features (isolated, doubled, passed, etc.)
        - Outposts and weak squares
        - Teaching content
    """
    import chess
    from services.pawn_structure_service import PawnStructureClassifier, get_structure_teaching
    
    fen = request.get("fen", chess.STARTING_FEN)
    for_color = request.get("for_color", "white")
    
    try:
        board = chess.Board(fen)
    except Exception as e:
        return {"error": f"Invalid FEN: {str(e)}"}
    
    classifier = PawnStructureClassifier()
    analysis = classifier.analyze(board)
    teaching = get_structure_teaching(analysis, for_color)
    
    return {
        "structure_type": analysis.structure_type.value,
        "structure_name": analysis.structure_name,
        "confidence": round(analysis.confidence, 2),
        "white_pawns": analysis.white_pawns,
        "black_pawns": analysis.black_pawns,
        "features": [
            {
                "type": f.type,
                "square": f.square,
                "color": f.color,
                "description": f.description,
                "is_weakness": f.is_weakness,
                "teaching_note": f.teaching_note
            }
            for f in analysis.features
        ],
        "isolated_pawns": analysis.isolated_pawns,
        "doubled_pawns": analysis.doubled_pawns,
        "passed_pawns": analysis.passed_pawns,
        "pawn_chains": analysis.pawn_chains,
        "outposts": analysis.outposts,
        "weak_squares": analysis.weak_squares,
        "white_plans": analysis.white_plans,
        "black_plans": analysis.black_plans,
        "teaching": teaching
    }


@router.post("/analyze/move-effect")
async def analyze_move_effect(
    request: dict,
    user: User = Depends(get_current_user)
):
    """
    Analyze the effects of a specific move.
    
    This is the core teaching API - explains WHY a move works.
    
    Request body:
        {"fen": "...", "move": "e2e4"}  (move in UCI format)
    
    Returns:
        - Main idea of the move
        - Teaching explanation
        - Threats created
        - Lines opened
        - Forcing nature
        - Follow-up suggestions
    """
    import chess
    from services.move_effect_analyzer import explain_move
    
    fen = request.get("fen", chess.STARTING_FEN)
    move_uci = request.get("move")
    
    if not move_uci:
        return {"error": "Move is required (in UCI format, e.g., 'e2e4')"}
    
    try:
        board = chess.Board(fen)
    except Exception as e:
        return {"error": f"Invalid FEN: {str(e)}"}
    
    result = explain_move(board, move_uci)
    return result


@router.post("/teaching/select-move")
async def select_teaching_move(
    request: dict,
    user: User = Depends(get_current_user)
):
    """
    Select an instructive move for the teaching coach to play.
    
    This is the heart of "play to teach" - the coach selects moves that
    CREATE LEARNING OPPORTUNITIES, not necessarily the strongest moves.
    
    Request body:
        {
            "fen": "...",                     # Current position
            "student_rating": 1200,           # Student's rating for calibration
            "student_weaknesses": ["tactics"], # Areas to focus on
            "teaching_focus": "piece_activity", # Specific concept to teach
            "game_phase": "middlegame"        # Current game phase
        }
    
    Returns:
        - Selected move with teaching goal
        - Why this move is instructive
        - Concept being taught
        - Challenge question for student
        - Teaching content (before/after explanations)
    """
    import chess
    from services.teaching_move_selector import select_teaching_move as select_move
    
    fen = request.get("fen", chess.STARTING_FEN)
    student_rating = request.get("student_rating", 1200)
    student_weaknesses = request.get("student_weaknesses", [])
    teaching_focus = request.get("teaching_focus")
    game_phase = request.get("game_phase", "middlegame")
    
    result = select_move(
        fen=fen,
        student_rating=student_rating,
        student_weaknesses=student_weaknesses,
        teaching_focus=teaching_focus,
        game_phase=game_phase
    )
    
    return result


@router.post("/teaching/feedback")
async def get_teaching_feedback(
    request: dict,
    user: User = Depends(get_current_user)
):
    """
    Generate real-time teaching feedback for a game moment.
    
    Uses Socratic questioning to guide student thinking.
    Adapts tone and complexity to student level.
    NOW INCLUDES: Behavioral coaching based on player's diagnosis!
    
    Request body:
        {
            "fen": "...",                     # Current position
            "last_move": "e2e4",              # Last move (UCI format, optional)
            "student_rating": 1200,           # Student's rating
            "phase": "before_student_move",   # Teaching phase
            "student_color": "white",         # Which color student plays
            "move_context": {                 # Optional context from move selector
                "teaching_goal": "tactics",
                "was_blunder": false,
                "last_move_time_ms": 1500,    # How long they thought
                ...
            }
        }
    
    Teaching phases:
        - game_start: Beginning of game
        - before_coach_move: Coach is about to play
        - after_coach_move: Coach just played
        - before_student_move: Student is thinking
        - after_student_move: Student just played
        - game_end: Game is over
    
    Returns:
        - Teaching message (possibly enhanced with behavioral coaching)
        - Feedback type (question, explanation, encouragement, etc.)
        - Related concept
        - Follow-up question
        - Hints
        - behavioral_coaching (if applicable)
    """
    from services.active_teaching_engine import generate_teaching_feedback
    from services.behavioral_coaching_layer import should_show_behavioral_coaching
    from services.player_identity import PlayerIdentityService
    import chess
    
    fen = request.get("fen", chess.STARTING_FEN)
    last_move = request.get("last_move")
    student_rating = request.get("student_rating", 1200)
    phase = request.get("phase", "before_student_move")
    student_color = request.get("student_color", "white")
    move_context = request.get("move_context", {})
    
    # Generate standard teaching feedback
    result = generate_teaching_feedback(
        fen=fen,
        last_move_uci=last_move,
        student_rating=student_rating,
        phase=phase,
        student_color=student_color,
        move_context=move_context
    )
    
    # === NEW: ADD BEHAVIORAL COACHING ===
    # Check if we should inject behavioral coaching based on player's profile
    try:
        # Get player identity
        identity_service = PlayerIdentityService(db)
        player_identity = await identity_service.get_player_identity(user.user_id)
        
        if player_identity and player_identity.get("games_analyzed", 0) >= 5:
            # Build game state for context
            game_state = {
                "eval_score": move_context.get("eval_score", 0),
                "last_move_time_ms": move_context.get("last_move_time_ms", 5000),
                "was_blunder": move_context.get("was_blunder", False),
                "position_type": move_context.get("position_type", "middlegame")
            }
            
            # Map teaching phase to behavioral context
            context_map = {
                "game_start": "at_game_start",
                "before_student_move": "before_move",
                "after_student_move": "after_move",
                "after_coach_move": "after_opponent_move"
            }
            behavioral_context = context_map.get(phase, "during_game")
            
            # Check if behavioral coaching should be shown
            should_show, coaching_message = should_show_behavioral_coaching(
                player_identity,
                behavioral_context,
                game_state
            )
            
            if should_show and coaching_message:
                # Inject behavioral coaching into the message
                # Prepend it so coach addresses behavioral issue first
                result["message"] = f"{coaching_message}\n\n{result['message']}"
                result["behavioral_coaching"] = True
                result["coaching_type"] = "behavioral"
                
                logger.info(f"Injected behavioral coaching for user {user.user_id} in phase {phase}")
            else:
                result["behavioral_coaching"] = False
        else:
            result["behavioral_coaching"] = False
            
    except Exception as e:
        # Don't let behavioral coaching errors break the main feedback
        logger.error(f"Error adding behavioral coaching: {e}")
        result["behavioral_coaching"] = False
    
    return result


@router.get("/teaching/structures")
async def list_all_structures(user: User = Depends(get_current_user)):
    """
    List all available pawn structures with basic info.
    
    Returns list of structures with name, type, main idea, and difficulty.
    """
    from services.structure_plan_database import get_all_structures
    
    structures = get_all_structures()
    return {"structures": structures, "count": len(structures)}


@router.post("/teaching/structure-plans")
async def get_structure_plans(
    request: dict,
    user: User = Depends(get_current_user)
):
    """
    Get strategic plans for a specific pawn structure.
    
    Request body:
        {
            "structure_type": "isolated_queen_pawn",
            "color": "white"
        }
    
    Returns:
        - Structure name and main idea
        - Plans with key moves, maneuvers, breaks
        - Teaching explanations
        - Common mistakes to avoid
        - Famous games for study
    """
    from services.structure_plan_database import get_structure_plans
    
    structure_type = request.get("structure_type", "")
    color = request.get("color", "white")
    
    if not structure_type:
        return {"error": "structure_type is required"}
    
    return get_structure_plans(structure_type, color)


@router.post("/analyze/position")
async def analyze_position_complete(
    request: dict,
    user: User = Depends(get_current_user)
):
    """
    Complete position analysis combining phase, structure, and teaching.
    
    Request body:
        {"fen": "...", "for_color": "white"}
    
    Returns:
        Combined analysis with phase, structure, and coaching
    """
    import chess
    from services.game_phase_service import GamePhaseCalculator, get_phase_coaching
    from services.pawn_structure_service import PawnStructureClassifier, get_structure_teaching
    
    fen = request.get("fen", chess.STARTING_FEN)
    for_color = request.get("for_color", "white")
    
    try:
        board = chess.Board(fen)
    except Exception as e:
        return {"error": f"Invalid FEN: {str(e)}"}
    
    # Phase analysis
    phase_calc = GamePhaseCalculator()
    phase_info = phase_calc.calculate_phase(board)
    phase_coaching = get_phase_coaching(phase_info)
    
    # Structure analysis
    structure_classifier = PawnStructureClassifier()
    structure_analysis = structure_classifier.analyze(board)
    structure_teaching = get_structure_teaching(structure_analysis, for_color)
    
    return {
        "fen": fen,
        "for_color": for_color,
        
        # Phase info
        "phase": {
            "percent": phase_info.phase_percent,
            "label": phase_info.phase_label.value,
            "endgame_type": phase_info.endgame_type.value if phase_info.phase_percent >= 50 else None
        },
        
        # Structure info
        "structure": {
            "type": structure_analysis.structure_type.value,
            "name": structure_analysis.structure_name,
            "confidence": round(structure_analysis.confidence, 2)
        },
        
        # Key features
        "features": {
            "isolated_pawns": structure_analysis.isolated_pawns,
            "passed_pawns": structure_analysis.passed_pawns,
            "outposts": structure_analysis.outposts,
            "weak_squares": structure_analysis.weak_squares
        },
        
        # Teaching content
        "teaching": {
            "phase_priorities": phase_coaching.get("priorities", [])[:3],
            "your_plans": structure_teaching["your_plans"][:3],
            "opponent_plans": structure_teaching["opponent_plans"][:2],
            "key_concepts": structure_teaching["key_concepts"][:2],
            "common_mistakes": structure_teaching["common_mistakes"][:2],
            "endgame_concepts": phase_coaching.get("endgame_concepts", [])[:2]
        }
    }


@router.post("/teaching/identify-opening")
async def identify_opening(
    request: dict,
    user: User = Depends(get_current_user)
):
    """
    Identify the opening from a list of moves.
    
    Request body:
        {"moves": ["e4", "e5", "Nf3", "Nc6", "Bc4"]}
    
    Returns:
        Opening identification with teaching content
    """
    from services.opening_teaching_db import OpeningTeachingDatabase
    
    moves = request.get("moves", [])
    
    if not moves:
        return {"error": "No moves provided"}
    
    db = OpeningTeachingDatabase()
    opening = db.identify_opening(moves)
    
    if not opening:
        return {
            "identified": False,
            "message": "Opening not identified yet - keep playing!"
        }
    
    return {
        "identified": True,
        "opening_id": opening.opening_id,
        "name": opening.name,
        "eco_code": opening.eco_code,
        "overview": opening.overview,
        "main_idea_white": opening.main_idea_white,
        "main_idea_black": opening.main_idea_black,
        "typical_plans_white": opening.typical_plans_white,
        "typical_plans_black": opening.typical_plans_black,
        "difficulty": opening.difficulty,
        "famous_games": opening.famous_games
    }


@router.post("/teaching/opening-move")
async def get_opening_move_teaching(
    request: dict,
    user: User = Depends(get_current_user)
):
    """
    Get teaching explanation for a specific move in an opening.
    
    Request body:
        {
            "moves": ["e4", "e5", "Nf3", "Nc6", "Bc4"],
            "move_number": 3,
            "move": "Bc4",
            "player_color": "white"
        }
    
    Returns:
        Teaching explanation for the move
    """
    from services.opening_teaching_db import OpeningTeachingDatabase
    
    moves = request.get("moves", [])
    move_number = request.get("move_number", 1)
    move = request.get("move", "")
    player_color = request.get("player_color", "white")
    
    if not moves or not move:
        return {"error": "moves and move are required"}
    
    db = OpeningTeachingDatabase()
    opening = db.identify_opening(moves)
    
    if not opening:
        return {"teaching": None, "opening_identified": False}
    
    teaching = db.get_move_teaching(opening.opening_id, move_number, move, player_color)
    
    return {
        "opening_identified": True,
        "opening_name": opening.name,
        "move": move,
        "move_number": move_number,
        "teaching": teaching,
        "overview": db.get_opening_overview(opening.opening_id, player_color)
    }


@router.post("/teaching/game-summary")
async def get_game_teaching_summary(
    request: dict,
    user: User = Depends(get_current_user)
):
    """
    Generate post-game teaching summary.
    
    Request body:
        {
            "session_id": "...",
            "result": "1-0",
            "student_color": "white",
            "moves": ["e4", "e5", ...],
            "concepts_taught": ["development", "tactics"],
            "mistakes": [{"move": "Nf6", "better": "d5"}],
            "good_moves": [{"move": "Bc4"}]
        }
    
    Returns:
        Structured lesson summary from the game
    """
    from services.conversational_coach import ConversationalCoach
    from services.opening_teaching_db import OpeningTeachingDatabase
    
    result = request.get("result", "1/2-1/2")
    student_color = request.get("student_color", "white")
    moves = request.get("moves", [])
    concepts = request.get("concepts_taught", [])
    mistakes = request.get("mistakes", [])
    good_moves = request.get("good_moves", [])
    user_rating = request.get("user_rating", 1200)
    
    # Create coach and populate context
    coach = ConversationalCoach(user.user_id, user_rating)
    coach.context.student_color = student_color
    coach.context.concepts_taught = concepts
    coach.context.mistakes_made = mistakes
    coach.context.good_moves = good_moves
    
    # Identify opening if possible
    db = OpeningTeachingDatabase()
    opening = db.identify_opening(moves)
    if opening:
        coach.context.opening_name = opening.name
    
    # Generate summary
    summary = coach.get_game_end_summary(result)
    
    # Build structured lesson
    lesson = {
        "summary": summary,
        "result_for_student": (
            "win" if (result == "1-0" and student_color == "white") or 
                     (result == "0-1" and student_color == "black") 
            else "loss" if result in ["1-0", "0-1"]
            else "draw"
        ),
        "concepts_covered": concepts,
        "opening_played": opening.name if opening else None,
        "good_moments": len(good_moves),
        "learning_opportunities": len(mistakes),
        "key_takeaways": []
    }
    
    # Generate key takeaways
    if mistakes:
        lesson["key_takeaways"].append("Check for tactics before every move")
    if concepts:
        lesson["key_takeaways"].append(f"Great practice with: {', '.join(concepts[:2])}")
    if opening:
        lesson["key_takeaways"].append(f"The {opening.name} is worth studying more")
    
    return lesson



# ==================== SOCRATIC ENGINE ====================

@router.post("/socratic/start")
async def start_socratic_dialogue(
    request: dict,
    user: User = Depends(get_current_user)
):
    """
    Start a Socratic dialogue about a position/move.
    
    The Socratic approach NEVER gives the answer first.
    Instead, it asks what the student was thinking and guides them to discover.
    
    Request body:
        {
            "fen": "...",           # Position before the move
            "move_played": "Nf3",   # What the student played (SAN)
            "best_move": "Bxh7+",   # What was objectively better (SAN)
            "eval_loss": 150,       # Centipawns lost (optional)
            "position_type": "blunder"  # blunder, mistake, missed_tactic, strategic
        }
    
    Returns:
        - dialogue_id: ID to continue the dialogue
        - opening_question: The first Socratic question (NOT the answer)
        - state: Current dialogue state
        - expects_response: True (waiting for student input)
    """
    from services.socratic_engine import create_socratic_dialogue
    
    fen = request.get("fen", "")
    move_played = request.get("move_played", "")
    best_move = request.get("best_move", "")
    eval_loss = request.get("eval_loss", 0)
    position_type = request.get("position_type", "blunder")
    
    if not fen or not move_played or not best_move:
        return {"error": "fen, move_played, and best_move are required"}
    
    # Get user rating for calibration
    user_doc = await db.users.find_one({"user_id": user.user_id})
    user_rating = user_doc.get("assessed_rating", 1200) if user_doc else 1200
    
    # Create the dialogue
    context, opening_question = create_socratic_dialogue(
        fen=fen,
        move_played=move_played,
        best_move=best_move,
        eval_loss=eval_loss,
        position_type=position_type,
        user_rating=user_rating
    )
    
    return {
        "dialogue_id": context.dialogue_id,
        "opening_question": opening_question.message,
        "state": opening_question.state.value,
        "expects_response": opening_question.expects_response,
        "response_type": opening_question.response_type
    }


@router.post("/socratic/respond")
async def continue_socratic_dialogue(
    request: dict,
    user: User = Depends(get_current_user)
):
    """
    Continue a Socratic dialogue with the student's response.
    
    The engine processes their response and either:
    - Celebrates if they discovered the answer
    - Acknowledges and redirects if they're off track
    - Encourages and hints if they're close
    - Guides to final discovery if they're very close
    
    Request body:
        {
            "dialogue_id": "abc123",    # From start endpoint
            "fen": "...",               # Original position
            "move_played": "Nf3",       # What they played
            "best_move": "Bxh7+",       # Best move
            "response": "I was trying to develop",  # Their text response OR move guess
            "hints_given": 0,           # How many hints so far
            "state": "awaiting_response"  # Current state
        }
    
    Returns:
        - message: Coach's response (question, hint, celebration, or reveal)
        - state: New dialogue state
        - expects_response: Whether waiting for more input
        - celebration: True if they found the answer
        - hint_level: Level of hint given (if any)
    """
    from services.socratic_engine import (
        DialogueContext, DialogueState, continue_dialogue
    )
    
    dialogue_id = request.get("dialogue_id", "")
    fen = request.get("fen", "")
    move_played = request.get("move_played", "")
    best_move = request.get("best_move", "")
    response = request.get("response", "")
    hints_given = request.get("hints_given", 0)
    state_str = request.get("state", "awaiting_response")
    
    if not response:
        return {"error": "response is required"}
    
    # Get user rating for calibration
    user_doc = await db.users.find_one({"user_id": user.user_id})
    user_rating = user_doc.get("assessed_rating", 1200) if user_doc else 1200
    
    # Reconstruct context (since dialogues aren't persisted across requests)
    try:
        state = DialogueState(state_str)
    except ValueError:
        state = DialogueState.AWAITING_RESPONSE
    
    # Create a context object to continue the dialogue
    context = DialogueContext(
        dialogue_id=dialogue_id,
        fen=fen,
        move_played=move_played,
        best_move=best_move,
        eval_loss=0,
        position_type="blunder",
        state=state,
        hints_given=hints_given,
        student_rating=user_rating
    )
    
    # Continue the dialogue
    result = continue_dialogue(context, response, user_rating)
    
    return {
        "message": result.message,
        "state": result.state.value,
        "expects_response": result.expects_response,
        "response_type": result.response_type,
        "celebration": result.celebration,
        "hint_level": result.hint_level.value if result.hint_level else None,
        "hints_given": context.hints_given,
        "choices": result.choices
    }


@router.post("/socratic/hint")
async def get_socratic_hint(
    request: dict,
    user: User = Depends(get_current_user)
):
    """
    Get the next progressive hint in a Socratic dialogue.
    
    Hints progress from subtle to specific:
    1. Subtle: "Think about piece activity..."
    2. Directional: "Look at the kingside"
    3. Specific: "What about the h7 square?"
    4. Almost answer: "What if Bishop went to h7?"
    
    Request body:
        {
            "dialogue_id": "abc123",
            "fen": "...",
            "move_played": "Nf3",
            "best_move": "Bxh7+",
            "hints_given": 1
        }
    
    Returns:
        - hint: The next progressive hint
        - hint_level: Level of hint (subtle, directional, specific, almost_answer)
        - state: New dialogue state (may be REVEAL if max hints reached)
    """
    from services.socratic_engine import SocraticEngine, DialogueContext, DialogueState
    
    fen = request.get("fen", "")
    move_played = request.get("move_played", "")
    best_move = request.get("best_move", "")
    hints_given = request.get("hints_given", 0)
    
    if not fen or not best_move:
        return {"error": "fen and best_move are required"}
    
    # Get user rating
    user_doc = await db.users.find_one({"user_id": user.user_id})
    user_rating = user_doc.get("assessed_rating", 1200) if user_doc else 1200
    
    # Create context
    context = DialogueContext(
        dialogue_id=request.get("dialogue_id", "hint"),
        fen=fen,
        move_played=move_played or "",
        best_move=best_move,
        eval_loss=0,
        position_type="blunder",
        state=DialogueState.HINT_PHASE,
        hints_given=hints_given,
        student_rating=user_rating
    )
    
    engine = SocraticEngine(user_rating)
    result = engine.get_next_hint(context)
    
    return {
        "hint": result.message,
        "hint_level": result.hint_level.value if result.hint_level else "subtle",
        "state": result.state.value,
        "expects_response": result.expects_response,
        "hints_given": context.hints_given
    }


@router.post("/socratic/reveal")
async def get_socratic_reveal(
    request: dict,
    user: User = Depends(get_current_user)
):
    """
    Reveal the answer after Socratic engagement.
    
    This should only be called AFTER the student has tried.
    The reveal is teaching-focused, not just "the answer was X".
    
    Request body:
        {
            "fen": "...",
            "move_played": "Nf3",
            "best_move": "Bxh7+",
            "eval_loss": 150,
            "hints_given": 2,
            "student_guesses": ["Qh5", "Bc4"]  # Optional: their previous guesses
        }
    
    Returns:
        - explanation: Teaching explanation of the best move
        - acknowledgment: Recognition of their effort
    """
    from services.socratic_engine import SocraticEngine, DialogueContext, DialogueState
    
    fen = request.get("fen", "")
    move_played = request.get("move_played", "")
    best_move = request.get("best_move", "")
    eval_loss = request.get("eval_loss", 0)
    hints_given = request.get("hints_given", 0)
    student_guesses = request.get("student_guesses", [])
    
    if not fen or not best_move:
        return {"error": "fen and best_move are required"}
    
    # Get user rating
    user_doc = await db.users.find_one({"user_id": user.user_id})
    user_rating = user_doc.get("assessed_rating", 1200) if user_doc else 1200
    
    # Create context
    context = DialogueContext(
        dialogue_id=request.get("dialogue_id", "reveal"),
        fen=fen,
        move_played=move_played or "",
        best_move=best_move,
        eval_loss=eval_loss,
        position_type="blunder",
        state=DialogueState.REVEAL,
        hints_given=hints_given,
        student_guesses=student_guesses,
        student_rating=user_rating
    )
    
    engine = SocraticEngine(user_rating)
    result = engine.get_reveal(context)
    
    return {
        "explanation": result.message,
        "state": result.state.value,
        "complete": True
    }


# Debug endpoint to test Socratic Engine
@router.post("/debug/test-socratic")
async def test_socratic_engine(
    request: dict,
    user: User = Depends(get_current_user)
):
    """
    Debug endpoint to test the full Socratic dialogue flow.
    
    Request body:
        {
            "fen": "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4",
            "move_played": "Nf3",
            "best_move": "Qxf7#"
        }
    
    Returns a sample dialogue showing how the Socratic approach works.
    """
    from services.socratic_engine import SocraticEngine, create_socratic_dialogue, continue_dialogue
    
    fen = request.get("fen", "r1bqkb1r/pppp1ppp/2n2n2/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR w KQkq - 4 4")
    move_played = request.get("move_played", "Nf3")
    best_move = request.get("best_move", "Qxf7#")
    
    # Get user rating
    user_doc = await db.users.find_one({"user_id": user.user_id})
    user_rating = user_doc.get("assessed_rating", 1200) if user_doc else 1200
    
    # Start the dialogue
    context, opening_q = create_socratic_dialogue(
        fen=fen,
        move_played=move_played,
        best_move=best_move,
        eval_loss=0,
        position_type="missed_tactic",
        user_rating=user_rating
    )
    
    # Simulate a student response
    response1 = continue_dialogue(context, "I was just developing my knight", user_rating)
    
    # Get a hint
    engine = SocraticEngine(user_rating)
    engine.dialogues[context.dialogue_id] = context
    hint = engine.get_next_hint(context)
    
    # Get reveal
    reveal = engine.get_reveal(context)
    
    return {
        "demo_dialogue": [
            {
                "step": 1,
                "type": "opening_question",
                "message": opening_q.message,
                "state": opening_q.state.value
            },
            {
                "step": 2,
                "type": "student_response",
                "student_said": "I was just developing my knight",
                "coach_response": response1.message,
                "state": response1.state.value
            },
            {
                "step": 3,
                "type": "hint",
                "message": hint.message,
                "hint_level": hint.hint_level.value if hint.hint_level else None,
                "state": hint.state.value
            },
            {
                "step": 4,
                "type": "reveal",
                "message": reveal.message,
                "state": reveal.state.value
            }
        ],
        "philosophy": "The Socratic method never gives the answer first. It asks, guides, hints, and only reveals after engagement.",
        "position_info": {
            "fen": fen,
            "move_played": move_played,
            "best_move": best_move
        }
    }



# ==================== HUMAN COACH SERVICE ====================

@router.get("/human-coach/welcome")
async def get_human_coach_welcome(user: User = Depends(get_current_user)):
    """
    Get a personalized welcome message with memory.
    
    The coach remembers:
    - Last session and what was practiced
    - Recent results and streaks
    - Current focus area
    
    Returns:
        Personalized welcome message that shows the coach remembers the student.
    """
    from services.human_coach_service import create_human_coach
    
    # Get user rating
    user_doc = await db.users.find_one({"user_id": user.user_id})
    user_rating = user_doc.get("assessed_rating", 1200) if user_doc else 1200
    
    coach = await create_human_coach(db, user.user_id, user_rating)
    welcome = await coach.get_welcome_message()
    
    return {
        "message": welcome,
        "has_memory": coach.memory.total_sessions > 0,
        "total_sessions": coach.memory.total_sessions,
        "current_focus": coach.memory.current_focus,
        "streak": {
            "type": coach.memory.streak_type,
            "count": coach.memory.streak_count
        } if coach.memory.streak_type else None
    }


@router.get("/human-coach/memory")
async def get_coach_memory(user: User = Depends(get_current_user)):
    """
    Get what the coach remembers about the student.
    
    Returns:
        Memory object with session history, weaknesses, concepts, etc.
    """
    from services.human_coach_service import create_human_coach
    
    user_doc = await db.users.find_one({"user_id": user.user_id})
    user_rating = user_doc.get("assessed_rating", 1200) if user_doc else 1200
    
    coach = await create_human_coach(db, user.user_id, user_rating)
    memory = coach.memory
    
    return {
        "total_sessions": memory.total_sessions,
        "last_session_date": memory.last_session_date,
        "recent_results": memory.recent_results,
        "top_weaknesses": memory.top_weaknesses,
        "concepts_practiced": memory.concepts_practiced,
        "current_focus": memory.current_focus,
        "streak": {
            "type": memory.streak_type,
            "count": memory.streak_count
        } if memory.streak_type else None,
        "recurring_mistakes": memory.recurring_mistakes
    }


@router.post("/human-coach/emotional-state")
async def detect_emotional_state(
    request: dict,
    user: User = Depends(get_current_user)
):
    """
    Detect player's emotional state based on game signals.
    
    Request body:
        {
            "recent_results": ["win", "loss", "loss"],  # Recent game results
            "avg_move_time": 15.5,                       # Average seconds per move
            "blunders_this_game": 2,                     # Blunders in current game
            "time_since_last_move": 45                   # Seconds thinking on last move
        }
    
    Returns:
        Detected emotional state with coaching recommendations.
    """
    from services.human_coach_service import create_human_coach
    
    user_doc = await db.users.find_one({"user_id": user.user_id})
    user_rating = user_doc.get("assessed_rating", 1200) if user_doc else 1200
    
    coach = await create_human_coach(db, user.user_id, user_rating)
    
    state = coach.detect_emotional_state(
        recent_results=request.get("recent_results"),
        avg_move_time=request.get("avg_move_time", 0),
        blunders_this_game=request.get("blunders_this_game", 0),
        time_since_last_move=request.get("time_since_last_move", 0)
    )
    
    # Get adapted message
    adapted = coach.adapt_message_for_emotion("Let's continue.")
    
    return {
        "emotional_state": state.value,
        "should_offer_break": adapted.should_offer_break,
        "encouragement_level": adapted.encouragement_level,
        "tone_recommendation": adapted.tone,
        "sample_prefix": adapted.emotional_prefix,
        "sample_suffix": adapted.emotional_suffix
    }


@router.get("/human-coach/curriculum")
async def get_weekly_curriculum(user: User = Depends(get_current_user)):
    """
    Get a progressive weekly training plan based on weaknesses.
    
    Analyzes:
    - Recent game patterns
    - Identified weaknesses
    - What's been practiced already
    
    Returns:
        Focused training plan for the week.
    """
    from services.human_coach_service import create_human_coach
    
    user_doc = await db.users.find_one({"user_id": user.user_id})
    user_rating = user_doc.get("assessed_rating", 1200) if user_doc else 1200
    
    coach = await create_human_coach(db, user.user_id, user_rating)
    curriculum = await coach.generate_weekly_curriculum()
    
    return {
        "focus_area": curriculum.focus_area,
        "reason": curriculum.reason,
        "exercises": curriculum.exercises,
        "targets": {
            "games": curriculum.target_games,
            "puzzles": curriculum.target_puzzles,
            "sessions": curriculum.estimated_sessions
        },
        "concepts_to_practice": curriculum.concepts_to_practice,
        "motivation": curriculum.motivation_message
    }


@router.post("/human-coach/surface-memory")
async def surface_relevant_memory(
    request: dict,
    user: User = Depends(get_current_user)
):
    """
    Surface relevant memory for the current position/theme.
    
    Request body:
        {
            "current_fen": "...",           # Current position (optional)
            "current_theme": "fork",        # Current tactical theme (optional)
            "current_opening": "Italian"    # Current opening (optional)
        }
    
    Returns:
        Relevant memory connection if found.
    """
    from services.human_coach_service import create_human_coach
    
    user_doc = await db.users.find_one({"user_id": user.user_id})
    user_rating = user_doc.get("assessed_rating", 1200) if user_doc else 1200
    
    coach = await create_human_coach(db, user.user_id, user_rating)
    
    memory_msg = await coach.surface_relevant_memory(
        current_fen=request.get("current_fen", ""),
        current_theme=request.get("current_theme", ""),
        current_opening=request.get("current_opening", "")
    )
    
    return {
        "has_memory": memory_msg is not None,
        "message": memory_msg
    }


@router.post("/human-coach/mistake-response")
async def get_socratic_mistake_response(
    request: dict,
    user: User = Depends(get_current_user)
):
    """
    Get a human-like Socratic response to a mistake.
    
    Combines:
    - Socratic questioning (never gives answer first)
    - Emotional intelligence (adapts tone)
    - Memory (connects to past patterns)
    
    Request body:
        {
            "fen": "...",                   # Position before move
            "move_played": "Nf3",           # What they played
            "best_move": "Bxh7+",           # What was better
            "eval_loss": 150,               # Centipawns lost
            "position_type": "blunder",     # blunder, mistake, missed_tactic
            "emotional_context": {          # Optional
                "recent_results": ["loss", "loss"],
                "avg_move_time": 8,
                "blunders_this_game": 2
            }
        }
    
    Returns:
        Socratic dialogue with emotional adaptation.
    """
    from services.human_coach_service import get_socratic_response
    
    user_doc = await db.users.find_one({"user_id": user.user_id})
    user_rating = user_doc.get("assessed_rating", 1200) if user_doc else 1200
    
    response = await get_socratic_response(
        db=db,
        user_id=user.user_id,
        user_rating=user_rating,
        fen=request.get("fen", ""),
        move_played=request.get("move_played", ""),
        best_move=request.get("best_move", ""),
        eval_loss=request.get("eval_loss", 0),
        emotional_context=request.get("emotional_context")
    )
    
    return response


@router.post("/human-coach/session-summary")
async def get_session_summary(
    request: dict,
    user: User = Depends(get_current_user)
):
    """
    Get end-of-session summary with memory connection.
    
    Request body:
        {
            "session_result": "win",
            "concepts_covered": ["tactics", "development"],
            "mistakes_made": 3,
            "good_moves": 5
        }
    
    Returns:
        Summary that connects to long-term progress.
    """
    from services.human_coach_service import create_human_coach
    
    user_doc = await db.users.find_one({"user_id": user.user_id})
    user_rating = user_doc.get("assessed_rating", 1200) if user_doc else 1200
    
    coach = await create_human_coach(db, user.user_id, user_rating)
    
    summary = await coach.get_session_summary_with_memory(
        session_result=request.get("session_result", "draw"),
        concepts_covered=request.get("concepts_covered", []),
        mistakes_made=request.get("mistakes_made", 0),
        good_moves=request.get("good_moves", 0)
    )
    
    return {
        "summary": summary,
        "total_sessions": coach.memory.total_sessions + 1
    }



# ==================== OPENING MASTERY SYSTEM ====================

@router.get("/openings/available")
async def get_available_openings_list(user: User = Depends(get_current_user)):
    """
    Get list of all openings available to learn.
    
    Returns:
        List of openings with name, description, character, traps count.
    """
    from services.opening_mastery import get_available_openings
    
    return {"openings": get_available_openings()}


@router.get("/openings/{opening_key}")
async def get_opening_details_endpoint(
    opening_key: str,
    user: User = Depends(get_current_user)
):
    """
    Get full details of a specific opening.
    
    Returns:
        Opening details with variations, traps, key ideas.
    """
    from services.opening_mastery import get_opening_details
    
    details = get_opening_details(opening_key)
    if not details:
        raise HTTPException(status_code=404, detail="Opening not found")
    
    return details


@router.post("/openings/detect")
async def detect_opening_from_game(
    request: dict,
    user: User = Depends(get_current_user)
):
    """
    Detect which opening is being played from moves.
    
    Request body:
        {"moves": ["e4", "e5", "Nf3", "Nc6", "Bc4"]}
    
    Returns:
        Opening info if detected, with available teaching options.
    """
    from services.opening_mastery import detect_opening_from_moves, OpeningTeacher, get_user_opening_progress
    
    moves = request.get("moves", [])
    if not moves:
        return {"detected": False, "message": "No moves provided"}
    
    opening_info = detect_opening_from_moves(moves)
    if not opening_info:
        return {
            "detected": False,
            "message": "Opening not recognized yet. Keep playing!",
            "moves_played": len(moves)
        }
    
    # Check user's progress with this opening
    progress = await get_user_opening_progress(db, user.user_id, opening_info["opening_name"])
    
    # Get teaching introduction
    teacher = OpeningTeacher(opening_info["opening_key"], progress)
    intro = teacher.get_introduction()
    
    return {
        "detected": True,
        "opening": opening_info,
        "user_knows_opening": progress is not None and progress.mastery_level.value != "unknown",
        "teaching_options": intro.get("options", []),
        "introduction_message": intro.get("message", ""),
        "has_traps": opening_info.get("has_traps", False),
        "trap_names": opening_info.get("trap_names", [])
    }


@router.post("/openings/teach/start")
async def start_opening_teaching(
    request: dict,
    user: User = Depends(get_current_user)
):
    """
    Start teaching an opening (main line or trap).
    
    Request body:
        {
            "opening_key": "italian_game",
            "mode": "main_line" | "trap",
            "trap_index": 0  # Optional, for trap mode
        }
    
    Returns:
        Teaching session info with first instruction.
    """
    from services.opening_mastery import (
        OpeningTeacher, 
        get_user_opening_progress, 
        update_user_opening_progress,
        UserOpeningProgress,
        MasteryLevel
    )
    from datetime import datetime, timezone
    
    opening_key = request.get("opening_key")
    mode = request.get("mode", "main_line")
    trap_index = request.get("trap_index", 0)
    
    if not opening_key:
        raise HTTPException(status_code=400, detail="opening_key is required")
    
    # Get or create user progress
    progress = await get_user_opening_progress(db, user.user_id, opening_key)
    if not progress:
        # First time learning this opening
        from services.opening_feedback_admin_service import get_effective_opening_feedback
        
        # Try to get effective feedback first (static + admin override)
        effective_feedback = await get_effective_opening_feedback(db, opening_key)
        
        if effective_feedback:
            opening_name = effective_feedback.get("opening_name", opening_key)
        else:
            # Fallback to old OPENING_DATABASE
            from services.opening_mastery import OPENING_DATABASE
            opening_data = OPENING_DATABASE.get(opening_key)
            if not opening_data:
                raise HTTPException(status_code=404, detail="Opening not found")
            opening_name = opening_data.name
        
        progress = UserOpeningProgress(
            user_id=user.user_id,
            opening_name=opening_name,
            mastery_level=MasteryLevel.INTRODUCED,
            introduced_at=datetime.now(timezone.utc),
            last_practiced_at=datetime.now(timezone.utc),
            times_practiced=0,
            times_applied_in_games=0,
            correct_applications=0,
            traps_learned=[],
            variations_learned=[],
            quiz_scores=[],
            notes=""
        )
        await update_user_opening_progress(db, progress)
    
    # Create teacher and start teaching
    teacher = OpeningTeacher(opening_key, progress)
    
    if mode == "trap":
        result = teacher.start_trap_teaching(trap_index)
    else:
        result = teacher.start_main_line_teaching()
    
    return result


@router.post("/openings/teach/next-move")
async def get_next_teaching_move(
    request: dict,
    user: User = Depends(get_current_user)
):
    """
    Get the next move in the teaching sequence.
    
    Request body:
        {
            "opening_key": "italian_game",
            "mode": "main_line" | "trap",
            "current_move_index": 3
        }
    
    Returns:
        Next move instruction or completion message.
    """
    from services.opening_mastery import OpeningTeacher, get_user_opening_progress
    
    opening_key = request.get("opening_key")
    mode = request.get("mode", "main_line")
    move_index = request.get("current_move_index", 0)
    
    if not opening_key:
        raise HTTPException(status_code=400, detail="opening_key is required")
    
    progress = await get_user_opening_progress(db, user.user_id, opening_key)
    teacher = OpeningTeacher(opening_key, progress)
    
    # Start from the requested index
    if mode == "trap":
        teacher.start_trap_teaching()
        teacher.teaching_move_index = move_index
        return teacher._get_next_trap_move()
    else:
        teacher.start_main_line_teaching()
        teacher.teaching_move_index = move_index
        return teacher._get_next_teaching_move()


@router.get("/openings/progress")
async def get_user_opening_progress_list(user: User = Depends(get_current_user)):
    """
    Get all openings the user has learned or started learning.
    
    Returns:
        List of openings with mastery levels and stats.
    """
    from services.opening_mastery import get_all_user_openings
    
    openings = await get_all_user_openings(db, user.user_id)
    
    return {
        "openings_learned": openings,
        "total_openings_available": 5,  # Update as we add more
        "suggested_next": _suggest_next_opening(openings)
    }


def _suggest_next_opening(learned_openings: List[Dict]) -> Optional[str]:
    """Suggest the next opening to learn based on what user knows."""
    learned_names = {o["opening_name"].lower() for o in learned_openings}
    
    # Priority order for beginners
    priority = ["italian_game", "london_system", "queens_gambit", "sicilian_defense", "caro_kann"]
    
    for opening_key in priority:
        opening_name = opening_key.replace("_", " ").title()
        if opening_name.lower() not in learned_names:
            return opening_key
    
    return None


@router.post("/openings/quiz")
async def get_opening_quiz(
    request: dict,
    user: User = Depends(get_current_user)
):
    """
    Get a quiz question for an opening.
    
    Request body:
        {"opening_key": "italian_game"}
    
    Returns:
        Quiz question with answer (hidden until answered).
    """
    from services.opening_mastery import OpeningTeacher, get_user_opening_progress
    
    opening_key = request.get("opening_key")
    if not opening_key:
        raise HTTPException(status_code=400, detail="opening_key is required")
    
    progress = await get_user_opening_progress(db, user.user_id, opening_key)
    teacher = OpeningTeacher(opening_key, progress)
    
    quiz = teacher.get_quiz_question()
    
    if quiz.get("error"):
        raise HTTPException(status_code=404, detail=quiz["error"])
    correct_answer = str(quiz.get("answer") or "")
    correct_answers = [str(item) for item in (quiz.get("answers") or []) if item]
    if correct_answer and correct_answer not in correct_answers:
        correct_answers.append(correct_answer)
    if not correct_answers:
        raise HTTPException(status_code=409, detail="Quiz needs content repair")
    quiz_id = str(uuid.uuid4())
    await db.opening_quiz_sessions.insert_one({
        "quiz_id": quiz_id,
        "user_id": user.user_id,
        "opening_key": opening_key,
        "question_type": quiz.get("type"),
        "correct_answers": correct_answers,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "consumed": False,
    })
    return {
        "question": quiz.get("question"),
        "type": quiz.get("type"),
        "hint": quiz.get("hint"),
        "quiz_id": quiz_id,
        "grading": "server_owned",
    }


@router.post("/openings/quiz/answer")
async def check_quiz_answer(
    request: dict,
    user: User = Depends(get_current_user)
):
    """
    Check a quiz answer.
    
    Request body:
        {
            "opening_key": "italian_game",
            "quiz_id": "...",
            "answer": "Nf3"
        }
    
    Returns:
        Whether answer was correct with explanation.
    """
    from services.opening_mastery import (
        OpeningTeacher, 
        get_user_opening_progress,
        update_user_opening_progress
    )
    from datetime import datetime, timezone
    
    opening_key = request.get("opening_key")
    quiz_id = str(request.get("quiz_id") or "").strip()
    user_answer = request.get("answer", "").strip()

    if not opening_key or not quiz_id or not user_answer:
        raise HTTPException(
            status_code=400,
            detail="opening_key, quiz_id and answer are required",
        )
    quiz = await db.opening_quiz_sessions.find_one({
        "quiz_id": quiz_id,
        "user_id": user.user_id,
        "opening_key": opening_key,
        "consumed": False,
    })
    if not quiz:
        raise HTTPException(status_code=409, detail="Quiz is missing or already answered")
    correct_answers = [
        str(answer) for answer in (quiz.get("correct_answers") or []) if answer
    ]
    correct_answer = correct_answers[0] if correct_answers else ""
    if not correct_answers:
        raise HTTPException(status_code=409, detail="Quiz needs content repair")
    
    is_correct = user_answer.lower() in [a.lower() for a in correct_answers] if correct_answers else user_answer.lower() == correct_answer.lower()
    
    now = datetime.now(timezone.utc).isoformat()
    claimed = await db.opening_quiz_sessions.update_one(
        {"quiz_id": quiz_id, "user_id": user.user_id, "consumed": False},
        {"$set": {"consumed": True, "answered_at": now, "correct": is_correct}},
    )
    if claimed.modified_count != 1:
        raise HTTPException(status_code=409, detail="Quiz was already answered")
    await db.user_opening_progress.update_one(
        {"user_id": user.user_id, "opening_name": opening_key},
        {
            "$set": {
                "last_practiced_at": now,
                "evidence_status": "quiz_recall",
                "application_verified": False,
            },
            "$push": {"quiz_scores": {
                "quiz_id": quiz_id,
                "question_type": quiz.get("question_type"),
                "correct": is_correct,
                "timestamp": now,
            }},
            "$setOnInsert": {
                "user_id": user.user_id,
                "opening_name": opening_key,
                "mastery_level": "unknown",
            },
        },
        upsert=True,
    )
    
    return {
        "correct": is_correct,
        "correct_answer": correct_answer if not is_correct else None,
        "all_correct_answers": correct_answers if not is_correct else None,
        "message": "Correct! Well done!" if is_correct else f"Not quite. The answer is: {correct_answer}"
    }


@router.post("/openings/mark-practiced")
async def mark_opening_practiced(
    request: dict,
    user: User = Depends(get_current_user)
):
    """
    Mark an opening as practiced (after completing a teaching session).
    
    Request body:
        {
            "opening_key": "italian_game",
            "trap_learned": "Fried Liver Attack"  # Optional
        }
    
    Returns:
        Updated progress.
    """
    opening_key = request.get("opening_key")
    
    if not opening_key:
        raise HTTPException(status_code=400, detail="opening_key is required")
    
    now = datetime.now(timezone.utc).isoformat()
    await db.user_opening_progress.update_one(
        {"user_id": user.user_id, "opening_name": opening_key},
        {
            "$set": {
                "last_practiced_at": now,
                "evidence_status": "seen_only",
                "application_verified": False,
            },
            "$inc": {"lesson_views": 1},
            "$setOnInsert": {
                "user_id": user.user_id,
                "opening_name": opening_key,
                "mastery_level": "unknown",
            },
        },
        upsert=True,
    )
    return {
        "success": True,
        "evidence_status": "seen_only",
        "application_verified": False,
        "message": "Lesson viewed. I will look for this idea in your games."
    }



@router.get("/memory-lane")
async def get_memory_lane(user: User = Depends(get_current_user)):
    """
    Get "Memory Lane" - specific game memories for the coach to reference.
    
    Returns memorable moments from past games that the coach can reference,
    making it feel like a human coach who remembers your games.
    """
    global db
    import random
    
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    
    user_id = user.user_id
    first_name = user.name.split()[0] if user.name else "friend"
    
    # Get recent analyzed games with mistakes
    recent_games = await db.game_analyses.find(
        {"user_id": user_id},
        # PERF: drop the ~126KB decryption blobs (game-review only, unused here).
        {"decryption_v5_data": 0, "decryption_data": 0, "decryption_block": 0}
    ).sort("created_at", -1).limit(20).to_list(20)
    
    memories = []
    
    # 1. Find games with memorable mistakes
    for game in recent_games:
        game_date = game.get("created_at") or game.get("analyzed_at")
        if isinstance(game_date, str):
            try:
                from datetime import datetime
                game_date = datetime.fromisoformat(game_date.replace('Z', '+00:00'))
            except (ValueError, AttributeError):
                continue
        
        # Calculate how long ago
        if game_date:
            from datetime import datetime, timezone
            now = datetime.now(timezone.utc)
            if game_date.tzinfo is None:
                game_date = game_date.replace(tzinfo=timezone.utc)
            days_ago = (now - game_date).days
            
            if days_ago == 0:
                time_ref = "earlier today"
            elif days_ago == 1:
                time_ref = "yesterday"
            elif days_ago < 7:
                weekday = game_date.strftime("%A")
                time_ref = f"last {weekday}"
            elif days_ago < 14:
                time_ref = "last week"
            else:
                time_ref = f"{days_ago} days ago"
        else:
            time_ref = "recently"
        
        # Get blunders and mistakes - blunders can be an int or a list
        blunders = game.get("blunders", [])
        if isinstance(blunders, int):
            blunders = []  # Skip if it's just a count
        stockfish = game.get("stockfish_analysis", {})
        move_evals = stockfish.get("move_evaluations", [])
        
        # Find specific memorable mistakes from blunders list
        for mistake in (blunders[:2] if isinstance(blunders, list) else []):
            pattern = mistake.get("mistake_category", "")
            move = mistake.get("move_played", "")
            
            if pattern and move:
                # Generate Indian-English memory reference
                memory_templates = [
                    f"Arre {first_name}, remember {time_ref} when you played {move}? Same {pattern.replace('_', ' ')} pattern!",
                    f"Dekho, {time_ref} you had this same issue with {pattern.replace('_', ' ')}. You played {move} then too.",
                    f"I remember {time_ref} - you missed a similar tactic after {move}. Let's not repeat that!",
                    f"{first_name}, we've seen this before! {time_ref}, same {pattern.replace('_', ' ')} happened.",
                ]
                
                memories.append({
                    "type": "mistake_pattern",
                    "message": random.choice(memory_templates),
                    "game_id": game.get("game_id"),
                    "pattern": pattern,
                    "time_ref": time_ref,
                    "move": move
                })
        
        # Fallback: get memorable mistakes from move evaluations if no blunders list
        if not memories and move_evals:
            for eval in move_evals[:5]:
                if eval.get("evaluation") in ["blunder", "mistake"]:
                    move = eval.get("move", "")
                    cp_loss = eval.get("cp_loss", 0)
                    if move and cp_loss >= 100:
                        memory_templates = [
                            f"Remember {time_ref}? That {move} move cost you {cp_loss} centipawns. Let's be more careful!",
                            f"{first_name}, {time_ref} you played {move} and it was costly. Watch out for similar positions!",
                            f"Dekho {first_name}, {time_ref} you had a tough moment with {move}. Let's learn from it.",
                        ]
                        memories.append({
                            "type": "mistake_pattern",
                            "message": random.choice(memory_templates),
                            "game_id": game.get("game_id"),
                            "pattern": eval.get("evaluation"),
                            "time_ref": time_ref,
                            "move": move
                        })
                        break  # Only add one per game
    
    # 2. Find improvement moments
    if recent_games:
        # Look for games with good accuracy
        for game in recent_games[:5]:
            stockfish = game.get("stockfish_analysis", {})
            user_stats = stockfish.get("user_stats", {})
            accuracy = user_stats.get("accuracy", 0)
            
            if accuracy >= 85:
                game_date = game.get("created_at")
                if isinstance(game_date, str):
                    try:
                        game_date = datetime.fromisoformat(game_date.replace('Z', '+00:00'))
                        days_ago = (datetime.now(timezone.utc) - game_date.replace(tzinfo=timezone.utc)).days
                        if days_ago < 7:
                            time_ref = "this week" if days_ago > 1 else "recently"
                            memories.append({
                                "type": "good_game",
                                "message": f"Shabash {first_name}! Remember that {accuracy}% accuracy game {time_ref}? That's the level we're aiming for!",
                                "game_id": game.get("game_id"),
                                "accuracy": accuracy
                            })
                            break
                    except (ValueError, AttributeError):
                        pass
    
    # 3. Get recurring patterns from coach memory
    coach_memory = await db.coach_memory.find_one({"user_id": user_id}, {"_id": 0})
    if coach_memory:
        recurring = coach_memory.get("recurring_patterns", [])
        if recurring:
            pattern = recurring[0] if isinstance(recurring[0], str) else recurring[0].get("name", "")
            if pattern:
                memories.append({
                    "type": "recurring_pattern",
                    "message": f"Dekho {first_name}, you've had this {pattern.replace('_', ' ')} pattern multiple times. Today, let's break the habit!",
                    "pattern": pattern
                })
    
    # Limit to 3 most relevant memories
    return {
        "memories": memories[:3],
        "has_memories": len(memories) > 0,
        "coach_knows_you": len(recent_games) >= 3
    }



@router.get("/habit-challenge")
async def get_habit_challenge(user: User = Depends(get_current_user)):
    """
    Get "Breaking the Habit" challenge positions.
    
    Returns positions from user's past mistakes where they can practice
    finding the correct move. This is the ultimate personalized training.
    """
    raise HTTPException(
        status_code=410,
        detail="Use /api/training/pattern-puzzles/{pattern}; answers are server-owned.",
    )

    global db
    import random
    import chess
    
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    
    user_id = user.user_id
    first_name = user.name.split()[0] if user.name else "friend"
    
    # Get analyzed games with stockfish data
    recent_games = await db.game_analyses.find(
        {"user_id": user_id, "stockfish_analysis": {"$exists": True}},
        # PERF: drop the ~126KB decryption blobs (game-review only, unused here).
        {"decryption_v5_data": 0, "decryption_data": 0, "decryption_block": 0}
    ).sort("created_at", -1).limit(30).to_list(30)
    
    challenges = []
    patterns_seen = set()
    
    for game in recent_games:
        stockfish = game.get("stockfish_analysis", {})
        move_evals = stockfish.get("move_evaluations", [])
        user_color = game.get("user_color", "white")
        
        for eval_data in move_evals:
            # Find blunders and mistakes
            if eval_data.get("evaluation") not in ["blunder", "mistake"]:
                continue
            
            fen_before = eval_data.get("fen_before")
            best_move = eval_data.get("best_move")
            played_move = eval_data.get("move")
            cp_loss = eval_data.get("cp_loss", 0)
            
            if not fen_before or not best_move or cp_loss < 100:
                continue
            
            # Validate the position and move
            try:
                board = chess.Board(fen_before)
                # Verify best_move is legal
                try:
                    board.parse_san(best_move)
                except:
                    try:
                        board.parse_uci(best_move)
                    except:
                        continue
            except:
                continue
            
            # Create a unique pattern key to avoid duplicates
            pattern_key = f"{eval_data.get('evaluation')}_{played_move}"
            if pattern_key in patterns_seen:
                continue
            patterns_seen.add(pattern_key)
            
            # Generate challenge message in Indian-English
            challenge_messages = [
                f"Dekho {first_name}, this is where you played {played_move}. Can you find the better move?",
                f"Remember this position? You played {played_move} here. What should you have done?",
                f"Arre {first_name}! This position cost you {cp_loss} centipawns. Find the right move!",
                f"Let's fix this habit. You played {played_move} - what's stronger?",
            ]
            
            challenges.append({
                "challenge_id": f"habit_{game.get('game_id', 'unknown')}_{eval_data.get('move_number', 0)}",
                "fen": fen_before,
                "correct_move": best_move,
                "your_move": played_move,
                "cp_loss": cp_loss,
                "mistake_type": eval_data.get("evaluation"),
                "game_id": game.get("game_id"),
                "move_number": eval_data.get("move_number"),
                "user_color": user_color,
                "message": random.choice(challenge_messages),
                "hint": f"Think about what {played_move} allows your opponent to do...",
            })
            
            # Limit to 5 challenges per request
            if len(challenges) >= 5:
                break
        
        if len(challenges) >= 5:
            break
    
    # Shuffle to keep it fresh
    random.shuffle(challenges)
    
    return {
        "challenges": challenges[:5],
        "has_challenges": len(challenges) > 0,
        "total_mistakes_found": len(patterns_seen),
        "coach_message": f"Chalo {first_name}, let's break some bad habits! I found {len(challenges)} positions from your games where you can practice."
        if challenges else f"Great job {first_name}! Not many mistakes to practice. Keep playing and I'll find areas to improve."
    }


@router.post("/habit-challenge/check")
async def check_habit_challenge(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """
    Check if user's answer to a habit challenge is correct.
    
    Body:
    - challenge_id: The challenge ID
    - user_move: The move user played (SAN or UCI)
    - fen: The position FEN
    - correct_move: The correct move
    """
    raise HTTPException(
        status_code=410,
        detail="Use /api/training/puzzle-attempt with puzzle_id and played_uci.",
    )

    global db
    import chess
    
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    
    request.get("challenge_id")
    user_move = request.get("user_move", "")
    fen = request.get("fen", "")
    correct_move = request.get("correct_move", "")
    
    if not user_move or not fen or not correct_move:
        raise HTTPException(status_code=400, detail="Missing required fields")
    
    first_name = user.name.split()[0] if user.name else "friend"
    
    try:
        board = chess.Board(fen)
        
        # Parse user move (try SAN first, then UCI)
        try:
            user_chess_move = board.parse_san(user_move)
            user_uci = user_chess_move.uci()
        except:
            try:
                user_chess_move = board.parse_uci(user_move)
                user_uci = user_move
            except:
                return {
                    "correct": False,
                    "message": f"Hmm, that move doesn't look valid. Try again, {first_name}!",
                    "correct_move": correct_move
                }
        
        # Parse correct move
        try:
            correct_chess_move = board.parse_san(correct_move)
            correct_uci = correct_chess_move.uci()
        except:
            try:
                correct_chess_move = board.parse_uci(correct_move)
                correct_uci = correct_move
            except:
                return {
                    "correct": False,
                    "message": "Something went wrong. Let's try another position.",
                    "correct_move": correct_move
                }
        
        # Check if moves match
        is_correct = user_uci == correct_uci
        
        if is_correct:
            success_messages = [
                f"Shabash {first_name}! That's exactly right! You're breaking the habit!",
                f"Perfect! You found {correct_move}. Keep this up!",
                f"Excellent {first_name}! This is how you improve - one position at a time.",
                f"Bahut accha! {correct_move} is the move. You're learning!",
            ]
            import random
            return {
                "correct": True,
                "message": random.choice(success_messages),
                "correct_move": correct_move
            }
        else:
            # Not correct - give encouragement
            wrong_messages = [
                f"Not quite, {first_name}. The best move was {correct_move}. Can you see why?",
                f"Close! But {correct_move} was stronger. Think about what it threatens.",
                f"Koi baat nahi! The answer was {correct_move}. Let's try the next one.",
                f"Good try! {correct_move} was the key move here. Onwards!",
            ]
            import random
            return {
                "correct": False,
                "message": random.choice(wrong_messages),
                "correct_move": correct_move,
                "your_move": user_move
            }
            
    except Exception as e:
        logger.error(f"Error checking habit challenge: {e}")
        return {
            "correct": False,
            "message": "Something went wrong. Let's try another position.",
            "correct_move": correct_move
        }


@router.get("/pattern-progress")
async def get_pattern_progress(user: User = Depends(get_current_user)):
    """v72 (2026-05-23) — P2 detector memory. Returns the user's
    per-pattern miss aggregates from the user_pattern_events
    collection. UI consumes this to show "patterns you're working on"
    insights. Empty patterns list when the user has no recorded
    misses yet (new user / pre-v72 corpus).

    See services/pattern_progress_aggregator.py for shape.
    """
    from services.pattern_progress_aggregator import get_user_pattern_progress
    return await get_user_pattern_progress(db, user.user_id)


# ==================== PERSONALIZED MOMENTS (email landing pages) ====================
# Every coaching email's CTA links here. The topic registry guarantees that
# email promise = page delivery. See services/moments_topic_registry.py +
# docs/email_page_contract.md.

@router.get("/coaching-context/{surface}")
async def get_coaching_context(
    surface: str,
    game_id: Optional[str] = None,
    user: User = Depends(get_current_user),
):
    """Return the default-off canonical context for one core surface."""
    from services.focus_bridge import (
        COACHING_CONTEXT_SURFACES,
        build_coaching_context,
    )

    if surface not in COACHING_CONTEXT_SURFACES:
        raise HTTPException(status_code=404, detail="Unknown coaching surface")
    context = await build_coaching_context(
        db,
        user.user_id,
        surface=surface,
        game_id=game_id,
    )
    if context is None:
        raise HTTPException(status_code=404, detail="Coaching context is not enabled")
    return context


# Surfaces allowed to ask for the personal curriculum. Keep in step with the
# `surface=` values the frontend actually sends -- see
# tests/test_curriculum_surface_contract.py, which enumerates them.
CURRICULUM_SURFACES = frozenset({
    None,
    "home",
    "learn",
    "progress",
    "play_with_coach",   # CoachPlaySetup.jsx
    "coach_play",        # focus_bridge spelling of the same screen
    "lab",               # Dashboard.jsx (the Lab page), two strips
    "game_review",       # AllGames.jsx
})


@router.get("/last-game-card")
async def get_last_game_card(user: User = Depends(get_current_user)):
    """Who was the better player in the game he just finished.

    Computed from both sides of the PGN, which nothing else in the product
    does, and cached per game because a finished game's answer never changes.
    Returns 204 rather than an error shape when there is nothing to say: a
    home page with no last game should render nothing, not an apology.
    """
    from services.both_sides_review import last_game_card

    card = await last_game_card(db, user.user_id)
    if not card:
        return Response(status_code=204)
    return card


@router.get("/personal-curriculum")
async def get_personal_curriculum(
    surface: Optional[str] = Query(default=None),
    user: User = Depends(get_current_user),
):
    """Return the one default-off curriculum decision shared by Home/Learn."""
    from services.personal_curriculum import build_player_curriculum

    # Play With Coach sends surface="play_with_coach" (CoachPlaySetup.jsx and
    # ~10 sibling components use that spelling). It was missing here, so the
    # PWC page took a 400 on every load and silently ran with no personal
    # curriculum at all -- the client .catch()es it, so nothing surfaced.
    # "coach_play" is accepted too because focus_bridge.COACHING_CONTEXT_SURFACES
    # uses that spelling for the same surface; both must resolve.
    if surface not in CURRICULUM_SURFACES:
        raise HTTPException(status_code=400, detail="Unknown curriculum surface")
    result = await build_player_curriculum(db, user.user_id)
    if result.get("enabled") and surface == "home":
        from services.phase8_release_evidence import record_phase8_reach_event

        decision_id = str(
            ((result.get("decision") or {}).get("decision_id") or "current")
        )
        await record_phase8_reach_event(
            db,
            user.user_id,
            step="home_focus_served",
            source_id=decision_id,
        )
    return result

async def _diagnostic_focus_fallback(user_id: str):
    """A focus the player earned by answering positions, not by playing games.

    Returns the same shape the endpoint returns, with provenance attached, or
    None when there is nothing to say. Reads only.
    """
    try:
        memory = await db.coach_memory.find_one(
            {"user_id": user_id},
            {"_id": 0, "learning.current_focus": 1, "learning.focus_source": 1},
        )
    except Exception:
        return None
    learning = (memory or {}).get("learning") or {}
    topic = str(learning.get("current_focus") or "").strip()
    if not topic or learning.get("focus_source") != "diagnostic":
        return None

    label = topic.replace("_", " ").strip()
    return {
        "has_focus": True,
        "has_strength": False,
        "provisional": True,
        "focus_source": "diagnostic",
        "topic_key": topic,
        "topic_label": label[:1].upper() + label[1:] if label else topic,
        "days_remaining": None,
        "baseline_metric": None,
        "current_metric": None,
        "moments_page_topic": topic,
        "runners_up": [],
        # Said plainly, because it is a read of twenty positions and not of
        # the player's own games.
        "evidence_note": (
            "From the positions you played me. Once I have seen a few of your "
            "own games I will sharpen this."
        ),
    }


@router.get("/active-focus")
async def get_active_focus(user: User = Depends(get_current_user)):
    """Return the user's currently-locked coaching focus (if any).

    Consumed by:
      - HomePage — renders the big "Your focus: X — N days left" card
      - Email generator — anchors subject/body to the focus topic
      - Lab page — filters Coach's Pick to prefer games with this pattern

    Shape:
      {
        "has_focus": bool,
        "topic_key": str,        # e.g. "piece_safety"
        "topic_label": str,      # human-readable
        "days_remaining": int,   # until lock expires
        "baseline_metric": {...},
        "current_metric": {...} | null,
        "moments_page_topic": str,  # → /coach/moments/<this>
        "runners_up": [...]      # top-3 alternate patterns for blended coaching
      }
    """
    # Default-off migration seam. Eligible flag-on users receive the canonical
    # context before this legacy handler can re-query Mongo or recompute trend.
    # Ineligible and flag-off users retain the byte-for-byte legacy path.
    from services.focus_bridge import build_coaching_context
    coaching_context = await build_coaching_context(
        db,
        user.user_id,
        surface="home",
    )
    if coaching_context is not None:
        # THIS RETURN IS THE LIVE PATH, and anything added only to the legacy
        # block below is dead for every flag-on user. The practice offer was
        # added there first and came back null on prod, which is how this was
        # found; `runners_up` is documented in this function's own shape above
        # and is likewise absent from this payload.
        from services.motif_drill_service import practice_offer
        offer = await practice_offer(db, user.user_id)
        resp = {
            "has_focus": coaching_context.get("primary_focus") is not None,
            "has_strength": False,
            "coaching_context": coaching_context,
        }
        if offer:
            resp["tactic_practice"] = offer
        return resp

    from services.primary_weakness_picker import COLLECTION
    from datetime import datetime, timezone
    # Weakness focus: any doc without an explicit type OR type="weakness"
    focus = await db[COLLECTION].find_one(
        {"user_id": user.user_id, "status": "active",
         "$or": [{"type": {"$exists": False}}, {"type": "weakness"}]},
        {"_id": 0}
    )
    # Strength focus: separate doc with type="strength"
    strength = await db[COLLECTION].find_one(
        {"user_id": user.user_id, "status": "active", "type": "strength"},
        {"_id": 0}
    )
    from services.detector_quality import (
        QualitySurface,
        can_influence,
        focus_document_is_authorized,
        shape_quality_id,
    )
    if focus and not focus_document_is_authorized(focus):
        focus = None
    if strength and strength.get("kind") == "pattern":
        _metric_key = str(strength.get("metric_key") or "")
        _pattern_id = _metric_key
        if _metric_key.startswith("pattern_") and _metric_key.endswith("_rate"):
            _pattern_id = _metric_key[len("pattern_"):-len("_rate")]
        if not can_influence(
            shape_quality_id(_pattern_id), QualitySurface.PLAN
        ):
            strength = None
    if not focus and not strength:
        # No proven focus. A player who has answered the diagnostic still told
        # us something, and it is sitting in coach_memory where the picker
        # cannot see it: user_active_focus is game evidence, gated on 10
        # analysed games, and services/accepted_cause_service.py explains at
        # length why a second writer into that collection is unsafe -- its
        # one-active-row invariant is enforced by an unsorted find_one, so a
        # competing row makes "the user's focus" non-deterministic across five
        # consumers. So this is read-side only: nothing is written, and the
        # payload says exactly where it came from.
        #
        # Marked provisional so no caller mistakes twenty puzzles for
        # board-verified evidence. Reported 2026-09-14: a player finished the
        # diagnostic and the home page still had no focus to show.
        provisional = await _diagnostic_focus_fallback(user.user_id)
        if provisional:
            return provisional
        return {"has_focus": False, "has_strength": False}

    # days_remaining
    days_remaining = None
    lu = focus.get("locked_until")
    if lu:
        try:
            from services.focus_bridge import _to_dt
            lu_dt = _to_dt(lu)
            if lu_dt is None:
                raise ValueError("invalid locked_until")
            days_remaining = max(0, (lu_dt - datetime.now(timezone.utc)).days)
        except Exception:
            pass

    # Coach-friendly label for the topic
    LABELS = {
        "piece_safety": "Piece safety",
        "ignoring_king_safety_threats": "King safety",
        "fork_misses": "Spotting forks",
        "discovered_attack_misses": "Discovered attacks",
        "removal_of_defender_misses": "Removing defenders",
        "neglecting_development": "Piece development",
        "poor_piece_activity": "Piece activity",
        "pawn_structure_damage": "Pawn structure",
        "king_activity_neglect": "Endgame king play",
        "threat_awareness": "Reading opponent threats",
        "punish_blunders": "Punishing opponent mistakes",
    }
    resp = {
        "has_focus": bool(focus),
        "has_strength": bool(strength),
    }
    if focus:
        # 2026-07-03 (P2): 14-day activity grid + streak. Answers "which
        # days did the user actually play a game since the focus started?"
        # A dot goes green when there's an analyzed game on that day.
        from datetime import datetime as _dt, timezone as _tz, timedelta as _td
        try:
            from services.focus_bridge import _to_dt
            started_dt = _to_dt(focus.get("started_at"))
            if started_dt is None:
                raise ValueError("invalid started_at")
            today = _dt.now(_tz.utc)
            day_grid = []
            days_played_in_a_row = 0
            for i in range(14):
                day = (started_dt + _td(days=i)).date()
                if day > today.date():
                    day_grid.append({"day": i + 1, "date": day.isoformat(), "state": "future"})
                    continue
                day_start_iso = f"{day.isoformat()}T00:00:00+00:00"
                day_end_iso = f"{day.isoformat()}T23:59:59+00:00"
                n_games_today = await db.games.count_documents({
                    "user_id": user.user_id,
                    "is_analyzed": True,
                    "date_played": {"$gte": day_start_iso, "$lte": day_end_iso},
                })
                state = "played" if n_games_today > 0 else ("today" if day == today.date() else "missed")
                day_grid.append({
                    "day": i + 1,
                    "date": day.isoformat(),
                    "state": state,
                    "n_games": n_games_today,
                })
            # Streak: consecutive played days from the START ending at today or the last played day
            streak = 0
            for entry in day_grid:
                if entry["state"] == "played":
                    streak += 1
                elif entry["state"] in ("missed", "today"):
                    streak = 0 if entry["state"] == "missed" else streak
                    if entry["state"] == "missed":
                        break
        except Exception:
            day_grid = []
            streak = 0
        resp["day_grid"] = day_grid
        resp["current_streak_days"] = streak

        # 2026-07-03: Trend delta since focus started vs baseline.
        # Answers "am I actually improving on my focus this week?"
        try:
            from services.focus_bridge import get_active_focus_bundle
            from services.focus_recall_stats import compute_focus_recall_stats
            bundle = await get_active_focus_bundle(db, user.user_id)
            if bundle:
                stats = await compute_focus_recall_stats(db, user.user_id, bundle)
                baseline_rate = None
                since_rate = None
                lifetime_events = stats.get("lifetime_events") or 0
                lifetime_games = stats.get("lifetime_games") or 0
                since_events = stats.get("since_focus_events") or 0
                since_games = stats.get("since_focus_games") or 0
                if lifetime_games > 0:
                    baseline_rate = round(lifetime_events / lifetime_games, 3)
                if since_games > 0:
                    since_rate = round(since_events / since_games, 3)
                delta_pct = None
                trend = None
                if baseline_rate is not None and since_rate is not None and baseline_rate > 0:
                    delta = (since_rate - baseline_rate) / baseline_rate
                    delta_pct = round(delta * 100, 1)
                    if delta_pct <= -20:
                        trend = "improving"
                    elif delta_pct >= 20:
                        trend = "regressing"
                    else:
                        trend = "steady"
                resp["focus_trend"] = {
                    "baseline_events_per_game": baseline_rate,
                    "since_focus_events_per_game": since_rate,
                    "delta_pct_vs_baseline": delta_pct,
                    "trend": trend,
                    "since_focus_events": since_events,
                    "since_focus_games": since_games,
                    "days_since_focus_start": stats.get("days_since_focus_start"),
                }
        except Exception:
            pass

        resp.update({
            "topic_key": focus.get("topic_key"),
            # Plain name only. `coaching_label` carries strings like "Missed tactic
            # (81% critical)", which is a number the student cannot act on and
            # jargon they did not ask for.
            "topic_label": LABELS.get(focus.get("topic_key"), focus.get("topic_key")),
            "coaching_narrative": focus.get("coaching_narrative"),
            "subtype_histogram": focus.get("subtype_histogram"),
            "days_remaining": days_remaining,
            "started_at": focus.get("started_at"),
            "locked_until": focus.get("locked_until"),
            "baseline_metric": focus.get("baseline_metric"),
            "current_metric": focus.get("current_metric"),
            "moments_page_topic": focus.get("moments_page_topic") or "piece_safety",
            "runners_up": focus.get("runners_up") or [],
            "picker_score": focus.get("picker_score"),
            "picker_evidence_count": focus.get("picker_evidence_count"),
            "rating_band": focus.get("rating_band"),
            "rating_confidence": focus.get("rating_confidence"),
        })
        # The tactical-eye reading already names the shape this player takes
        # least often, and until now it reached no screen on Home -- it was
        # computed, stored and only rendered inside the Progress card, which
        # itself only renders for the quarter of players the diagnosis speaks
        # to. This is the offer, not the diagnosis; see
        # motif_drill_service.practice_offer on why it does not read the cut.
        from services.motif_drill_service import practice_offer
        offer = await practice_offer(db, user.user_id)
        if offer:
            resp["tactic_practice"] = offer
        # PIC is an additive default-off projection from the same focus and
        # observation authorities. While enabled, suppress the legacy
        # events-per-game trend so it cannot claim improvement from incomplete
        # simple_hang absence.
        from services.focus_bridge import get_pic_focus_projection
        pic = await get_pic_focus_projection(db, user.user_id, focus=focus)
        if pic is not None:
            resp.pop("focus_trend", None)
            resp["personal_improvement_cycle"] = pic
    if strength:
        resp["strength"] = {
            "label": strength.get("label"),
            "narrative": strength.get("narrative"),
            "kind": strength.get("kind"),
            "metric_key": strength.get("metric_key"),
            "user_value": strength.get("user_value"),
            "cohort_mean": strength.get("cohort_mean"),
            "z_score": strength.get("z_score"),
            "multiple_of_cohort": strength.get("multiple_of_cohort"),
            "baseline_band": strength.get("baseline_band"),
            "baseline_fallback": strength.get("baseline_fallback"),
        }
    return resp


@router.post("/active-focus/focus-game/commit")
async def commit_active_focus_game(user: User = Depends(get_current_user)):
    """Commit the next newly imported game as the user's Focus Game."""
    from services.focus_game_service import commit_next_focus_game
    try:
        pending = await commit_next_focus_game(db, user.user_id)
        return {"success": True, "pending_focus_game": pending}
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/active-focus/focus-game/cancel")
async def cancel_active_focus_game(user: User = Depends(get_current_user)):
    """Cancel a waiting Focus Game commitment before import."""
    from services.focus_game_service import cancel_focus_game_commitment
    try:
        pending = await cancel_focus_game_commitment(db, user.user_id)
        return {"success": True, "pending_focus_game": pending}
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/active-focus/focus-game/correct")
async def correct_active_focus_game(
    game_id: str = Body(..., embed=True),
    user: User = Depends(get_current_user),
):
    """Reject a wrongly claimed game and wait for the next imported game."""
    from services.focus_game_service import correct_claimed_focus_game
    try:
        pending = await correct_claimed_focus_game(db, user.user_id, game_id)
        return {"success": True, "pending_focus_game": pending}
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.get("/personal-moments/{topic}")
async def get_personal_moments(topic: str, user: User = Depends(get_current_user)):
    """Return 3 specific moments from THIS user's recent games matching a
    coaching topic. Feeds the /coach/moments/:topic frontend page that
    every re-engagement email links to.

    The topic must exist in services/moments_topic_registry.TOPICS — that
    list is also what email-generator scripts pull from, so promise/delivery
    can never drift. New topic = add to registry, frontend renders it
    automatically.
    """
    from services.moments_topic_registry import get_topic
    try:
        t = get_topic(topic)
    except KeyError:
        raise HTTPException(status_code=404, detail=f"Unknown topic: {topic}")

    moments = await t["filter"](db, user.user_id, limit=3)
    return {
        "topic_key": t["key"],
        "label": t["label"],
        "subtitle": t["subtitle"],
        "explainer": t["explainer"],
        "moments": moments,
        "user_id": user.user_id,
    }
