"""
Reflect Routes
==============

Handles the Reflection Engine - post-game analysis and learning.

Core Endpoints:
- GET /reflect/pending - Get games needing reflection
- GET /reflect/pending/count - Get count for badge
- GET /reflect/game/{game_id}/moments - Get critical moments for reflection
- POST /reflect/submit - Submit reflection for a moment
- POST /reflect/game/{game_id}/complete - Mark game as reflected
- POST /reflect/moment/contextual-tags - Get AI-generated contextual tags
- POST /reflect/explain-moment - Get coach explanation for a moment

V1 Engine (Deterministic):
- GET /reflect/v1/profile - Get user's adaptive reflection profile
- POST /reflect/v1/quick-tags - Generate rating-adaptive quick tags
- POST /reflect/v1/submit - Submit V1 reflection session
- GET /reflect/v1/post-loss/{game_id} - Post-loss recovery screen
"""

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from typing import Optional, List
from datetime import datetime, timezone
import uuid
import logging
import re

logger = logging.getLogger(__name__)

# Create router for reflect endpoints
router = APIRouter(prefix="/reflect", tags=["Reflect"])

# Database reference - will be set by server.py
db = None

def set_db(database):
    """Set the database reference for reflect routes"""
    global db
    db = database


# Import User model and get_current_user from auth routes
from routes.auth import User, get_current_user
from services.access_scope import user_scope_filter

# Import reflection services (note: these are in the backend root, not services/)
from reflect_service import (
    get_games_needing_reflection,
    get_pending_reflection_count,
    get_game_moments,
    process_reflection,
    mark_game_reflected,
    generate_contextual_tags
)

from position_analysis_service import (
    generate_verified_insight,
    build_llm_prompt_with_facts,
    validate_llm_output
)

# Reflection Engine V1 imports (scattered across modules)
from reflect_constants import (
    REFLECT_RULES_VERSION,
    RewardEventType,
    get_reflection_style,
    get_rating_band,
    INTENT_BY_RATING,
    INTENT_LABELS,
)
from quick_tag_registry import generate_quick_tags
from awareness_gap_rules import evaluate_awareness_gap
from adaptive_profile_engine import get_adaptive_profile, get_adaptive_profile_sync
from reward_message_service import get_reward_message, get_post_loss_message


# ==================== MODELS ====================

class ReflectionSubmission(BaseModel):
    game_id: str
    moment_index: int
    moment_fen: str
    user_thought: str
    user_move: str
    best_move: str
    eval_change: float = 0.0
    move_number: Optional[int] = None


class ContextualTagsRequest(BaseModel):
    """Request for generating contextual quick-tags based on position."""
    fen: str
    user_move: str
    best_move: str
    eval_change: float = 0.0


class MomentExplanationRequest(BaseModel):
    fen: str
    user_move: str
    best_move: str
    eval_change: float = 0.0
    type: str = "mistake"


class ReflectEngineTagsRequest(BaseModel):
    """Request for V1 quick tag generation"""
    fen: str
    user_move: str
    best_move: str
    mistake_category: str
    cp_loss: float = 0.0
    time_remaining_sec: Optional[int] = None
    move_number: int = 0


class ReflectSessionSubmitRequest(BaseModel):
    """Request to complete a reflection session"""
    game_id: str
    move_index: int
    fen: str
    user_move: str
    best_move: str
    mistake_category: str
    intent: str
    intent_confidence: str
    selected_quick_tags: List[str]
    auto_tag_candidates_shown: List[str] = []
    free_text: Optional[str] = ""
    cp_loss: float = 0.0
    time_remaining_sec: Optional[int] = None
    move_number: int = 0
    completed_in_seconds: int = 0
    game_ended_at: Optional[str] = None


class GameReviewEventReflectionRequest(BaseModel):
    """Options-only response to a server-stored Game Review prompt."""
    game_id: str
    event_id: str
    prompt_id: str
    shown_option_ids: List[str]
    selected_option_id: str
    elapsed_ms: int = 0
    answered_before_reveal: bool = True


class GameReviewTapRequest(BaseModel):
    """Board-tap answers for one Game Review moment. The server grades them."""
    game_id: str
    event_id: str
    picks: List[dict] = []
    tapped: List[str] = []
    seen_in_game: Optional[str] = None
    better: List[str] = []


class GameReviewTapTryRequest(BaseModel):
    game_id: str
    event_id: str
    uci: str


class GameReviewTapBetterRequest(BaseModel):
    game_id: str
    event_id: str
    uci: Optional[str] = None


# ==================== CORE ENDPOINTS ====================

@router.get("/pending")
async def get_pending_reflections(user: User = Depends(get_current_user)):
    """Get games that need reflection - most recent first."""
    global db
    games = await get_games_needing_reflection(db, user.user_id, limit=5)
    return {"games": games}


@router.get("/pending/count")
async def get_reflection_count(user: User = Depends(get_current_user)):
    """Get count of games needing reflection for badge display."""
    global db
    count = await get_pending_reflection_count(db, user.user_id)
    return {"count": count}


@router.get("/game/{game_id}/moments")
async def get_reflection_moments(game_id: str, user: User = Depends(get_current_user)):
    """Get critical moments from a game for reflection."""
    global db
    moments = await get_game_moments(db, user.user_id, game_id)
    return {"moments": moments}


@router.post("/submit")
async def submit_reflection(data: ReflectionSubmission, user: User = Depends(get_current_user)):
    """Submit a reflection for a critical moment."""
    global db
    result = await process_reflection(
        db,
        user.user_id,
        data.game_id,
        data.moment_index,
        data.moment_fen,
        data.user_thought,
        data.user_move,
        data.best_move,
        data.eval_change,
        data.move_number
    )
    return result


@router.post("/game/{game_id}/complete")
async def complete_game_reflection(game_id: str, user: User = Depends(get_current_user)):
    """Mark a game as fully reflected on."""
    global db
    result = await mark_game_reflected(db, user.user_id, game_id)
    return result


@router.post("/moment/contextual-tags")
async def get_contextual_tags_endpoint(data: ContextualTagsRequest, user: User = Depends(get_current_user)):
    """
    Generate contextual quick-tag options based on the actual chess position.
    Uses verified position analysis to infer what the user might have been thinking.
    """
    result = generate_contextual_tags(
        data.fen,
        data.user_move,
        data.best_move,
        data.eval_change
    )
    return result


_PAWN_NUMBER_RX = re.compile(r"\b\d+(?:\.\d+)?\s*pawns?\b|\bpawns? (?:of|worth of) advantage\b", re.I)


def _engine_line(fen: str, user_move_san: str, plies: int = 6) -> List[str]:
    """The move played and the engine's best play after it, in SAN. [] if unknown."""
    import chess
    import chess.engine
    from services.engine_pool import warm_engine_scope
    from services.fast_eval_service import PASS_B_NODES

    try:
        board = chess.Board(fen)
        played = board.parse_san(user_move_san)
        line = [board.san(played)]
        board.push(played)
        if board.is_game_over():
            return line
        with warm_engine_scope(full_strength=True) as engine:
            info = engine.analyse(board, chess.engine.Limit(nodes=PASS_B_NODES))
        for move in (info.get("pv") or [])[:plies]:
            line.append(board.san(move))
            board.push(move)
        return line
    except Exception as exc:  # noqa: BLE001 - no line means we cannot tell
        logger.info("reflect: no engine line for %s: %s", user_move_san, type(exc).__name__)
        return []


def piece_simply_taken(fen: str, line: List[str]) -> Optional[str]:
    """"On e5 your queen can be taken by the knight on f3." -- or None.

    Read off the board (line_balance.lost_or_not), never from the model. The
    tester's ...Qe5 was explained as "less control of the center ... 8.3
    pawns" when the knight on f3 simply took the queen (report_2026-12-14,
    item 5)."""
    import chess
    from services.line_balance import LOST, lost_or_not

    verdict, piece = lost_or_not(fen, line, taken_at=1)
    if verdict != LOST or not piece:
        return None
    board = chess.Board(fen)
    board.push_san(line[0])
    reply = board.parse_san(line[1])
    taker = board.piece_at(reply.from_square)
    if taker is None:
        return None
    return (f"On {chess.square_name(reply.to_square)} your {piece} can be taken by the "
            f"{chess.piece_name(taker.piece_type)} on {chess.square_name(reply.from_square)}.")


@router.post("/explain-moment")
async def explain_moment(data: MomentExplanationRequest, user: User = Depends(get_current_user)):
    """
    Get a coach-style explanation of what happened at this moment.
    Uses VERIFIED position analysis - no LLM hallucinations.
    """
    from llm_service import call_llm
    
    try:
        # Step 1: Generate verified insights from actual position analysis
        verified = generate_verified_insight(
            data.fen,
            data.user_move,
            data.best_move,
            data.eval_change
        )

        # Step 1b: a piece that is simply taken IS the explanation, and the
        # board says it, not the model.
        import asyncio
        line = await asyncio.to_thread(_engine_line, data.fen, data.user_move)
        taken = piece_simply_taken(data.fen, line) if line else None
        if taken:
            return {
                "impact": taken,
                "better_plan": verified["verified_better_plan"],
                "verified": True,
                "source": "board",
            }
        
        # Step 2: Get LLM to elaborate on verified facts (optional enhancement)
        prompt = build_llm_prompt_with_facts(
            data.fen,
            data.user_move,
            data.best_move,
            data.eval_change
        )
        
        try:
            response = await call_llm(
                system_message="You are a supportive chess coach. ONLY use the verified facts provided. Never make up piece locations.",
                user_message=prompt,
                model="gpt-4o-mini"
            )
            
            import json
            response_clean = response.strip()
            if response_clean.startswith("```json"):
                response_clean = response_clean[7:]
            if response_clean.startswith("```"):
                response_clean = response_clean[3:]
            if response_clean.endswith("```"):
                response_clean = response_clean[:-3]
            
            llm_result = json.loads(response_clean)
            
            # Step 3: Validate LLM output against position facts
            is_valid, errors = validate_llm_output(
                json.dumps(llm_result), 
                verified["position_facts"]
            )
            
            # No engine number reaches a student ("8.3 pawns of advantage").
            if _PAWN_NUMBER_RX.search(json.dumps(llm_result)):
                is_valid, errors = False, ["pawn number in the text"]

            if is_valid:
                return {
                    "impact": llm_result.get("impact", verified["verified_impact"]),
                    "better_plan": llm_result.get("better_plan", verified["verified_better_plan"]),
                    "verified": True
                }
            else:
                logger.warning(f"LLM validation failed: {errors}")
                return {
                    "impact": verified["verified_impact"],
                    "better_plan": verified["verified_better_plan"],
                    "verified": True,
                    "fallback": True
                }
                
        except Exception as llm_error:
            logger.error(f"LLM error: {llm_error}")
            return {
                "impact": verified["verified_impact"],
                "better_plan": verified["verified_better_plan"],
                "verified": True,
                "fallback": True
            }
            
    except Exception as e:
        logger.error(f"Error analyzing moment: {e}")
        return {
            "impact": f"Your move {data.user_move} wasn't the best in this position.",
            "better_plan": f"The move {data.best_move} was stronger here.",
            "error": True
        }


# ==================== V1 ENGINE ENDPOINTS ====================

@router.get("/v1/profile")
async def get_reflection_profile(user: User = Depends(get_current_user)):
    """
    Get user's adaptive reflection profile.
    Frontend uses this to configure UX - no hardcoded values in React.
    """
    global db
    
    # Get user's rating
    user_doc = await db.users.find_one({"user_id": user.user_id})
    rating = user_doc.get("assessed_rating", 1200) if user_doc else 1200
    
    profile = await get_adaptive_profile(user.user_id, rating, db)
    profile["rule_version"] = REFLECT_RULES_VERSION
    
    # Add rating-aware reflection style
    rating_band = get_rating_band(rating)
    reflection_style = get_reflection_style(rating)
    
    profile["reflection_style"] = reflection_style.value
    profile["rating_band"] = rating_band.value
    profile["rating"] = rating
    
    # Get rating-appropriate intent options
    intent_list = INTENT_BY_RATING.get(rating_band, INTENT_BY_RATING[get_rating_band(1200)])
    profile["intent_options"] = [
        {"value": i.value, "label": INTENT_LABELS.get(i, i.value)}
        for i in intent_list
    ]
    
    # Add plan-based questions for 1000+ players
    if rating >= 1000:
        profile["plan_questions"] = [
            "What was your plan in this position?",
            "What did you think your opponent would do?",
            "What candidate moves did you consider?",
        ]
        profile["show_plan_input"] = True
        profile["allow_board_moves"] = rating >= 1300
    else:
        profile["plan_questions"] = []
        profile["show_plan_input"] = False
        profile["allow_board_moves"] = False
    
    return profile


@router.post("/v1/quick-tags")
async def get_quick_tags_v1(data: ReflectEngineTagsRequest, user: User = Depends(get_current_user)):
    """
    Generate quick tags using the V1 deterministic engine.
    Tags are config-driven, predicate-backed, and rating-adaptive.
    """
    global db
    
    user_doc = await db.users.find_one({"user_id": user.user_id})
    rating = user_doc.get("assessed_rating", 1200) if user_doc else 1200
    
    result = generate_quick_tags(
        fen_before=data.fen,
        user_move=data.user_move,
        best_move=data.best_move,
        mistake_category=data.mistake_category,
        rating=rating,
        cp_loss=data.cp_loss,
        time_remaining_sec=data.time_remaining_sec,
        move_number=data.move_number,
    )
    
    profile = get_adaptive_profile_sync(rating)
    result["intent_options"] = profile["intent_options"]
    result["confidence_options"] = profile["confidence_options"]
    result["max_quick_tags"] = profile["max_quick_tags"]
    result["friction_budget_taps"] = profile["friction_budget_taps"]
    result["rule_version"] = REFLECT_RULES_VERSION
    
    return result


@router.post("/v1/submit")
async def submit_reflection_v1(data: ReflectSessionSubmitRequest, user: User = Depends(get_current_user)):
    """
    Submit a completed reflection session.
    Stores structured data, computes awareness gap, returns reward.
    """
    global db
    
    user_doc = await db.users.find_one({"user_id": user.user_id})
    rating = user_doc.get("assessed_rating", 1200) if user_doc else 1200
    
    # Compute awareness gap
    awareness_result = evaluate_awareness_gap(
        fen_before=data.fen,
        user_move=data.user_move,
        best_move=data.best_move,
        intent=data.intent,
        confidence=data.intent_confidence,
        selected_tags=data.selected_quick_tags,
        mistake_category=data.mistake_category,
        rating=rating,
        cp_loss=data.cp_loss,
        time_remaining_sec=data.time_remaining_sec,
        move_number=data.move_number,
    )
    
    # Build reflection session document
    reflection_id = f"r_{uuid.uuid4().hex[:12]}"
    now = datetime.now(timezone.utc)
    
    # Calculate freshness
    is_fresh = False
    hours_since_game = None
    if data.game_ended_at:
        try:
            game_time = datetime.fromisoformat(data.game_ended_at.replace("Z", "+00:00"))
            hours_since_game = (now - game_time).total_seconds() / 3600
            is_fresh = hours_since_game < 12
        except:
            pass
    
    reflection_doc = {
        "reflection_id": reflection_id,
        "user_id": user.user_id,
        "game_id": data.game_id,
        "move_index": data.move_index,
        "mistake_category": data.mistake_category,
        "mistake_category_version": "v1",
        "intent": data.intent,
        "intent_confidence": data.intent_confidence,
        "selected_quick_tags": data.selected_quick_tags,
        "auto_tag_candidates_shown": data.auto_tag_candidates_shown,
        "awareness_gap_type": awareness_result["gap_type"],
        "awareness_gap_reason_codes": awareness_result["reason_codes"],
        "awareness_gap_rule_id": awareness_result.get("rule_id"),
        "free_text": data.free_text or "",
        "completed_in_seconds": data.completed_in_seconds,
        "is_fresh": is_fresh,
        "hours_since_game": hours_since_game,
        "rule_version": REFLECT_RULES_VERSION,
        "created_at": now.isoformat(),
        "fen": data.fen,
        "user_move": data.user_move,
        "best_move": data.best_move,
        "cp_loss": data.cp_loss,
    }
    
    # Store reflection
    await db.reflection_sessions.insert_one(reflection_doc)
    
    # Also store in reflections collection for moment filtering
    await db.reflections.insert_one({
        "user_id": user.user_id,
        "game_id": data.game_id,
        "move_number": data.move_number,
        "moment_fen": data.fen,
        "reflection_id": reflection_id,
        "created_at": now.isoformat()
    })
    
    # Get reward message
    reward_event = RewardEventType.REFLECTION_COMPLETE
    if is_fresh and data.completed_in_seconds < 30:
        reward_event = RewardEventType.REFLECTION_CAPTURED_FAST
    elif data.intent_confidence == "guessing" and "not_sure" in data.selected_quick_tags:
        reward_event = RewardEventType.REFLECTION_HONEST_NOT_SURE
    elif awareness_result["gap_type"] == "confidence_gap":
        reward_event = RewardEventType.REFLECTION_CONFIDENCE_INSIGHT
    
    recent = await db.reward_events.find(
        {"user_id": user.user_id}
    ).sort("created_at", -1).limit(10).to_list(10)
    recent_ids = [r.get("message_id") for r in recent if r.get("message_id")]
    
    reward_message = get_reward_message(
        event_type=reward_event,
        rating=rating,
        context={"focus_label": awareness_result.get("focus_recommendation", "")},
        recent_message_ids=recent_ids,
    )
    
    # Store reward event
    if reward_message:
        await db.reward_events.insert_one({
            "event_id": f"e_{uuid.uuid4().hex[:12]}",
            "user_id": user.user_id,
            "event_type": reward_event.value,
            "source": "reflection",
            "payload": {"reflection_id": reflection_id, "gap_type": awareness_result["gap_type"]},
            "message_id": reward_message["message_id"],
            "created_at": now.isoformat(),
            "seen": False,
        })
    
    next_actions = [{"type": "next_moment", "label": "Next moment"}]
    if awareness_result.get("focus_recommendation"):
        next_actions.insert(0, {
            "type": "start_mission",
            "label": f"Train: {awareness_result['focus_recommendation']}",
            "focus": awareness_result["focus_recommendation"],
        })
    
    return {
        "reflection_status": "completed",
        "reflection_id": reflection_id,
        "awareness_result": {
            "type": awareness_result["gap_type"],
            "headline": awareness_result["headline"],
            "focus_recommendation": awareness_result.get("focus_recommendation"),
        },
        "coach_message": reward_message["text"] if reward_message else "Good. Reflection captured.",
        "next_actions": next_actions,
        "rule_version": REFLECT_RULES_VERSION,
        "completed_in_seconds": data.completed_in_seconds,
        "is_fresh": is_fresh,
        "freshness_badge": "Fresh Memory" if is_fresh else None,
    }


@router.post("/v2/game-review-event")
async def submit_game_review_event_reflection(
    data: GameReviewEventReflectionRequest,
    user: User = Depends(get_current_user),
):
    """Store one answer against the exact authorized prompt the user saw."""
    global db
    from services.game_review_contracts import (
        ReviewContractViolation,
        personalized_game_review_access,
    )
    from services.review_reflection_service import (
        build_document_from_stored_contracts,
        public_reflection_receipt,
        store_event_reflection,
    )

    review_user_doc = await db.users.find_one(
        {"user_id": user.user_id},
        {"_id": 0, "feature_flags.personalized_game_review_coach": 1},
    ) or {}
    if not personalized_game_review_access(review_user_doc).enabled:
        raise HTTPException(status_code=404, detail="Not found")

    owned_game = await db.games.find_one(
        {"game_id": data.game_id, **user_scope_filter(user)},
        {"_id": 0, "game_id": 1},
    )
    if not owned_game:
        raise HTTPException(status_code=404, detail="Game not found")

    analysis = await db.game_analyses.find_one(
        {"game_id": data.game_id},
        {"_id": 0, "decryption_v5_data": 1},
    )
    stored_event = None
    stored_prompt = None
    for move in (analysis or {}).get("decryption_v5_data") or []:
        candidate_event = move.get("teachable_event") or {}
        candidate_prompt = move.get("reflection_prompt") or {}
        if (
            candidate_event.get("event_id") == data.event_id
            and candidate_prompt.get("prompt_id") == data.prompt_id
        ):
            stored_event = candidate_event
            stored_prompt = candidate_prompt
            break
    if stored_event is None or stored_prompt is None:
        raise HTTPException(status_code=404, detail="Reflection prompt not found")

    try:
        document = build_document_from_stored_contracts(
            user_id=user.user_id,
            game_id=data.game_id,
            event_contract=stored_event,
            prompt_contract=stored_prompt,
            shown_option_ids=data.shown_option_ids,
            selected_option_id=data.selected_option_id,
            elapsed_ms=data.elapsed_ms,
            answered_before_reveal=data.answered_before_reveal,
        )
    except ReviewContractViolation as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    stored = await store_event_reflection(db.reflection_sessions, document)
    try:
        from services.review_learning_adapter import (
            build_shadow_learning_event,
            lesson_result_from_review_reflection,
            store_shadow_lesson_results,
        )
        _lesson_result = lesson_result_from_review_reflection(stored)
        _learning_event = build_shadow_learning_event(
            _lesson_result,
            origin="game_review_reflection",
        )
        await store_shadow_lesson_results(
            db.learning_sessions,
            user_id=user.user_id,
            events=(_learning_event,),
        )
    except Exception as _learning_exc:
        logger.warning(
            "[review-learning-shadow] reflection adaptation failed: %s",
            _learning_exc,
        )
    try:
        # The player just told us WHY. Turn that into durable,
        # provenance-carrying evidence instead of only counting the document.
        # Best-effort: a failure here must never cost the player their
        # answer, which is already stored above.
        from services.accepted_cause_service import record_accepted_cause

        await record_accepted_cause(db, stored, user_id=user.user_id)
    except Exception as _accepted_cause_exc:
        logger.warning(
            "[accepted-cause] recording failed: %s",
            _accepted_cause_exc,
        )
    return public_reflection_receipt(stored)


async def _review_tap_moment(user: User, game_id: str, event_id: str):
    """The stored event and its tap moment, rebuilt from the owned game's
    stored rows. docs/review_tap_reflection_scope.md."""
    from services.game_review_contracts import personalized_game_review_access
    from services.review_tap_reflection import find_stored_moment

    review_user_doc = await db.users.find_one(
        {"user_id": user.user_id},
        {"_id": 0, "feature_flags.personalized_game_review_coach": 1},
    ) or {}
    if not personalized_game_review_access(review_user_doc).enabled:
        raise HTTPException(status_code=404, detail="Not found")
    owned_game = await db.games.find_one(
        {"game_id": game_id, **user_scope_filter(user)},
        {"_id": 0, "game_id": 1},
    )
    if not owned_game:
        raise HTTPException(status_code=404, detail="Game not found")
    analysis = await db.game_analyses.find_one(
        {"game_id": game_id},
        {"_id": 0, "decryption_v5_data": 1},
    )
    event, moment = find_stored_moment(
        (analysis or {}).get("decryption_v5_data") or [], event_id
    )
    if event is None or moment is None:
        raise HTTPException(status_code=404, detail="Moment not found")
    return event, moment


@router.post("/v2/game-review-tap/try")
async def try_game_review_tap_move(
    data: GameReviewTapTryRequest,
    user: User = Depends(get_current_user),
):
    """Is a tapped move (not the stored best) also good? One short engine look."""
    import asyncio
    from services.review_tap_reflection import also_good_moves

    _, moment = await _review_tap_moment(user, data.game_id, data.event_id)
    if (moment.get("test") or {}).get("kind") != "find_move":
        raise HTTPException(status_code=422, detail="This moment has no move to find")
    if data.uci in (moment["test"].get("accept") or []):
        return {"ok": True}
    try:
        good = await asyncio.to_thread(also_good_moves, moment, [data.uci])
    except Exception as exc:
        logger.warning("[review-tap] engine check failed: %s", exc)
        good = []
    return {"ok": data.uci in good}


@router.post("/v2/game-review-tap/better")
async def better_game_review_tap_move(
    data: GameReviewTapBetterRequest,
    user: User = Depends(get_current_user),
):
    """"How else could you look after it?" One engine look at one position."""
    import asyncio
    from services.review_tap_reflection import better_way

    _, moment = await _review_tap_moment(user, data.game_id, data.event_id)
    if not moment.get("problem"):
        raise HTTPException(status_code=422, detail="This moment has no problem to solve")
    try:
        return await asyncio.to_thread(better_way, moment, data.uci)
    except Exception as exc:
        logger.warning("[review-tap] better-way check failed: %s", exc)
        raise HTTPException(status_code=503, detail="The check is busy. Try again.")


@router.post("/v2/game-review-tap")
async def submit_game_review_tap(
    data: GameReviewTapRequest,
    user: User = Depends(get_current_user),
):
    """Store the child's tap answers; reply with the cause and its line."""
    import asyncio
    from services import review_tap_reflection as rt
    from services.review_reflection_service import store_event_reflection

    event, moment = await _review_tap_moment(user, data.game_id, data.event_id)
    answers = rt.clean_answers(moment, data.dict())
    also_good: List[str] = []
    if (moment.get("test") or {}).get("kind") == "find_move":
        try:
            also_good = await asyncio.to_thread(
                rt.also_good_moves, moment, answers["tapped"]
            )
        except Exception as exc:
            logger.warning("[review-tap] engine check failed: %s", exc)
    answers["found_when_asked"] = rt.found_when_asked(
        moment, answers["tapped"], also_good
    )
    document = rt.build_document(
        user_id=user.user_id, game_id=data.game_id, event=event, m=moment,
        answers=answers,
    )
    stored = await store_event_reflection(db.reflection_sessions, document)
    return {"success": True, **rt.public_tap_history([stored])[0]}


@router.get("/v1/post-loss/{game_id}")
async def get_post_loss_recovery(game_id: str, user: User = Depends(get_current_user)):
    """
    Get post-loss recovery screen data.
    Shows after a loss to convert pain into training.
    """
    global db
    # Mohit 2026-07-22: this import was `from recurring_pattern_service
    # import ...` — that module doesn't exist anywhere in the codebase
    # (the function actually lives in helpers.analysis_helpers, per
    # routes/analysis.py's correct import). This endpoint raised
    # ModuleNotFoundError on every single call — confirmed live. Also below:
    # blunders/mistakes are top-level array fields that have never been
    # populated on any real document (same bug fixed elsewhere this
    # session), and the stockfish_eval fallback read field names
    # ("fen"/"san"/"eval_delta") that don't exist on real move_evaluations
    # (real names: fen_before/move/cp_loss) — so even reaching that branch
    # produced a mostly-None critical_moment.
    from helpers.analysis_helpers import compute_recurring_pattern_context
    from mission_generation_service import build_pattern_stats_from_analyses

    game = await db.games.find_one({"game_id": game_id, "user_id": user.user_id})
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")

    analysis = await db.game_analyses.find_one({"game_id": game_id})
    if not analysis:
        raise HTTPException(status_code=404, detail="Game not analyzed yet")

    user_doc = await db.users.find_one({"user_id": user.user_id})
    rating = user_doc.get("assessed_rating", 1200) if user_doc else 1200

    stockfish_eval = analysis.get("stockfish_analysis", {}).get("move_evaluations", [])
    user_mistakes = [
        m for m in stockfish_eval
        if not m.get("is_opponent_move") and (m.get("evaluation") or "").lower() in ("mistake", "blunder")
    ]

    main_issue = "Critical position focus"
    critical_moment = None
    main_category = None

    # Compute recurring pattern context (still passes blunders=[] — that
    # param only feeds the function's optional threat_blindness detector,
    # which degrades gracefully; its other 3 patterns use stockfish_eval).
    recurring_pattern = await compute_recurring_pattern_context(
        db, user.user_id, game_id, stockfish_eval, []
    )

    # Find main issue from real per-move cognitive_gap tags
    pattern_stats = build_pattern_stats_from_analyses([analysis])
    if pattern_stats:
        main_category = max(pattern_stats.items(), key=lambda kv: kv[1]["repeat_count_14d"])[0]
        main_issue = {
            "piece_safety": "Piece Safety",
            "missed_tactic": "Tactical Awareness",
            "tactical_oversight": "Follow-Through Calculation",
            "calculation_depth": "Calculation Depth",
            "king_safety": "King Safety",
            "pawn_structure": "Pawn Structure",
            "piece_activity": "Piece Activity",
            "opening_knowledge": "Opening Principles",
            "endgame_technique": "Endgame Technique",
            "time_pressure": "Time Management",
        }.get(main_category, main_category.replace("_", " ").title())

    if user_mistakes:
        worst = max(user_mistakes, key=lambda m: abs(m.get("cp_loss", 0)))
        critical_moment = {
            "fen": worst.get("fen_before"),
            "user_move": worst.get("move"),
            "best_move": worst.get("best_move"),
            "eval_change": worst.get("cp_loss"),
            "move_number": worst.get("move_number"),
        }

    profile = get_adaptive_profile_sync(rating)
    minutes = profile["mission_minutes_target"]
    message = get_post_loss_message(rating, main_issue, minutes)

    return {
        "game_id": game_id,
        "result": game.get("result", "loss"),
        "opponent_name": game.get("opponent_name", "Opponent"),
        "user_color": game.get("user_color", "white"),
        "main_issue": main_issue,
        "headline": message.get("headline", "Let's fix this moment."),
        "estimated_minutes": minutes,
        "critical_moment": critical_moment,
        "has_pending_reflection": len(user_mistakes) > 0,
        "blunder_count": sum(1 for m in user_mistakes if (m.get("evaluation") or "").lower() == "blunder"),
        "mistake_count": sum(1 for m in user_mistakes if (m.get("evaluation") or "").lower() == "mistake"),
        "recurring_pattern": recurring_pattern,
    }
