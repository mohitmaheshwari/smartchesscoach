"""
Training Routes
===============

Handles all training-related functionality including:
- Spaced repetition cards and sessions
- Puzzle training
- Weakness-based prescribed training
- Opening training
- Trick/trap training
- Progress tracking

This is a large module - ~60 endpoints covering all training features.
"""

from fastapi import APIRouter, HTTPException, Depends, Body
from pydantic import BaseModel
from datetime import datetime, timezone
from typing import Optional, List, Dict
import logging
import os
import uuid

logger = logging.getLogger(__name__)

# Create router for training endpoints
router = APIRouter(prefix="/training", tags=["Training"])

# Database reference - will be set by server.py
db = None

def set_db(database):
    """Set the database reference for training routes"""
    global db
    db = database


# Import User model and get_current_user from auth routes
from routes.auth import User, get_current_user


async def _require_pic_training_user(user: User):
    from services.focus_bridge import get_pic_focus_projection

    projection = await get_pic_focus_projection(db, user.user_id)
    if not projection or not projection.get("eligible"):
        raise HTTPException(
            status_code=409,
            detail="An eligible PIC piece-safety focus is required",
        )
    return projection


async def _require_personalized_teaching_user(user: User):
    """Allow the legacy role pilot or the baseline-gated Phase 8 cohort."""
    from services.personal_curriculum import (
        personal_curriculum_enabled,
        personalized_teaching_enabled,
        personalized_teaching_eligible,
    )
    from services.complete_coaching_access import get_complete_coaching_access

    role = getattr(user, "role", None)
    user_doc = await db.users.find_one(
        {"user_id": user.user_id},
        {"_id": 0, "role": 1, "feature_flags": 1},
    )
    if not role:
        role = (user_doc or {}).get("role")
    complete_access = await get_complete_coaching_access(
        db, user.user_id, user_doc=user_doc
    )
    phase8_eligible = bool(
        complete_access.enabled
        and personal_curriculum_enabled()
        and personalized_teaching_enabled()
    )
    if not (personalized_teaching_eligible(role) or phase8_eligible):
        raise HTTPException(status_code=404, detail="Lesson not found")
    return role


async def _require_home_diagnostic_user(user: User):
    """Require the default-off flag, exact focus, and explicit enrollment."""
    await _require_personalized_teaching_user(user)
    from services.destination_safety_detector import QUALITY_ID
    from services.detector_quality import QualitySurface, is_authorized
    from services.focus_bridge import get_active_focus_bundle
    from services.personal_curriculum import home_replay_diagnostic_enabled

    if not home_replay_diagnostic_enabled(os.environ):
        raise HTTPException(status_code=404, detail="Lesson not found")
    user_doc = await db.users.find_one(
        {"user_id": user.user_id},
        {"_id": 0, "feature_flags": 1},
    )
    enrollment = ((user_doc or {}).get("feature_flags") or {}).get(
        "home_replay_diagnostic"
    ) or {}
    if enrollment.get("enabled") is not True:
        raise HTTPException(status_code=404, detail="Lesson not found")
    focus = await get_active_focus_bundle(db, user.user_id)
    if (
        not focus
        or focus.get("detector_quality_id") != QUALITY_ID
        or not is_authorized(QUALITY_ID, QualitySurface.PLAN)
    ):
        raise HTTPException(status_code=409, detail="Verified focus is required")
    return focus


def _raise_pic_lesson_error(result: Dict):
    if result.get("error"):
        status = 404 if result["error"] == "Session not found" else 409
        raise HTTPException(status_code=status, detail=result["error"])
    return result

# Import training services (from mistake_card_service)
from mistake_card_service import (
    get_training_session,
    get_due_cards,
    get_card_by_id,
    record_card_attempt,
    generate_why_question,
    get_user_habit_progress,
    get_training_stats,
    set_active_habit,
    HABIT_DEFINITIONS
)


# ==================== MODELS ====================

class CardAttemptRequest(BaseModel):
    card_id: str
    played_uci: str
    submission_id: Optional[str] = None


class SetActiveHabitRequest(BaseModel):
    habit_key: str


class PuzzleAttemptRequest(BaseModel):
    puzzle_id: str
    played_uci: str
    time_taken_ms: Optional[int] = None
    moves_tried: Optional[List[str]] = []
    submission_id: Optional[str] = None


class PICLessonStartRequest(BaseModel):
    limit: int = 5


class PICLessonMoveRequest(BaseModel):
    session_id: str
    move: str
    interaction_id: Optional[str] = None


class PICLessonPauseRequest(BaseModel):
    session_id: str
    choice: str = "pause"


class PersonalizedLessonStartRequest(BaseModel):
    content_kind: str
    content_id: str
    skill_id: Optional[str] = None
    limit: int = 5
    player_color: Optional[str] = None
    variation: Optional[str] = None
    mode: Optional[str] = None
    review: bool = False


class PersonalizedLessonRespondRequest(BaseModel):
    session_id: str
    move: str
    interaction_id: Optional[str] = None
    reason_choice: Optional[str] = None
    reason_component_id: Optional[str] = None


class PersonalizedLessonHelpRequest(BaseModel):
    session_id: str
    action: str
    interaction_id: Optional[str] = None


class PersonalizedLessonPauseRequest(BaseModel):
    session_id: str
    choice: str = "pause"


class HomeDiagnosticStartRequest(BaseModel):
    limit: int = 20


class HomeDiagnosticContinueRequest(BaseModel):
    session_id: str
    interaction_id: Optional[str] = None


# ==================== PERSONAL IMPROVEMENT CYCLE ====================

@router.post("/pic/session/start")
async def start_pic_training_session(
    request: PICLessonStartRequest,
    user: User = Depends(get_current_user),
):
    """Start or resume the verified, own-game-first piece-safety lesson."""
    projection = await _require_pic_training_user(user)
    from services.teaching_engine import PIC_LESSON_TYPE, start_lesson

    proof_detector_id = (
        (projection.get("evidence") or {}).get("proof_detector_id")
    )

    result = await start_lesson(
        db,
        str(uuid.uuid4()),
        user.user_id,
        PIC_LESSON_TYPE,
        {
            "limit": request.limit,
            "proof_detector_id": proof_detector_id,
        },
    )
    return _raise_pic_lesson_error(result)


@router.get("/time-profile")
async def get_time_profile_endpoint(user: User = Depends(get_current_user)):
    """The player's own clock behaviour, for the time-management surface.

    A clock focus has no puzzle pool -- the training page used to render an
    empty board for it. This serves what is actually true instead: sums over
    the [%clk] stamps the player's own games already carry. `eligible` is False
    when there is too little clock data to say anything, and the page must stay
    silent in that case. See docs/time_management_practice_scope.md.
    """
    from services.time_management_service import get_time_profile

    return await get_time_profile(db, user.user_id)


@router.get("/pic/session")
async def get_pic_training_session(user: User = Depends(get_current_user)):
    """Return the user's current PIC lesson without exposing another user."""
    await _require_pic_training_user(user)
    from services.teaching_engine import get_pic_piece_safety_lesson

    result = await get_pic_piece_safety_lesson(db, user.user_id)
    return _raise_pic_lesson_error(result)


@router.post("/pic/session/move")
async def submit_pic_training_move(
    request: PICLessonMoveRequest,
    user: User = Depends(get_current_user),
):
    """Grade one move through the canonical teaching dispatcher."""
    await _require_pic_training_user(user)
    owned = await db.learning_sessions.find_one(
        {"session_id": request.session_id, "user_id": user.user_id},
        {"_id": 1},
    )
    if not owned:
        raise HTTPException(status_code=404, detail="Session not found")
    from services.teaching_engine import process_lesson_move

    result = await process_lesson_move(
        db,
        request.session_id,
        request.move,
        interaction_id=request.interaction_id,
    )
    return _raise_pic_lesson_error(result)


@router.post("/pic/session/pause")
async def pause_pic_training_session(
    request: PICLessonPauseRequest,
    user: User = Depends(get_current_user),
):
    """Pause or exit a PIC lesson while preserving its frozen items."""
    await _require_pic_training_user(user)
    owned = await db.learning_sessions.find_one(
        {"session_id": request.session_id, "user_id": user.user_id},
        {"_id": 1},
    )
    if not owned:
        raise HTTPException(status_code=404, detail="Session not found")
    from services.teaching_engine import exit_lesson

    result = await exit_lesson(db, request.session_id, request.choice)
    return _raise_pic_lesson_error(result)


# ==================== PERSONALIZED CURRICULUM TEACHING ====================

@router.post("/personalized/session/start")
async def start_personalized_training_session(
    request: PersonalizedLessonStartRequest,
    user: User = Depends(get_current_user),
):
    # Timing per step; the lesson engine logs its own inner steps. Added
    # 2026-11-11 after the deploy gate's lesson start timed out at 15 s.
    import time
    t0 = time.perf_counter()
    await _require_personalized_teaching_user(user)
    t_access = time.perf_counter()
    from services.teaching_engine import PERSONALIZED_LESSON_TYPE, start_lesson

    result = await start_lesson(
        db,
        str(uuid.uuid4()),
        user.user_id,
        PERSONALIZED_LESSON_TYPE,
        request.model_dump(exclude_none=True),
    )
    t_start = time.perf_counter()
    result = _raise_pic_lesson_error(result)
    from services.phase8_release_evidence import record_phase8_reach_event
    await record_phase8_reach_event(
        db,
        user.user_id,
        step="lesson_opened",
        source_id=str(result.get("session_id") or "unknown"),
    )
    t_end = time.perf_counter()
    logger.info(
        "personalized session/start route timing: access=%.2fs start_lesson=%.2fs "
        "reach_event=%.2fs total=%.2fs",
        t_access - t0, t_start - t_access, t_end - t_start, t_end - t0,
    )
    return result


@router.get("/personalized/session")
async def get_personalized_training_session(
    session_id: Optional[str] = None,
    user: User = Depends(get_current_user),
):
    await _require_personalized_teaching_user(user)
    from services.teaching_engine import get_personalized_lesson

    result = await get_personalized_lesson(db, user.user_id, session_id)
    return _raise_pic_lesson_error(result)


@router.post("/personalized/session/respond")
async def respond_to_personalized_training(
    request: PersonalizedLessonRespondRequest,
    user: User = Depends(get_current_user),
):
    await _require_personalized_teaching_user(user)
    owned = await db.learning_sessions.find_one(
        {"session_id": request.session_id, "user_id": user.user_id},
        {"_id": 1},
    )
    if not owned:
        raise HTTPException(status_code=404, detail="Session not found")
    from services.teaching_engine import process_personalized_move

    result = await process_personalized_move(
        db,
        request.session_id,
        request.move,
        interaction_id=request.interaction_id,
        reason_choice=request.reason_choice,
        reason_component_id=request.reason_component_id,
    )
    result = _raise_pic_lesson_error(result)
    if result.get("complete") is True:
        from services.phase8_release_evidence import record_phase8_reach_event
        await record_phase8_reach_event(
            db,
            user.user_id,
            step="lesson_completed",
            source_id=request.session_id,
        )
    return result


@router.post("/personalized/session/help")
async def help_with_personalized_training(
    request: PersonalizedLessonHelpRequest,
    user: User = Depends(get_current_user),
):
    await _require_personalized_teaching_user(user)
    from services.teaching_engine import request_personalized_help

    result = await request_personalized_help(
        db,
        user.user_id,
        request.session_id,
        request.action,
        interaction_id=request.interaction_id,
    )
    return _raise_pic_lesson_error(result)


@router.post("/personalized/session/pause")
async def pause_personalized_training(
    request: PersonalizedLessonPauseRequest,
    user: User = Depends(get_current_user),
):
    await _require_personalized_teaching_user(user)
    owned = await db.learning_sessions.find_one(
        {"session_id": request.session_id, "user_id": user.user_id},
        {"_id": 1},
    )
    if not owned:
        raise HTTPException(status_code=404, detail="Session not found")
    from services.teaching_engine import exit_lesson

    result = await exit_lesson(db, request.session_id, request.choice)
    return _raise_pic_lesson_error(result)


@router.get("/personalized/session/{session_id}/evidence")
async def get_personalized_training_evidence(
    session_id: str,
    user: User = Depends(get_current_user),
):
    await _require_personalized_teaching_user(user)
    session = await db.learning_sessions.find_one(
        {
            "session_id": session_id,
            "user_id": user.user_id,
            "lesson_type": "personalized_curriculum",
        },
        {
            "_id": 0,
            "session_id": 1,
            "skill_id": 1,
            "highest_earned_state": 1,
            "events": 1,
        },
    )
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    evidence = []
    for event in session.get("events") or []:
        if event.get("event_type") != "answer_submitted":
            continue
        evidence.append({
            "event_id": event.get("event_id"),
            "occurred_at": event.get("occurred_at"),
            "lesson": event.get("lesson"),
            "attempt": event.get("attempt"),
            "application": event.get("application"),
            "provenance": event.get("provenance"),
            "earned_state": event.get("earned_state"),
        })
    return {
        "session_id": session_id,
        "skill_id": session.get("skill_id"),
        "highest_earned_state": (
            session.get("highest_earned_state") or "learning"
        ),
        "real_game_evidence": "not_measured",
        "retention_evidence": "not_measured",
        "evidence": evidence,
    }


# ==================== HOME REPLAY DIAGNOSTIC ====================

@router.post("/personalized/diagnostic/start")
async def start_home_replay_diagnostic(
    request: HomeDiagnosticStartRequest,
    user: User = Depends(get_current_user),
):
    await _require_home_diagnostic_user(user)
    from services.teaching_engine import PERSONALIZED_LESSON_TYPE, start_lesson

    result = await start_lesson(
        db,
        str(uuid.uuid4()),
        user.user_id,
        PERSONALIZED_LESSON_TYPE,
        {
            "content_kind": "concept",
            "content_id": "piece_safety",
            "mode": "blind_diagnostic",
            "limit": max(2, min(request.limit, 20)),
        },
    )
    return _raise_pic_lesson_error(result)


@router.get("/personalized/diagnostic")
async def get_home_replay_diagnostic(user: User = Depends(get_current_user)):
    await _require_home_diagnostic_user(user)
    session = await db.learning_sessions.find_one(
        {
            "user_id": user.user_id,
            "lesson_type": "personalized_curriculum",
            "delivery_mode": "blind_diagnostic",
        },
        sort=[("updated_at", -1)],
    )
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    from services.teaching_engine import _public_personalized_session

    return _public_personalized_session(session)


async def _owned_home_diagnostic(user: User, session_id: str):
    session = await db.learning_sessions.find_one(
        {
            "session_id": session_id,
            "user_id": user.user_id,
            "delivery_mode": "blind_diagnostic",
        },
        {"_id": 1},
    )
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")


@router.post("/personalized/diagnostic/respond")
async def respond_to_home_replay_diagnostic(
    request: PersonalizedLessonRespondRequest,
    user: User = Depends(get_current_user),
):
    await _require_home_diagnostic_user(user)
    await _owned_home_diagnostic(user, request.session_id)
    from services.teaching_engine import process_personalized_move

    result = await process_personalized_move(
        db,
        request.session_id,
        request.move,
        interaction_id=request.interaction_id,
        reason_choice=request.reason_choice,
        reason_component_id=request.reason_component_id,
    )
    return _raise_pic_lesson_error(result)


@router.post("/personalized/diagnostic/continue")
async def continue_home_replay_diagnostic(
    request: HomeDiagnosticContinueRequest,
    user: User = Depends(get_current_user),
):
    await _require_home_diagnostic_user(user)
    await _owned_home_diagnostic(user, request.session_id)
    from services.teaching_engine import continue_home_diagnostic

    result = await continue_home_diagnostic(
        db,
        user.user_id,
        request.session_id,
        interaction_id=request.interaction_id,
    )
    return _raise_pic_lesson_error(result)


@router.post("/personalized/diagnostic/help")
async def help_with_home_replay_diagnostic(
    request: PersonalizedLessonHelpRequest,
    user: User = Depends(get_current_user),
):
    await _require_home_diagnostic_user(user)
    await _owned_home_diagnostic(user, request.session_id)
    from services.teaching_engine import request_personalized_help

    result = await request_personalized_help(
        db,
        user.user_id,
        request.session_id,
        request.action,
        interaction_id=request.interaction_id,
    )
    return _raise_pic_lesson_error(result)


@router.post("/personalized/diagnostic/pause")
async def pause_home_replay_diagnostic(
    request: PersonalizedLessonPauseRequest,
    user: User = Depends(get_current_user),
):
    await _require_home_diagnostic_user(user)
    await _owned_home_diagnostic(user, request.session_id)
    from services.teaching_engine import exit_lesson

    result = await exit_lesson(db, request.session_id, request.choice)
    return _raise_pic_lesson_error(result)


# ==================== CORE SESSION ENDPOINTS ====================

@router.get("/session")
async def get_training_session_endpoint(user: User = Depends(get_current_user)):
    """
    Get the current training session.
    Returns either:
    - Post-Game Debrief (if user just played a game)
    - Daily Training (cards due for review)
    - All Caught Up (no cards due)
    """
    global db
    session = await get_training_session(db, user.user_id)
    from services.verified_puzzle_runtime import public_puzzle_payload
    return public_puzzle_payload(session or {})


@router.get("/due-cards")
async def get_due_cards_endpoint(user: User = Depends(get_current_user), limit: int = 5):
    """Get cards due for review today."""
    global db
    cards = await get_due_cards(db, user.user_id, limit=limit)
    from services.verified_puzzle_runtime import public_puzzle_payload
    return {
        "cards": [public_puzzle_payload(card) for card in cards],
        "count": len(cards),
    }


@router.get("/card/{card_id}")
async def get_training_card(card_id: str, user: User = Depends(get_current_user)):
    """Get a specific training card."""
    global db
    card = await get_card_by_id(db, card_id, user.user_id)
    if not card:
        raise HTTPException(status_code=404, detail="Card not found")
    from services.verified_puzzle_runtime import public_puzzle_payload
    return public_puzzle_payload(card)


@router.post("/attempt")
async def record_training_attempt(req: CardAttemptRequest, user: User = Depends(get_current_user)):
    """
    Record an attempt on a training card.
    Updates spaced repetition schedule based on correctness.
    """
    global db
    card = await get_card_by_id(db, req.card_id, user.user_id)
    if not card:
        raise HTTPException(status_code=404, detail="Card not found")
    next_review = str(card.get("next_review") or "")
    if card.get("last_reviewed") and next_review:
        try:
            due_at = datetime.fromisoformat(next_review.replace("Z", "+00:00"))
            if due_at > datetime.now(timezone.utc):
                raise HTTPException(status_code=409, detail="This card is not due yet")
        except ValueError:
            raise HTTPException(status_code=409, detail="This card needs evidence repair")
    puzzle_id = f"{card.get('game_id')}_m{card.get('move_number')}"
    from services.verified_puzzle_attempt_service import record_verified_puzzle_attempt
    from services.verified_puzzle_runtime import resolve_verified_puzzle
    puzzle = await resolve_verified_puzzle(db, puzzle_id, user_id=user.user_id)
    if not puzzle:
        raise HTTPException(status_code=409, detail="This card needs verified evidence")
    grade = await record_verified_puzzle_attempt(
        db,
        user_id=user.user_id,
        puzzle_id=puzzle_id,
        puzzle=puzzle,
        played_uci=req.played_uci,
        attempt_context="mistake_card",
        submission_id=req.submission_id,
    )
    if grade.get("quality") == "invalid":
        raise HTTPException(status_code=400, detail=grade.get("feedback"))
    result = await record_card_attempt(
        db,
        req.card_id,
        user.user_id,
        bool(grade.get("correct")),
    )
    if result.get("error"):
        raise HTTPException(status_code=404, detail=result["error"])
    return {
        **result,
        "correct": bool(grade.get("correct")),
        "feedback": grade.get("feedback"),
        "best_move_san": grade.get("best_move_san"),
        "best_move_uci": grade.get("best_move_uci"),
        "recovery_credit_awarded": grade.get("recovery_credit_awarded", False),
    }


@router.get("/card/{card_id}/why")
async def get_why_question_for_card(card_id: str, user: User = Depends(get_current_user)):
    """
    Get a Socratic "Why is this move better?" question for a card.
    Used after the user answers correctly to deepen understanding.
    """
    global db
    card = await get_card_by_id(db, card_id, user.user_id)
    if not card:
        raise HTTPException(status_code=404, detail="Card not found")
    
    why_data = await generate_why_question(db, card)
    return why_data


@router.get("/progress")
async def get_training_progress(user: User = Depends(get_current_user)):
    """Get user's habit mastery progress."""
    global db
    progress = await get_user_habit_progress(db, user.user_id)
    stats = await get_training_stats(db, user.user_id)
    return {
        "habits": progress,
        "stats": stats
    }


@router.post("/set-habit")
async def set_training_habit(req: SetActiveHabitRequest, user: User = Depends(get_current_user)):
    """Manually set the active habit to focus on."""
    global db
    result = await set_active_habit(db, user.user_id, req.habit_key)
    if result.get("error"):
        raise HTTPException(status_code=400, detail=result["error"])
    return result


@router.get("/habits")
async def get_available_habits(user: User = Depends(get_current_user)):
    """Get all available habit definitions."""
    return {"habits": HABIT_DEFINITIONS}


# ==================== PRESCRIBED TRAINING ====================

@router.get("/prescribed/{weakness}")
async def get_prescribed_training_endpoint(
    weakness: str,
    num_puzzles: int = 10,
    user: User = Depends(get_current_user)
):
    """
    Get puzzles prescribed for a specific weakness.

    Pass `current` to use whatever the curriculum brain has set as
    coach_memory.learning.current_focus (keeps every screen aligned).

    This is the IMPROVEMENT engine:
    - Takes diagnosed weakness (e.g., "missed_threat")
    - Returns puzzles with COACHING context
    - Includes puzzles from user's own games!
    """
    global db
    from services.coaching_puzzle_service import CoachingPuzzleService
    from services.focus_bridge import get_active_focus_bundle

    # Read the canonical focus even when the URL contains its explicit topic;
    # Home/Training links use `/piece_safety`, while older callers use
    # `/current`. Both must carry the same exact detector identity.
    active_focus = await get_active_focus_bundle(db, user.user_id)
    resolved_focus = None
    if weakness in ("current", "auto", "focus"):
        resolved_focus = active_focus
        if resolved_focus and resolved_focus.get("topic_key"):
            weakness = resolved_focus["topic_key"]
        else:
            # No focus known yet — safe default for beginners
            weakness = "piece_safety"
    elif active_focus and active_focus.get("topic_key") == weakness:
        resolved_focus = active_focus

    puzzle_service = CoachingPuzzleService(db)

    # Auto-backfill community_puzzles from user's own games if they have none
    # yet. This used to only fire on /pattern-puzzles but since the training
    # surface consolidated, it needs to be here too. Safe to run on every
    # call — cheap no-op when puzzles already exist.
    try:
        from services.puzzle_extraction_service import backfill_puzzles_for_user
        own_count = await db.community_puzzles.count_documents(
            {"shared_by": user.user_id}
        )
        if own_count == 0:
            await backfill_puzzles_for_user(db, user.user_id)
    except Exception as _backfill_err:
        # Non-fatal: if backfill fails, still serve whatever puzzles we can.
        logger.debug(f"Auto-backfill skipped for {user.user_id}: {_backfill_err}")

    # Get user's rating for difficulty calibration
    from services.rating_resolver import get_coaching_rating
    user_rating = await get_coaching_rating(db, user.user_id)

    # Set rating range for puzzles (user rating +/- 200)
    rating_range = (max(600, user_rating - 200), user_rating + 200)

    # Personalization signals — fed into puzzle framing (not filtering).
    # Same signals the live coach uses; reused here so framing is consistent.
    _strong = set()
    _style = {}
    try:
        from services.player_performance import get_strong_openings, get_player_style
        _strong = await get_strong_openings(db, user.user_id)
        _style = await get_player_style(db, user.user_id)
    except Exception:
        pass

    _required_quality_id = (
        resolved_focus.get("detector_quality_id") if resolved_focus else None
    )
    # One idea, picked once: the focus's teaching. The lesson taught it, so
    # these puzzles practise it. 2026-12-10: the lesson taught forks while
    # this picked its own puzzles, and the first one was a checkmate.
    from services.principle_library import puzzles_for
    result = None
    _idea = puzzles_for(
        ((resolved_focus or {}).get("teaching") or {}).get("principle_id"))
    if _idea:
        result = await puzzle_service.get_idea_training(
            user.user_id, weakness, _idea, num_puzzles, rating_range)
        _required_quality_id = None
        if not result["puzzles"]:
            # The page says so and offers a game. Puzzles about something
            # else are never served under this idea's name.
            logger.warning("prescribed: no puzzles for the idea %s (%s)",
                           _idea["principle_id"], user.user_id)
    if result is None:
        result = await puzzle_service.get_prescribed_training(
            user_id=user.user_id,
            weakness_pattern=weakness,
            num_puzzles=num_puzzles,
            rating_range=rating_range,
            strong_openings=_strong,
            player_style=_style,
            required_quality_id=_required_quality_id,
        )

    # A focus can be AUTHORIZED to coach while NOTHING in the pool can satisfy
    # its evidence requirement -- and then this page renders empty.
    #
    # Measured 2026-11-12 against production data for the account whose active
    # focus is king_safety, stamped `gap:king_safety:ignored_king_attack`. That
    # quality id matches 0 of 81,594 community_puzzles and 0 community training
    # positions -- no `gap:king_safety:*` id exists anywhere -- because
    # verified_puzzle_builder._proof_fields has provers for ten concepts and
    # none of them can certify "the king was left exposed". The strict pass
    # therefore returned zero and /training/pattern/king_safety showed nothing,
    # while the detector behind that very focus had fired 196 times across the
    # player's own 904 games. Supply at source was never the problem.
    #
    # Serving practice that already carries proof is the answer
    # services/topic_practice_themes.py reasoned out on 2026-10-06. It was
    # wired to the motif-drill route then (37b8e235) and never to this one.
    #
    # The evidence guarantee is untouched: get_prescribed_training still
    # refuses Lichess whenever required_quality_id is set, so this is an
    # explicit, labelled SECOND request rather than a widening of what counts
    # as proof. `practice_tier` says so in the payload, and a solve here still
    # carries no quality_id, so it cannot close the focus as verified mastery.
    if _required_quality_id and not (result.get("puzzles") or []):
        result = await puzzle_service.get_prescribed_training(
            user_id=user.user_id,
            weakness_pattern=weakness,
            num_puzzles=num_puzzles,
            rating_range=rating_range,
            strong_openings=_strong,
            player_style=_style,
            required_quality_id=None,
        )
        result["practice_tier"] = True
        result["practice_reason"] = (
            "These are practice positions for this topic, not positions from "
            "your own games."
        )
        logger.info(
            "prescribed: practice tier for %s/%s -- no puzzle carries %s",
            user.user_id,
            weakness,
            _required_quality_id,
        )

    if resolved_focus:
        result["active_focus"] = resolved_focus

    from services.verified_puzzle_runtime import public_puzzle_payload
    result["puzzles"] = [
        public_puzzle_payload(puzzle) for puzzle in result.get("puzzles") or []
    ]

    # The question the card prints has to describe what this endpoint will
    # actually accept, and this one accepts the one stored best move. The page
    # used to ask a diagnostic question instead ("Which of your pieces has no
    # defender?") on top of best-move grading, so a truthful answer could
    # still be marked wrong. See docs/lesson_question_spec_scope.md.
    try:
        from services.lesson_question_spec import SINGLE_BEST, spec_or_fallback

        spec = spec_or_fallback(weakness)
        for puzzle in result["puzzles"]:
            puzzle.setdefault("question", spec.question_for(SINGLE_BEST))
            puzzle.setdefault("task_line", spec.task_line_for(SINGLE_BEST))
    except Exception as _spec_err:
        # Framing is never worth failing a puzzle fetch over.
        logger.debug(f"question spec skipped for {weakness}: {_spec_err}")

    # The week strip: when this drill trains the player's plan step for the
    # week, say so in the plan's own words. Read from the cached player file
    # only (never rebuilt on this request). docs/training_coach_presence_scope.md.
    try:
        from services.player_coach_file import COLLECTION as _PCF
        doc = await db[_PCF].find_one({"user_id": user.user_id}, {"_id": 0, "plan": 1})
        week = week_step_for(weakness, (doc or {}).get("plan"))
        if week:
            result["week_step"] = week
    except Exception as _week_err:
        logger.debug(f"week step skipped for {user.user_id}: {_week_err}")

    return result


def week_step_for(weakness: str, plan: Optional[Dict]) -> Optional[Dict]:
    """This week's plan step, when its habit belongs to the drilled family."""
    plan = plan or {}
    step = next((s for s in plan.get("steps") or [] if s.get("this_week")), None)
    family = str((step or {}).get("quality_id") or "").split(":")
    if not step or len(family) < 2 or family[1] != weakness or not step.get("do"):
        return None
    return {
        "key": step.get("key"),
        "do": step["do"],
        "last_week": (plan.get("last_week") or {}).get("words"),
    }


@router.post("/puzzle-attempt")
async def record_puzzle_attempt_endpoint(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """Record an attempt on a training puzzle."""
    global db
    from datetime import datetime, timezone

    puzzle_id = request.get("puzzle_id")
    played_uci = (request.get("played_uci") or "").strip()
    time_taken_ms = request.get("time_taken_ms")
    moves_tried = request.get("moves_tried", [])
    if not puzzle_id or not played_uci:
        raise HTTPException(status_code=400, detail="puzzle_id and played_uci are required")
    from services.verified_puzzle_attempt_service import record_verified_puzzle_attempt
    from services.verified_puzzle_runtime import resolve_verified_puzzle
    resolved = await resolve_verified_puzzle(db, puzzle_id, user_id=user.user_id)
    if not resolved:
        raise HTTPException(status_code=404, detail="puzzle is not ready for training")
    server_grade = await record_verified_puzzle_attempt(
        db,
        user_id=user.user_id,
        puzzle_id=puzzle_id,
        puzzle=resolved,
        played_uci=played_uci,
        time_taken_ms=time_taken_ms,
        moves_tried=moves_tried,
        # Context is server-owned provenance, not a client-selected identity
        # namespace that could be varied to bypass retry deduplication.
        attempt_context="training",
        submission_id=request.get("submission_id"),
    )
    if server_grade.get("quality") == "invalid":
        raise HTTPException(status_code=400, detail=server_grade.get("feedback"))
    correct = bool(server_grade.get("correct"))
    quality = server_grade.get("quality")

    # A correct solve is recovery credit — refresh the persisted decay state
    # immediately so training visibly moves prioritization (Lab pick, and any
    # consumer of db.user_pattern_decay) without waiting for the next game
    # analysis. Fail-open: recording the attempt never depends on this.
    if server_grade.get("recovery_credit_claimed_now"):
        try:
            from services.pattern_decay_service import refresh_user_pattern_decay
            await refresh_user_pattern_decay(db, user.user_id)
        except Exception as decay_err:
            import logging
            logging.getLogger(__name__).warning(
                f"decay refresh after puzzle solve failed (non-fatal): {decay_err}")

    from services.verified_puzzle_runtime import public_grade_payload
    public_grade = public_grade_payload(
        server_grade,
        reveal_answer=correct,
    )
    return {
        "success": True,
        "correct": correct,
        "quality": quality,
        "recovery_credit_awarded": server_grade.get("recovery_credit_awarded", False),
        "message": "Attempt recorded",
        # A miss receives a clue, not the answer. The full explanation is
        # released only by /reveal-puzzle or after a correct answer.
        "best_move_san": public_grade.get("best_move_san"),
        "best_move_uci": public_grade.get("best_move_uci"),
        "feedback": public_grade.get("feedback"),
        "coaching_feedback": public_grade.get("coaching_feedback"),
        "concept_result": public_grade.get("concept_result"),
        "pattern_type": server_grade.get("pattern_type"),
    }


@router.post("/evaluate-puzzle-move")
async def evaluate_puzzle_move_endpoint(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """Grade a move from the puzzle's frozen verified answer set.

    The client supplies only puzzle_id + played_uci. FEN, label, answer and
    correctness are resolved server-side; no Stockfish or LLM runs here.
    """
    puzzle_id = (request.get("puzzle_id") or "").strip()
    played_uci = (request.get("played_uci") or "").strip()
    if not puzzle_id or not played_uci:
        raise HTTPException(status_code=400, detail="puzzle_id and played_uci are required")

    from services.verified_puzzle_runtime import (
        grade_resolved_puzzle,
        public_grade_payload,
        resolve_verified_puzzle,
    )
    puzzle = await resolve_verified_puzzle(db, puzzle_id, user_id=user.user_id)
    if not puzzle:
        raise HTTPException(status_code=404, detail="puzzle is not ready for training")
    grade = grade_resolved_puzzle(puzzle, played_uci)
    return public_grade_payload(grade, reveal_answer=False)


@router.post("/landing-check")
async def landing_check_endpoint(
    request: Dict = Body(...),
    user: User = Depends(get_current_user),
):
    """The coach's check after a drop, before the move is judged.

    Body: puzzle_id, played_uci, and either answer (a square, or "safe") or
    hint=true for the three looks. The position comes from the stored puzzle,
    never from the client. docs/training_coach_presence_scope.md.
    """
    from datetime import datetime, timezone
    from services.landing_check import check_landing
    from services.verified_puzzle_runtime import resolve_verified_puzzle

    puzzle_id = (request.get("puzzle_id") or "").strip()
    played_uci = (request.get("played_uci") or "").strip()
    if not puzzle_id or not played_uci:
        raise HTTPException(status_code=400, detail="puzzle_id and played_uci are required")
    puzzle = await resolve_verified_puzzle(db, puzzle_id, user_id=user.user_id)
    if not puzzle:
        raise HTTPException(status_code=404, detail="puzzle is not ready for training")
    hint = bool(request.get("hint"))
    answer = request.get("answer")
    result = check_landing(puzzle.get("fen"), played_uci, answer=answer, hint=hint)
    if hint:
        # The server handed over a hint, so it is the server that knows this
        # answer was not unaided. Progress cannot tell "with help" from "on
        # your own" unless the help is written down where it is given
        # (services/practice_assistance.py reads this back).
        try:
            await db.landing_checks.insert_one({
                "user_id": user.user_id, "puzzle_id": puzzle_id, "played_uci": played_uci,
                "hint_shown": True, "eligible": bool(result.get("eligible")),
                "created_at": datetime.now(timezone.utc),
            })
        except Exception as log_err:
            logger.warning(f"hint not logged (non-fatal): {log_err}")
    if result.get("eligible") and not hint:
        try:
            await db.landing_checks.insert_one({
                "user_id": user.user_id, "puzzle_id": puzzle_id, "played_uci": played_uci,
                "answer": answer, "correct": result["correct"], "safe": result["safe"],
                "used_hint": bool(request.get("used_hint")),
                "created_at": datetime.now(timezone.utc),
            })
        except Exception as log_err:
            logger.warning(f"landing check not logged (non-fatal): {log_err}")
    return result


@router.post("/similar-moment")
async def similar_moment_endpoint(
    request: Dict = Body(...),
    user: User = Depends(get_current_user),
):
    """How a stronger player handled the same kind of moment, how the coach
    wants you to think there, and the same mistake from the other side.

    Body: puzzle_id. Position and game move come from the stored puzzle.
    Reads the index only; Maia never runs here. docs/similar_moments_scope.md.
    """
    from services.move_observation_deriver import _classify_phase
    from services.rating_resolver import get_coaching_rating
    from services.similar_moments import find_similar, landing_signature, other_side_puzzle, thinking_words
    from services.verified_puzzle_runtime import resolve_verified_puzzle

    puzzle_id = (request.get("puzzle_id") or "").strip()
    if not puzzle_id:
        raise HTTPException(status_code=400, detail="puzzle_id is required")
    puzzle = await resolve_verified_puzzle(db, puzzle_id, user_id=user.user_id)
    if not puzzle:
        raise HTTPException(status_code=404, detail="puzzle is not ready for training")
    fen = puzzle.get("fen")
    played = (puzzle.get("verified_admission") or {}).get("played_move_uci") or puzzle.get("your_move_uci")
    sig = landing_signature(fen, played) if fen and played else None
    if not sig:
        return {"available": False}
    rating = await get_coaching_rating(db, user.user_id)
    move_number = puzzle.get("move_number")
    phase = _classify_phase(int(move_number)) if move_number else None
    stronger = await find_similar(db, user_id=user.user_id, fen=fen, played_uci=played, rating=rating, phase=phase)
    other = None
    try:
        other = await other_side_puzzle(db, piece=sig["piece"], kind=sig["kind"], rating=rating)
    except Exception as err:
        logger.debug(f"other-side puzzle skipped: {err}")
    return {
        "available": bool(stronger or other),
        "yours": {"san": sig["san"], "piece": sig["piece"], "square": sig["square"], "taker": sig["taker"]},
        "stronger": stronger,
        "thinking": thinking_words(fen, played),
        "other_side": other,
    }


@router.post("/reveal-puzzle")
async def reveal_puzzle_endpoint(
    request: Dict = Body(...),
    user: User = Depends(get_current_user),
):
    """Reveal only after an explicit user action; a reveal earns no credit."""
    puzzle_id = (request.get("puzzle_id") or "").strip()
    if not puzzle_id:
        raise HTTPException(status_code=400, detail="puzzle_id is required")
    from datetime import datetime, timezone
    import chess
    from services.verified_puzzle_runtime import resolve_verified_puzzle

    puzzle = await resolve_verified_puzzle(db, puzzle_id, user_id=user.user_id)
    if not puzzle:
        raise HTTPException(status_code=404, detail="puzzle is not ready for training")
    verdict = puzzle.get("verified_admission") or {}
    accepted = tuple(verdict.get("acceptable_moves_uci") or ())
    primary = puzzle.get("best_move_uci") or (accepted[0] if accepted else "")
    try:
        board = chess.Board(puzzle.get("fen"))
        move = chess.Move.from_uci(primary)
        if move not in board.legal_moves:
            raise ValueError("illegal answer")
        san = board.san(move)
    except (TypeError, ValueError):
        raise HTTPException(status_code=409, detail="This puzzle needs evidence repair")
    source_move_uci = None
    reply_move_uci = None
    try:
        source_move = chess.Move.from_uci(
            str(verdict.get("played_move_uci") or "")
        )
        if source_move in board.legal_moves:
            source_move_uci = source_move.uci()
            after_source = board.copy(stack=False)
            after_source.push(source_move)
    except (TypeError, ValueError):
        source_move_uci = None
    if source_move_uci:
        try:
            detector_facts = verdict.get("detector_facts") or ()
            first_fact = (
                detector_facts[0]
                if detector_facts and isinstance(detector_facts[0], dict)
                else {}
            )
            reply_raw = first_fact.get("winning_reply_uci")
            reply_move = chess.Move.from_uci(str(reply_raw or ""))
            if reply_move in after_source.legal_moves:
                reply_move_uci = reply_move.uci()
        except (TypeError, ValueError):
            reply_move_uci = None
    await db.puzzle_reveals.insert_one({
        "user_id": user.user_id,
        "puzzle_id": puzzle_id,
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    from services.verified_puzzle_feedback import build_verified_puzzle_feedback
    coaching = build_verified_puzzle_feedback(
        puzzle,
        primary,
        correct=False,
        primary_uci=primary,
        revealed=True,
    )
    return {
        "best_move_uci": primary,
        "best_move_san": san,
        "source_move_uci": source_move_uci,
        "reply_move_uci": reply_move_uci,
        "coaching_feedback": coaching,
    }


# ==================== ONE-MOVE BLUNDERS ====================

@router.get("/one-move-blunders")
async def get_one_move_blunders(user: User = Depends(get_current_user)):
    """
    Get one-move blunders as training puzzles.
    These are positions where you made a move that allowed immediate tactics.
    """
    global db
    
    # Get all analyzed games with stockfish data
    analyses = await db.game_analyses.find(
        {"user_id": user.user_id},
        {"_id": 0, "game_id": 1, "stockfish_analysis": 1}
    ).to_list(100)
    
    # Get solved puzzle IDs
    solved = await db.puzzle_attempts.find(
        {"user_id": user.user_id, "correct": True},
        {"puzzle_id": 1}
    ).to_list(500)
    solved_puzzle_ids = {s["puzzle_id"] for s in solved}
    
    one_move_blunders = []
    for analysis in analyses:
        source_game = await db.games.find_one(
            {"game_id": analysis.get("game_id"), "user_id": user.user_id},
            {"_id": 0},
        )
        if not source_game:
            continue
        sf = analysis.get("stockfish_analysis", {})
        evals = sf.get("move_evaluations", [])
        
        for m in evals:
            # Looking for moves where opponent has immediate tactic after
            cp_loss = abs(m.get("cp_loss", 0))
            pv = m.get("pv_after_best", [])
            
            # One-move blunder = big loss where opponent's reply is decisive
            if cp_loss >= 200 and len(pv) >= 1:
                from services.verified_puzzle_admission import AdmissionStatus
                from services.verified_puzzle_builder import build_imported_game_verdict
                verdict = build_imported_game_verdict(
                    game=source_game,
                    move_evaluation=m,
                    broad_category=m.get("cognitive_gap") or None,
                )
                if verdict.status == AdmissionStatus.QUARANTINE:
                    continue
                puzzle_id = f"{analysis['game_id']}_m{m.get('move_number')}"
                
                # Skip already solved
                if puzzle_id in solved_puzzle_ids:
                    continue
                
                one_move_blunders.append({
                    "puzzle_id": puzzle_id,
                    "game_id": analysis["game_id"],
                    "fen": m.get("fen_before", ""),
                    "your_move": m.get("move", ""),
                    "solution": [m.get("best_move_uci") or m.get("best_move", "")],
                    "solution_san": m.get("best_move_san") or m.get("best_move", ""),
                    "cp_loss": cp_loss,
                    "move_number": m.get("move_number"),
                    "source": "your_game",
                    "pattern_type": verdict.broad_category or "calculation_depth",
                    "verified_admission": verdict.to_document(),
                })
    
    # Sort by cp_loss (worst blunders first)
    one_move_blunders.sort(key=lambda x: abs(x["cp_loss"]), reverse=True)
    
    from services.verified_puzzle_runtime import public_puzzle_payload
    return {
        "puzzles": [public_puzzle_payload(p) for p in one_move_blunders[:30]],
        "total": len(one_move_blunders),
        "solved_count": len(solved_puzzle_ids),
        "source": "stockfish_analysis"
    }


# ==================== DATA-DRIVEN TRAINING ====================

@router.get("/data-driven")
async def get_data_driven_training(user: User = Depends(get_current_user)):
    """
    Get personalized training based on user's actual game weaknesses.
    This analyzes recent games to find recurring patterns.
    """
    global db
    
    # Get recent analyses
    analyses = await db.game_analyses.find(
        {"user_id": user.user_id},
        {"_id": 0}
    ).sort("created_at", -1).limit(20).to_list(20)

    # Aggregate weakness patterns from real per-move cognitive_gap tags —
    # the old logic here read analysis["blunders"], a top-level array field
    # never populated on any real document (same bug fixed 2026-07-22 in
    # mission_generation_service.py), so this always returned nothing.
    from mission_generation_service import build_pattern_stats_from_analyses
    pattern_stats = build_pattern_stats_from_analyses(analyses)
    weakness_counts = {cat: stats["repeat_count_14d"] for cat, stats in pattern_stats.items()}

    # Sort by frequency
    sorted_weaknesses = sorted(
        weakness_counts.items(),
        key=lambda x: x[1],
        reverse=True
    )
    
    # Build training recommendations
    recommendations = []
    for weakness, count in sorted_weaknesses[:5]:
        recommendations.append({
            "weakness": weakness,
            "occurrences": count,
            "training_type": "prescribed",
            "priority": "high" if count >= 3 else "medium"
        })
    
    return {
        "recommendations": recommendations,
        "games_analyzed": len(analyses),
        "total_weaknesses_found": len(weakness_counts)
    }


# ==================== WEEKLY PLAN ====================

@router.get("/weekly-plan")
async def get_weekly_training_plan(user: User = Depends(get_current_user)):
    """
    Get personalized weekly training plan based on weaknesses.
    """
    global db
    
    # Get user's top weaknesses
    user_doc = await db.users.find_one({"user_id": user.user_id})
    weaknesses = user_doc.get("top_weaknesses", []) if user_doc else []
    
    # Get recent training activity
    recent_attempts = await db.puzzle_attempts.find(
        {"user_id": user.user_id},
        {"_id": 0}
    ).sort("created_at", -1).limit(50).to_list(50)
    
    # Calculate accuracy per weakness
    weakness_stats = {}
    for attempt in recent_attempts:
        weakness = attempt.get("weakness_type", "unknown")
        if weakness not in weakness_stats:
            weakness_stats[weakness] = {"correct": 0, "total": 0}
        weakness_stats[weakness]["total"] += 1
        if attempt.get("correct"):
            weakness_stats[weakness]["correct"] += 1
    
    # Build weekly plan
    days = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
    plan = []
    
    for i, day in enumerate(days):
        if i < len(weaknesses):
            weakness = weaknesses[i % len(weaknesses)] if weaknesses else "tactics"
            stats = weakness_stats.get(weakness, {"correct": 0, "total": 0})
            accuracy = (stats["correct"] / stats["total"] * 100) if stats["total"] > 0 else 0
            
            plan.append({
                "day": day,
                "focus": weakness,
                "puzzles_target": 5,
                "current_accuracy": round(accuracy, 1),
                "completed": False
            })
        else:
            plan.append({
                "day": day,
                "focus": "review",
                "puzzles_target": 3,
                "completed": False
            })
    
    return {
        "plan": plan,
        "weaknesses": weaknesses,
        "stats": weakness_stats
    }


# ==================== BOARD GEOMETRY LEARNING ====================

def _require_board_geometry(user: User):
    from services.board_geometry_service import feature_enabled
    if not feature_enabled(user):
        raise HTTPException(status_code=404, detail="Board Geometry is not enabled")


@router.get("/geometry/catalog")
async def get_board_geometry_catalog(user: User = Depends(get_current_user)):
    """Four deterministic board-vision modules inside canonical Training."""
    _require_board_geometry(user)
    from services.board_geometry_service import catalog
    from services.concept_mastery_service import get_board_geometry_mastery_projection
    payload = catalog()
    mastery = await get_board_geometry_mastery_projection(db, user.user_id)
    payload["mastery"] = mastery.get("modules", {})
    payload["completed_modules"] = sorted(
        module_id
        for module_id, record in payload["mastery"].items()
        if record.get("state") in {"remembered", "proven_in_games"}
    )
    return payload


@router.post("/geometry/start")
async def start_board_geometry_lesson(
    request: Dict = Body(...),
    user: User = Depends(get_current_user),
):
    _require_board_geometry(user)
    from services.teaching_engine import start_lesson
    module_id = str(request.get("module_id") or "")
    mode = str(request.get("mode") or "learning")
    if mode not in {"learning", "delayed"}:
        raise HTTPException(status_code=400, detail="mode must be learning or delayed")
    try:
        result = await start_lesson(
            db,
            f"geometry_{uuid.uuid4().hex}",
            user.user_id,
            "board_geometry",
            {
                "module_id": module_id,
                "mode": mode,
                "admin_preview": bool(request.get("admin_preview")),
            },
        )
    except KeyError:
        raise HTTPException(status_code=404, detail="Geometry module not found")
    if result.get("error"):
        raise HTTPException(status_code=409, detail=result)
    return result


@router.get("/geometry/session/{session_id}")
async def get_board_geometry_session(
    session_id: str,
    user: User = Depends(get_current_user),
):
    _require_board_geometry(user)
    from services.board_geometry_service import get_session
    result = await get_session(db, user.user_id, session_id)
    if result.get("error"):
        raise HTTPException(status_code=404, detail=result["error"])
    return result


@router.post("/geometry/action")
async def act_on_board_geometry_lesson(
    request: Dict = Body(...),
    user: User = Depends(get_current_user),
):
    _require_board_geometry(user)
    from services.teaching_engine import process_lesson_action
    session_id = str(request.get("session_id") or "")
    if not session_id:
        raise HTTPException(status_code=400, detail="session_id is required")
    response = request.get("response") or {}
    result = await process_lesson_action(
        db,
        session_id,
        user.user_id,
        response,
        interaction_id=request.get("interaction_id"),
    )
    if result.get("error"):
        raise HTTPException(status_code=409, detail=result["error"])
    return result


@router.post("/geometry/pause")
async def pause_board_geometry_lesson(
    request: Dict = Body(...),
    user: User = Depends(get_current_user),
):
    _require_board_geometry(user)
    from services.teaching_engine import exit_lesson
    session_id = str(request.get("session_id") or "")
    owned = await db.learning_sessions.find_one({
        "session_id": session_id,
        "user_id": user.user_id,
        "lesson_type": "board_geometry",
    }, {"_id": 1})
    if not owned:
        raise HTTPException(status_code=404, detail="Session not found")
    return await exit_lesson(db, session_id, "pause")


# ─── SHOW, DON'T ASK — the piece-safety lesson ──────────────────────
# docs/show_dont_ask_lesson_scope.md. Five screens, no multiple choice:
# watch your own move get punished, read the cause, replay the position
# until you play something safe, do it again somewhere else, carry one
# habit sentence. Board geometry only -- no engine on any request, so a
# click costs nothing.

class SafetyAttemptRequest(BaseModel):
    fen: str
    move: str


class FocusLessonAttempt(BaseModel):
    position_id: str
    move: str
    tries: int = 1


@router.get("/focus-lesson/status")
async def focus_lesson_status(user: User = Depends(get_current_user)):
    """Does this student still have to meet the idea behind their focus?"""
    from services import focus_lesson

    return await focus_lesson.status(db, user.user_id)


@router.get("/focus-lesson")
async def get_focus_lesson(user: User = Depends(get_current_user)):
    """The idea, his own position, and where to practise it afterwards."""
    from services import focus_lesson

    return await focus_lesson.build(db, user.user_id)


@router.post("/focus-lesson/attempt")
async def try_focus_lesson(request: FocusLessonAttempt,
                           user: User = Depends(get_current_user)):
    from services import focus_lesson

    result = await focus_lesson.attempt(
        db, user.user_id, request.position_id, request.move, request.tries)
    if result is None:
        raise HTTPException(status_code=404, detail="Position not found")
    return result


@router.post("/focus-lesson/done")
async def finish_focus_lesson(user: User = Depends(get_current_user)):
    from services import focus_lesson

    return {"done": await focus_lesson.finish(db, user.user_id)}


@router.get("/safety-lesson")
async def get_safety_lesson(user: User = Depends(get_current_user)):
    """The next lesson built from this player's own games.

    Own moments first, because the force of the opening screen is that this
    really happened to him. The transfer position comes from a DIFFERENT game
    of his when one exists, and from the community pool when it does not --
    labelled honestly either way, never passed off as his.
    """
    from services.show_dont_ask_lesson import (
        build_lesson,
        transfer_position_is_usable,
    )

    observations = await db.move_observations.find(
        {"user_id": user.user_id, "subtype": "destination_safety_exact"},
        {"_id": 0, "fen_before": 1, "move_san": 1, "game_id": 1,
         "move_number": 1, "derived_at": 1},
    ).sort("derived_at", -1).to_list(400)

    moment = None
    for row in observations:
        if row.get("fen_before") and row.get("move_san"):
            if build_lesson(row["fen_before"], row["move_san"]) is not None:
                moment = row
                break
    if moment is None:
        return {"available": False,
                "reason": "no punished piece-safety moment in your games yet"}

    # Transfer: another of his games first.
    transfer_fen, own = None, True
    for row in observations:
        if row.get("game_id") == moment.get("game_id"):
            continue
        candidate = row.get("fen_before")
        if candidate and transfer_position_is_usable(candidate):
            transfer_fen = candidate
            break

    # Falling back to the community pool. Gated on the same board check, so a
    # position with no safe move -- an unpassable screen -- cannot be served.
    if transfer_fen is None:
        pool = await db.community_puzzles.find(
            {"issue_type": "piece_safety", "approved": True},
            {"_id": 0, "fen": 1},
        ).limit(60).to_list(60)
        for row in pool:
            candidate = row.get("fen")
            if candidate and transfer_position_is_usable(candidate):
                transfer_fen, own = candidate, False
                break

    lesson = build_lesson(
        moment["fen_before"], moment["move_san"],
        transfer_fen=transfer_fen, transfer_is_own_game=own,
    )
    lesson["available"] = True
    lesson["source_game_id"] = moment.get("game_id")
    return lesson


@router.post("/safety-lesson/attempt")
async def grade_safety_attempt(
    request: SafetyAttemptRequest,
    user: User = Depends(get_current_user),
):
    """Grade one attempt. Stateless and board-only, so it is instant.

    A rejected move gets no verdict word -- it gets the arrow of the piece
    that would take it, and the player tries again.
    """
    from services.show_dont_ask_lesson import grade_attempt

    return grade_attempt(request.fen, request.move)
