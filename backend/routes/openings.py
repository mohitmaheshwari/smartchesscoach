"""
Opening Training Routes
=======================

Handles the Opening Training Lab functionality:
- Opening repertoire management
- Opening lessons
- Interactive practice mode
- Progress tracking
"""

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel
from typing import Optional, Dict, List
import logging
import chess
import random

logger = logging.getLogger(__name__)

router = APIRouter(tags=["Openings"])

# Database reference - will be set by server.py
db = None

# LLM function reference - will be set by server.py
call_llm = None


def set_db(database):
    """Set the database reference for opening routes"""
    global db
    db = database


def set_llm(llm_func):
    """Set the LLM function reference for opening routes"""
    global call_llm
    call_llm = llm_func


# Import User model and get_current_user from auth routes
from routes.auth import User, get_current_user
from routes.admin import require_admin


# ==================== MODELS ====================

class PracticeStartRequest(BaseModel):
    """Request to start interactive practice session"""
    opening_key: str


class PracticeMoveRequest(BaseModel):
    """Request to make a move in practice mode"""
    session_id: str
    move: str  # UCI format (e.g., "e2e4") or SAN format (e.g., "e4")


class ProgressUpdateRequest(BaseModel):
    """Request to update learning progress"""
    main_line_progress: Optional[int] = None
    trap_learned: Optional[str] = None
    practiced: Optional[bool] = False
    # The coach's objective this lesson opened on, when it had one.
    objective: Optional[str] = None


class OpeningCorrectionRequest(BaseModel):
    source_context: str
    opening_key: str
    opening_name: Optional[str] = None
    variation_name: Optional[str] = None
    trap_name: Optional[str] = None
    correction_type: str
    current_moves: List[str] = []
    current_fen: Optional[str] = None
    corrected_pgn: Optional[str] = None
    corrected_san_text: Optional[str] = None
    corrected_name: Optional[str] = None
    corrected_explanation: Optional[str] = None
    notes: Optional[str] = None


# ==================== ENDPOINTS ====================

@router.get("/openings/repertoire")
async def get_opening_repertoire(user: User = Depends(get_current_user)):
    """
    Get user's opening repertoire - openings they've played + recommendations.
    """
    from services.opening_library_service import get_user_opening_repertoire
    
    repertoire = await get_user_opening_repertoire(db, user.user_id)
    return repertoire


@router.get("/openings/coach")
async def get_opening_coach(user: User = Depends(get_current_user)):
    """The personal opening coach: one read for the /openings landing page.

    Declared before /openings/{opening_key}, which would otherwise take
    "coach" as an opening key. Shape: services/opening_coach.py.
    """
    from services.opening_coach import build_opening_coach

    return await build_opening_coach(db, user.user_id)


@router.get("/openings/learning")
async def get_opening_learning(user: User = Depends(get_current_user)):
    """What the student has done in openings and whether it reached a real
    game. The light read for Home and Progress: services/opening_learning.py.
    """
    from services.opening_learning import opening_learning

    return await opening_learning(db, user.user_id)


@router.get("/openings/profile")
async def get_user_opening_profile(user: User = Depends(get_current_user)):
    """Return the calling user's per-opening identity profile.

    Phase-3 Component 4 (locked 2026-05-19). Pulls from the cached
    db.user_opening_profiles collection (auto-recomputes if stale via
    get_opening_profile staleness check). Frontend uses this to show
    the user's actual repertoire — top openings as W/B, win rates,
    recurring deviations, trap exposure.

    Schema documented in services/user_opening_profile.py module
    docstring.
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    try:
        from services.user_opening_profile import get_opening_profile
    except ImportError as e:
        raise HTTPException(status_code=500, detail=f"Profile service unavailable: {e}")
    profile = await get_opening_profile(db, user.user_id)
    if not profile:
        # No data yet — return clean empty shape so frontend doesn't crash.
        return {
            "success": True,
            "user_id": user.user_id,
            "total_analyzed_games": 0,
            "white": {"total_games": 0, "openings": []},
            "black": {"total_games": 0, "openings": []},
            "trap_exposure": {"by_trap": []},
            "recurring_deviations": [],
            "computed_at": None,
        }
    # Strip mongo-internal field, format datetime for JSON
    profile.pop("_id", None)
    if profile.get("computed_at"):
        try:
            profile["computed_at"] = profile["computed_at"].isoformat()
        except Exception:
            pass
    return {"success": True, **profile}


@router.get("/openings/library")
async def get_opening_library():
    """
    Get all openings in the teaching library (includes code + admin overrides).
    """
    from services.opening_feedback_admin_service import list_effective_openings
    
    openings = await list_effective_openings(db)
    # Convert to simpler format for library listing
    library_list = [
        {
            "key": opening["opening_key"],
            "name": opening["opening_name"],
            "has_admin_override": opening.get("updated_at") is not None,
            "eco": opening.get("eco") or "",
            "color": opening.get("color") or "white",
            "first_moves": opening.get("first_moves") or [],
        }
        for opening in openings
    ]
    return {"openings": library_list}


@router.get("/openings/match")
async def match_opening_to_library_endpoint(opening_name: str, eco: str = None):
    """
    Match an opening name to our library using intelligent aliasing.
    
    This handles variations like "Giuoco Piano Game" -> "italian-game".
    
    Args:
        opening_name: The opening name from a game (e.g., "Giuoco Piano Game")
        eco: Optional ECO code (e.g., "C54")
    
    Returns:
        library_key: The key in our library, or null if not found
    """
    from services.opening_library_service import match_opening_to_library, get_opening_data
    
    library_key = match_opening_to_library(opening_name, eco)
    
    if library_key:
        opening_data = get_opening_data(library_key)
        return {
            "found": True,
            "library_key": library_key,
            "library_name": opening_data["name"] if opening_data else None
        }
    
    return {
        "found": False,
        "library_key": None,
        "library_name": None
    }


@router.get("/openings/{opening_key}")
async def get_opening_lesson(
    opening_key: str, 
    variation: str = None,
    player_color: Optional[str] = None,
    user: User = Depends(get_current_user)
):
    """
    Get full opening lesson data from the JSON theory tree.
    Optional: ?variation=french_advance to get a specific variation.
    """
    from services.curriculum_content_validator import (
        get_defense_ready_trap_ids,
        trap_content_id,
    )
    from services.opening_library_service import resolve_teachable_opening
    from services.opening_theory_json_service import (
        get_available_variations,
        get_lesson_move_steps,
        get_opening_theory,
    )
    from services.trap_library import get_traps_for_opening
    
    lesson_resolution = resolve_teachable_opening(opening_key)
    if not lesson_resolution:
        raise HTTPException(
            status_code=404,
            detail="Verified opening lesson not found",
        )
    canonical_key = lesson_resolution["lesson_key"]
    theory = get_opening_theory(canonical_key)
    if not theory:
        raise HTTPException(status_code=404, detail="Verified opening lesson not found")
    
    variations = get_available_variations(canonical_key)
    trap_opening_key = canonical_key.replace("_", "-")
    traps = get_traps_for_opening(trap_opening_key)
    publishable_traps = get_defense_ready_trap_ids()
    
    # Pick the requested variation or default to first (may be None
    # for openings that don't split into variations — the service handles
    # None by falling back to the opening's main_line, so ALWAYS call it).
    # Default to the authored primary response tree. A named variation is
    # loaded only when the player explicitly selects it.
    target_variation_key = variation
    main_line = get_lesson_move_steps(canonical_key, target_variation_key)
    
    # Build trap details.
    # trap.full_line = setup_moves + trap-only moves. TrapPractice.jsx
    # already prepends setup_moves separately, so `trap_line` must be
    # the trap-only tail — sending full_line here made the demo play
    # the setup twice and chess.js rejected the second pass with
    # "Invalid move: e4" (already on e4). Slice from len(setup_moves).
    trap_details = []
    for trap in traps:
        if trap_content_id(trap_opening_key, trap.get("name", "")) not in publishable_traps:
            continue
        trap_details.append({
            "content_id": trap_content_id(
                trap_opening_key,
                trap.get("name", ""),
            ),
            "name": trap["name"],
            "description": trap.get("description", ""),
            "setup_moves": trap.get("setup_moves", []),
            "trap_line": trap.get("trap_line", []),
            "difficulty": trap.get("difficulty", "intermediate"),
            "result_type": trap.get("result_type", ""),
            "canonical_source": "backend/data/traps.json",
        })
    
    requested_player_color = str(player_color or theory.get("color") or "white").lower()
    if requested_player_color not in {"white", "black"}:
        raise HTTPException(status_code=422, detail="player_color must be white or black")

    lesson_data = {
        "content_id": canonical_key,
        "name": theory.get("name", opening_key.replace("_", " ").title()),
        "eco": ", ".join(theory.get("eco_prefix", [])),
        "description": theory.get("white_plan", "") + " / " + theory.get("black_plan", ""),
        "color": str(theory.get("color") or "white").lower(),
        "player_color": requested_player_color,
        "player_role": (
            "chosen_opening"
            if requested_player_color == str(theory.get("color") or "white").lower()
            else "answering_opponent"
        ),
        "first_moves": theory.get("main_line", [])[:5],
        "main_line": main_line,
        # common_learnings is populated for a minority of openings; fall
        # back to golden_rules (present on ~half) so the Key Ideas card
        # isn't empty on Italian Game / Ruy Lopez / Caro-Kann / etc.
        "key_ideas": (
            theory.get("common_learnings")
            or theory.get("golden_rules")
            or []
        ),
        "common_mistakes": [],
        "traps": trap_details,
        "what_if": [],
        "identity": "open" if any(m in theory.get("main_line", []) for m in ["e4", "e5"]) else "closed",
        "variations": [{
            "key": v["key"],
            "name": v["name"],
            "total_moves": v["total_moves"],
        } for v in variations],
        "active_variation": target_variation_key,
        "requested_content_id": lesson_resolution["requested_key"],
        "recognized_opening_name": lesson_resolution["recognized_opening_name"],
        "lesson_relation": lesson_resolution["lesson_relation"],
    }
    
    # Add user-specific progress data
    progress_doc = await db.user_opening_mastery.find_one({
        "user_id": user.user_id,
        "opening_key": {"$in": [
            opening_key,
            canonical_key,
            lesson_resolution["public_lesson_key"],
        ]},
    })

    user_progress = {}
    if progress_doc:
        color_prefix = requested_player_color
        last_practice = progress_doc.get("last_practice_evidence") or {}
        matching_last_practice = (
            last_practice
            if last_practice.get("player_color") == requested_player_color
            else None
        )
        user_progress = {
            "phase": progress_doc.get("phase", "introduction"),
            "evidence_status": (
                matching_last_practice.get("status")
                if matching_last_practice
                else "unverified"
            ),
            "traps_learned": progress_doc.get("traps_handled", []),
            "times_practiced": progress_doc.get(
                f"{color_prefix}_practice_attempts", 0
            ),
            "independent_completions": progress_doc.get(
                f"{color_prefix}_independent_practice_completions", 0
            ),
            "assisted_completions": progress_doc.get(
                f"{color_prefix}_assisted_practice_completions", 0
            ),
            "last_practiced": (
                matching_last_practice.get("recorded_at")
                if matching_last_practice
                else None
            ),
            "last_practice_evidence": matching_last_practice,
            "mastery_awarded_by_practice": False,
        }

    user_mistakes = await _compute_opening_mistakes(
        user.user_id,
        canonical_key,
        player_color=requested_player_color,
    )

    return {
        "opening": lesson_data,
        "user_progress": user_progress,
        "user_mistakes": user_mistakes,
        "learning_progress": user_progress,
    }


@router.get("/openings/{opening_key}/lesson-plan")
async def get_opening_lesson_plan(
    opening_key: str,
    player_color: Optional[str] = None,
    objective: Optional[str] = None,
    speak: bool = False,
    user: User = Depends(get_current_user),
):
    """One ordered thread for this student, with nothing to choose first.

    The old page handed over three variation chips and four tabs before it
    taught anything. Deciding what someone should study next is the
    coaching, so the ordering happens here and the page just follows it.
    """
    from services.opening_lesson_plan import build_lesson_plan

    plan = await build_lesson_plan(
        db,
        user.user_id,
        opening_key,
        player_color=player_color,
        objective=objective,
        speak=speak,
    )
    if not plan:
        raise HTTPException(status_code=404, detail="No lesson for this opening")
    return plan


async def _compute_opening_mistakes(
    user_id: str,
    opening_key: str,
    player_color: Optional[str] = None,
) -> List[Dict]:
    """Authoritative opening-mistake finder.

    Policy (what counts as an "opening mistake"):
      1. The game belongs to the right opening family (normalized match).
      2. The user's move deviated from THEORY (per curriculum JSON tree).
      3. Stockfish flagged that same move as a real mistake (cp_loss
         within MISTAKE_CP_MIN..MISTAKE_CP_MAX).

    Both conditions 2 AND 3 must hold. A deviation that the engine says
    is fine (transposition / alternate book move) is NOT a mistake. A
    stockfish-flagged blunder that happens AFTER we left book is NOT an
    opening mistake — it's middlegame.

    Each returned mistake carries deterministic coach commentary built
    from the theory node's right_feedback / golden_rules — no LLM,
    no invention.
    """
    from services.opening_normalizer import (
        normalize_opening,
        canonical_name_for_curriculum_key,
        color_for_curriculum_key,
    )
    from services.opening_theory_walker import (
        walk_opening_theory,
        build_mistake_commentary,
        get_opening_curriculum,
    )

    canonical = canonical_name_for_curriculum_key(opening_key)
    if not canonical:
        return []
    # If we have no curriculum for this opening, we can't honestly call
    # anything an "opening mistake" — return empty rather than fall back
    # to the heuristic (that's what the user pushed back on).
    if not get_opening_curriculum(opening_key):
        return []

    requested_color = str(player_color or "").lower()
    if requested_color and requested_color not in {"white", "black"}:
        return []
    color_filter = requested_color or color_for_curriculum_key(opening_key)

    query = {"user_id": user_id, "is_analyzed": True}
    if color_filter:
        query["user_color"] = color_filter

    games = await db.games.find(
        query,
        {"_id": 0, "game_id": 1, "opening": 1, "user_color": 1},
    ).to_list(500)

    from services.standard_chess import without_variants
    matching = [
        g for g in without_variants(games)
        if normalize_opening(g.get("opening")) == canonical
    ]
    if not matching:
        return []

    game_by_id = {g["game_id"]: g for g in matching if g.get("game_id")}
    game_ids = list(game_by_id.keys())
    if not game_ids:
        return []

    MISTAKE_CP_MIN = 50      # inaccuracy threshold
    MISTAKE_CP_MAX = 3000    # cap out mate-detection sentinels

    def _norm_san(s: str) -> str:
        return (s or "").replace("+", "").replace("#", "").replace("!", "").replace("?", "").lower()

    mistakes: List[Dict] = []
    async for analysis in db.game_analyses.find(
        {"user_id": user_id, "game_id": {"$in": game_ids}},
        {
            "_id": 0,
            "game_id": 1,
            "stockfish_analysis.move_evaluations": 1,
        },
    ):
        game_id = analysis.get("game_id")
        game = game_by_id.get(game_id)
        if not game:
            continue
        user_color = (game.get("user_color") or "white").lower()
        moves = (analysis.get("stockfish_analysis") or {}).get("move_evaluations") or []
        if not moves:
            continue

        # Sort by move_number + FEN active-color to get true ply order.
        # move_number is full-move count, so each full move has a white
        # and black ply with the same move_number. We order within by
        # active color: white first.
        def _ply_sort_key(m):
            mn = m.get("move_number") or 0
            fb = m.get("fen_before") or ""
            parts = fb.split()
            active = parts[1] if len(parts) >= 2 else "w"
            return (mn, 0 if active == "w" else 1)
        moves = sorted(moves, key=_ply_sort_key)

        san_history = [(m.get("move") or "").strip() for m in moves]
        # Trim trailing empties (shouldn't happen, but be safe)
        while san_history and not san_history[-1]:
            san_history.pop()
        if not san_history:
            continue

        plies = walk_opening_theory(opening_key, san_history)
        if not plies:
            continue

        # We only care about the FIRST deviation, and only if it was the
        # user's move. If opponent deviated first, we stop — no user
        # opening mistake in this game.
        deviation = next((p for p in plies if not p.get("in_theory")), None)
        if not deviation:
            continue  # game stayed in book as far as we know it
        if deviation.get("side") != user_color:
            continue  # opponent deviated, not us

        ply_index = deviation.get("ply")
        if ply_index is None or ply_index >= len(moves):
            continue
        dev_move = moves[ply_index]

        played_san = (dev_move.get("move") or "").strip()
        best_san = (dev_move.get("best_move") or "").strip()
        cp_loss = dev_move.get("cp_loss")
        if cp_loss is None or not played_san:
            continue
        cp_abs = abs(cp_loss)
        # Stockfish must also flag it as a real mistake. A theory
        # deviation that the engine says is fine is NOT an opening
        # mistake — it's a viable transposition.
        if cp_abs < MISTAKE_CP_MIN or cp_abs > MISTAKE_CP_MAX:
            continue
        if best_san and _norm_san(played_san) == _norm_san(best_san):
            continue

        commentary = build_mistake_commentary(opening_key, deviation, played_san)

        mistakes.append({
            "game_id": game_id,
            "move_number": dev_move.get("move_number"),
            "ply": ply_index,
            "your_move": played_san,
            "your_move_uci": dev_move.get("move_uci"),
            "best_move": best_san or deviation.get("expected"),
            "best_move_uci": dev_move.get("best_move_uci"),
            "book_move": deviation.get("expected"),
            "cp_loss": cp_abs,
            "fen_before": dev_move.get("fen_before") or "",
            "moves_before": san_history[:ply_index],
            "coach": commentary,  # opening_name / summary / book_line / principle
            "cognitive_gap": dev_move.get("cognitive_gap"),
        })

    mistakes.sort(key=lambda x: -x["cp_loss"])
    return mistakes[:5]


@router.post("/openings/corrections")
async def submit_opening_correction(
    correction: OpeningCorrectionRequest,
    user: User = Depends(require_admin)
):
    """Save an opening/trap correction and apply it immediately as a live override.

    Admins only: the override is served to every student, not just this one."""
    from services.opening_correction_service import save_opening_correction

    if not correction.corrected_pgn and not correction.corrected_san_text and not correction.corrected_name and not correction.corrected_explanation:
        raise HTTPException(status_code=400, detail="Please provide corrected PGN, SAN moves, name, or explanation")

    saved = await save_opening_correction(db, user.user_id, correction.model_dump())
    return {
        "success": True,
        "correction": saved,
        "message": "Opening correction saved and applied immediately."
    }


@router.get("/openings/{opening_key}/corrections")
async def get_opening_corrections_endpoint(
    opening_key: str,
    user: User = Depends(get_current_user)
):
    from services.opening_correction_service import get_opening_corrections

    corrections = await get_opening_corrections(db, opening_key)
    return {
        "opening_key": opening_key,
        "corrections": corrections,
        "count": len(corrections)
    }


@router.post("/openings/{opening_key}/progress")
async def update_opening_progress(
    opening_key: str,
    progress_data: ProgressUpdateRequest,
    user: User = Depends(get_current_user)
):
    """
    Update user's learning progress on an opening.
    """
    from services.opening_library_service import update_learning_progress
    
    result = await update_learning_progress(
        db,
        user.user_id,
        opening_key,
        main_line_progress=progress_data.main_line_progress,
        trap_learned=progress_data.trap_learned,
        practiced=progress_data.practiced
    )

    # Which of the student's own decisions this lesson was about. Rebuilt on
    # the server from their games, so the browser cannot invent one.
    result["objective_recorded"] = False
    if progress_data.objective:
        from services.opening_coach import objective_by_key, objective_snapshot
        from services.opening_learning import record_objective_evidence

        obj = await objective_by_key(db, user.user_id, progress_data.objective)
        canonical = _canonical_lesson_key(opening_key)
        lesson = ((obj or {}).get("family") or {}).get("lesson_key")
        if obj and canonical and lesson and _canonical_lesson_key(lesson) == canonical:
            result["objective_recorded"] = await record_objective_evidence(
                db, user.user_id, canonical, objective_snapshot(obj), "studied")

    return result


def _canonical_lesson_key(opening_key: str) -> Optional[str]:
    """The key user_opening_mastery rows are stored under."""
    from services.opening_library_service import get_opening_data

    opening = get_opening_data(opening_key)
    return (opening.get("canonical_key") or opening_key) if opening else None


# ==================== INTERACTIVE PRACTICE MODE ====================

async def _record_practice_completion(
    session: Dict,
    completion_kind: str,
) -> Dict:
    """Write one idempotent, non-mastery practice evidence item."""
    from services.opening_mastery_tracker import record_opening_practice_completion

    snap = session.get("objective")
    mastery_key = session.get("canonical_opening_key") or session["opening_key"]
    shown = False
    if snap:
        from services.opening_learning import answer_was_just_shown

        shown = await answer_was_just_shown(
            db, session["user_id"], mastery_key, snap["key"])

    result = await record_opening_practice_completion(
        db,
        session["user_id"],
        mastery_key,
        session["session_id"],
        session.get("user_color") or "white",
        player_role=session.get("player_role"),
        mistakes_count=len(session.get("mistakes_made") or []),
        hints_used=int(session.get("hints_used") or 0),
        # One decision from the student's own game is not the whole line.
        completion_kind="own_position" if snap else completion_kind,
        answer_shown=shown,
    )
    if snap and result.get("recorded"):
        from services.opening_learning import record_objective_evidence

        alone = result.get("evidence_status") == "independent_practice"
        await record_objective_evidence(
            db, session["user_id"], mastery_key,
            snap, "independent" if alone else "assisted")
        if completion_kind == "authored_line":
            result["message"] = (
                "You found the stronger move with no help. "  # allow-noncentral-caption: engine fact
                "I will look for it in your new games."
                if alone else
                "You found it. You saw the answer a short while ago. "
                "Come back later and try it with no help."
                if shown and not session.get("mistakes_made") and not session.get("hints_used") else
                "You found it with some help. Next time, try it with no help."
            )
    return result


@router.post("/openings/{opening_key}/practice/start")
async def start_practice_session(
    opening_key: str,
    player_color: Optional[str] = None,
    objective: Optional[str] = None,
    user: User = Depends(get_current_user)
):
    """
    Start an interactive practice session for an opening.

    With `objective` (the key from GET /openings/coach) the session starts on
    the student's own position and asks for that one decision.
    
    The coach plays the opponent's moves and provides Socratic feedback
    when the user makes mistakes.
    """
    from services.opening_library_service import get_opening_data
    import uuid
    from datetime import datetime, timezone
    
    opening = get_opening_data(opening_key)
    if not opening:
        raise HTTPException(status_code=404, detail="Opening not found")
    
    session_id = str(uuid.uuid4())
    
    # Initialize the board
    board = chess.Board()
    
    # Determine who moves first
    authored_color = str(opening["color"]).lower()
    user_color = str(player_color or authored_color).lower()
    if user_color not in {"white", "black"}:
        raise HTTPException(status_code=422, detail="player_color must be white or black")
    player_role = (
        "chosen_opening"
        if user_color == authored_color
        else "answering_opponent"
    )
    
    # Create session
    session = {
        "session_id": session_id,
        "user_id": user.user_id,
        "opening_key": opening_key,
        "canonical_opening_key": opening.get("canonical_key") or opening_key,
        "opening_name": opening["name"],
        "user_color": user_color,
        "player_role": player_role,
        "fen": board.fen(),
        "move_history": [],
        "main_line": opening["main_line"],
        "current_main_line_index": 0,
        "status": "active",
        "mistakes_made": [],
        "hints_used": 0,
        "created_at": datetime.now(timezone.utc)
    }

    if objective:
        from services.opening_coach import (
            objective_by_key,
            objective_snapshot,
            practice_hint_for,
        )

        obj = await objective_by_key(db, user.user_id, objective)
        # A key that is stale, forged or for the other side falls back to the
        # normal line rather than failing the student's practice.
        lesson = ((obj or {}).get("family") or {}).get("lesson_key")
        if (obj and lesson and obj["player_color"] == user_color
                and _canonical_lesson_key(lesson) == session["canonical_opening_key"]):
            session["objective"] = objective_snapshot(obj)
            session["main_line"] = [{"move": obj["better_san"],
                                     "explanation": practice_hint_for(obj)}]
            session["fen"] = obj["fen"]
            board = chess.Board(obj["fen"])
            await db.opening_practice_sessions.insert_one(session)
            return {
                "session_id": session_id,
                "opening_name": opening["name"],
                "user_color": user_color,
                "player_role": player_role,
                "fen": session["fen"],
                "coach_move": None,
                "coach_explanation": None,
                "hint": None,
                "prompt": "This spot is from your own games. What is the stronger move?",  # allow-noncentral-caption: engine fact
                "objective_key": objective,
                "move_number": board.fullmove_number,
                "is_user_turn": True,
            }

    # If user plays black, play white's first move automatically
    coach_move = None
    coach_explanation = None
    
    if user_color == "black" and len(opening["main_line"]) > 0:
        first_move_data = opening["main_line"][0]
        move = board.push_san(first_move_data["move"])
        session["fen"] = board.fen()
        session["move_history"].append({
            "move": first_move_data["move"],
            "uci": move.uci(),
            "by": "coach"
        })
        session["current_main_line_index"] = 1
        coach_move = first_move_data["move"]
        coach_explanation = first_move_data["explanation"]
    
    # Store session
    await db.opening_practice_sessions.insert_one(session)
    
    # Get expected move for user
    expected_idx = session["current_main_line_index"]
    expected_explanation = None
    if expected_idx < len(opening["main_line"]):
        opening["main_line"][expected_idx]["move"]
        expected_explanation = opening["main_line"][expected_idx]["explanation"]
    
    return {
        "session_id": session_id,
        "opening_name": opening["name"],
        "user_color": user_color,
        "player_role": player_role,
        "fen": session["fen"],
        "coach_move": coach_move,
        "coach_explanation": coach_explanation,
        "hint": "Your move. Think about what move controls the center or develops a piece." if not expected_explanation else None,
        "move_number": (expected_idx // 2) + 1,
        "is_user_turn": True
    }


@router.post("/openings/practice/move")
async def make_practice_move(
    request: PracticeMoveRequest,
    user: User = Depends(get_current_user)
):
    """
    Make a move in the practice session.
    
    Returns Socratic feedback if the move is incorrect,
    or plays the opponent's response if correct.
    """
    
    # Get session
    session = await db.opening_practice_sessions.find_one({
        "session_id": request.session_id,
        "user_id": user.user_id,
        "status": "active"
    })
    
    if not session:
        raise HTTPException(status_code=404, detail="Session not found or already completed")
    
    # Set up board
    board = chess.Board(session["fen"])
    main_line = session["main_line"]
    current_idx = session["current_main_line_index"]
    
    # Try to parse user's move
    try:
        # Try UCI first
        if len(request.move) >= 4:
            try:
                move = chess.Move.from_uci(request.move)
                if move in board.legal_moves:
                    user_san = board.san(move)
                else:
                    move = board.parse_san(request.move)
                    user_san = request.move
            except:
                move = board.parse_san(request.move)
                user_san = request.move
        else:
            move = board.parse_san(request.move)
            user_san = request.move
    except Exception:
        return {
            "valid": False,
            "error": f"Invalid move: {request.move}",
            "fen": session["fen"]
        }
    
    # Check if it's the expected move from main line
    expected_move_data = main_line[current_idx] if current_idx < len(main_line) else None
    
    if not expected_move_data:
        # Practice complete
        await db.opening_practice_sessions.update_one(
            {"session_id": request.session_id, "user_id": user.user_id},
            {"$set": {"status": "completed", "completion_kind": "authored_line"}},
        )
        evidence = await _record_practice_completion(session, "authored_line")
        return {
            "valid": True,
            "complete": True,
            "message": (
                "Practised independently. You found the plan without help. "
                "That is evidence of understanding, not mastery yet; "
                "I will look for it in a real game."
                if evidence["evidence_status"] == "independent_practice"
                else "Practised with help. We will test it again later without help."
            ),
            "fen": session["fen"],
            **evidence,
        }
    
    expected_san = expected_move_data["move"]
    is_correct = user_san.replace("+", "").replace("#", "") == expected_san.replace("+", "").replace("#", "")

    # A different move is not automatically wrong, whatever the flag says.
    # Wrong needs evidence; a move nothing could measure is "also good". The
    # flag still decides only whether a measured sound move ends the session.
    if not is_correct:
        from services.personalized_opening_coach import (
            personalized_opening_coach_enabled,
        )
        from services.opening_practice_evidence import (
            QUICK_DEPTH,
            judge_alternative,
            student_rating,
        )

        counts = personalized_opening_coach_enabled()
        objective = session.get("objective") or {}
        known_wrong = bool(
            objective.get("played_san")
            and objective.get("better_san") == expected_san
            and " ".join(str(objective.get("fen") or "").split()[:4]) == board.epd()
            and board.san(move) == objective["played_san"]
        )
        alternative = await judge_alternative(
            board, move, rating=await student_rating(db, user.user_id),
            known_wrong=known_wrong, **({} if counts else {"depth": QUICK_DEPTH}))
        if alternative["verdict"] == "also_good" and not (alternative["sound"] and counts):
            # Not the move we are practising, and not a mistake: nothing is
            # recorded against the student and they simply go again.
            return {
                "valid": True,
                "correct": False,
                "also_good": True,
                "try_again": True,
                "move_quality": "also_good",
                "fen": session["fen"],
                "feedback": {"type": "also_good", "message": alternative["message"]},
            }
        if alternative["verdict"] == "also_good":
            board.push(move)
            new_history = session["move_history"] + [{
                "move": user_san,
                "uci": move.uci(),
                "by": "user",
                "evidence": "sound_alternative",
            }]
            await db.opening_practice_sessions.update_one(
                {"session_id": request.session_id, "user_id": user.user_id},
                {"$set": {
                    "fen": board.fen(),
                    "move_history": new_history,
                    "status": "completed",
                    "completion_kind": "sound_alternative",
                    "engine_cp_loss": alternative["cp_loss"],
                }},
            )
            evidence = await _record_practice_completion(
                session,
                "sound_alternative",
            )
            reply = (alternative.get("reply_line") or [None])[0]
            reply_text = f" A likely reply is {reply}." if reply else ""
            return {
                "valid": True,
                "correct": True,
                "complete": True,
                "move_quality": "sound_alternative",
                "fen": board.fen(),
                "engine_cp_loss": alternative["cp_loss"],
                "message": (
                    "That is a sound alternative, so I will not mark it wrong."
                    f"{reply_text} It leads to a different plan; I will watch "
                    "for this decision in your real games. In openings, judge "
                    "a move by the position it creates, not whether it matches "
                    "one memorised line."
                ),
                **evidence,
            }
    
    if is_correct:
        # Correct move!
        board.push(move)
        
        # Update session
        new_history = session["move_history"] + [{
            "move": user_san,
            "uci": move.uci(),
            "by": "user"
        }]
        
        next_idx = current_idx + 1
        
        # Check if practice is complete
        if next_idx >= len(main_line):
            await db.opening_practice_sessions.update_one(
                {"session_id": request.session_id},
                {"$set": {
                    "fen": board.fen(),
                    "move_history": new_history,
                    "current_main_line_index": next_idx,
                    "status": "completed",
                    "completion_kind": "authored_line",
                }}
            )
            evidence = await _record_practice_completion(session, "authored_line")
            return {
                "valid": True,
                "correct": True,
                "complete": True,
                "fen": board.fen(),
                "message": (
                    "Practised independently. You found the plan without help. "
                    "That is evidence of understanding, not mastery yet; "
                    "I will look for it in a real game."
                    if evidence["evidence_status"] == "independent_practice"
                    else "Practised with help. We will test it again later without help."
                ),
                "explanation": expected_move_data["explanation"],
                **evidence,
            }
        
        # Play coach's response
        coach_move_data = main_line[next_idx]
        coach_move = board.push_san(coach_move_data["move"])
        
        new_history.append({
            "move": coach_move_data["move"],
            "uci": coach_move.uci(),
            "by": "coach"
        })
        
        final_idx = next_idx + 1
        
        # Update session
        await db.opening_practice_sessions.update_one(
            {"session_id": request.session_id},
            {"$set": {
                "fen": board.fen(),
                "move_history": new_history,
                "current_main_line_index": final_idx
            }}
        )
        
        # Check if complete after coach move
        if final_idx >= len(main_line):
            await db.opening_practice_sessions.update_one(
                {"session_id": request.session_id},
                {"$set": {
                    "status": "completed",
                    "completion_kind": "authored_line",
                }}
            )
            evidence = await _record_practice_completion(session, "authored_line")
            return {
                "valid": True,
                "correct": True,
                "complete": True,
                "fen": board.fen(),
                "your_move_explanation": expected_move_data["explanation"],
                "coach_move": coach_move_data["move"],
                "coach_explanation": coach_move_data["explanation"],
                "message": (
                    "Practised independently. You found the plan without help. "
                    "That is evidence of understanding, not mastery yet; "
                    "I will look for it in a real game."
                    if evidence["evidence_status"] == "independent_practice"
                    else "Practised with help. We will test it again later without help."
                ),
                **evidence,
            }
        
        # Get hint for next move
        main_line[final_idx]
        
        return {
            "valid": True,
            "correct": True,
            "fen": board.fen(),
            "your_move_explanation": expected_move_data["explanation"],
            "coach_move": coach_move_data["move"],
            "coach_explanation": coach_move_data["explanation"],
            "move_number": (final_idx // 2) + 1,
            "is_user_turn": True,
            "dynamic_coaching": None,
        }
    
    else:
        # Incorrect move - provide Socratic feedback
        # Don't update the board, give the user another chance
        
        # Record the mistake
        mistake = {
            "expected": expected_san,
            "played": user_san,
            "move_number": current_idx
        }
        
        await db.opening_practice_sessions.update_one(
            {"session_id": request.session_id},
            {"$push": {"mistakes_made": mistake}}
        )
        # A wrong answer is an answer: it is what makes the coach keep the
        # student on this spot instead of reading silence as "not tried".
        if session.get("objective"):
            from services.opening_learning import record_objective_evidence

            await record_objective_evidence(
                db, user.user_id,
                session.get("canonical_opening_key") or session["opening_key"],
                session["objective"], "missed")
        
        # Generate Socratic feedback
        socratic_feedback = await generate_socratic_feedback(
            expected_san,
            user_san,
            expected_move_data["explanation"],
            board,
            session["opening_name"]
        )
        
        return {
            "valid": True,
            "correct": False,
            "fen": session["fen"],  # Return original FEN, move not made
            "feedback": socratic_feedback,
            "hint": expected_move_data["explanation"],
            "try_again": True
        }


class LessonTryRequest(BaseModel):
    fen: str
    move: str                          # what the student played, UCI
    expected: str                      # the move the lesson asks for, SAN
    known_wrong: Optional[str] = None  # the student's own measured mistake, SAN


@router.post("/openings/lesson/try")
async def judge_lesson_try(
    request: LessonTryRequest,
    user: User = Depends(get_current_user)
):
    """What a lesson says to a move it did not ask for: "found", "also_good"
    or "wrong". The lesson used to call every other move wrong, sound or not.
    """
    from services.opening_practice_evidence import (
        QUICK_DEPTH, judge_alternative, student_rating)

    try:
        board = chess.Board(request.fen)
        move = chess.Move.from_uci(request.move)
        if not board.is_valid() or move not in board.legal_moves:
            raise ValueError("illegal")
        # The client names its own mistake; it can only make its own answer
        # stricter, and only for a move that is legal here.
        known = (board.parse_san(request.known_wrong) if request.known_wrong else None)
    except ValueError:
        raise HTTPException(status_code=400, detail="Not a legal move here")
    try:
        if board.parse_san(request.expected) == move:
            return {"verdict": "found", "message": None}
    except ValueError:
        pass
    out = await judge_alternative(board, move, rating=await student_rating(db, user.user_id),
                                  known_wrong=known == move, depth=QUICK_DEPTH)
    return {"verdict": out["verdict"], "message": out["message"]}


@router.get("/openings/practice/{session_id}/hint")
async def get_practice_hint(
    session_id: str,
    user: User = Depends(get_current_user)
):
    """
    Get a hint for the current position in practice mode.
    """
    session = await db.opening_practice_sessions.find_one({
        "session_id": session_id,
        "user_id": user.user_id,
        "status": "active"
    })
    
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    # Assistance is server-owned evidence. The browser cannot later describe
    # this solve as independent after requesting a hint.
    await db.opening_practice_sessions.update_one(
        {"session_id": session_id, "user_id": user.user_id, "status": "active"},
        {"$inc": {"hints_used": 1}},
    )
    
    main_line = session["main_line"]
    current_idx = session["current_main_line_index"]
    
    if current_idx >= len(main_line):
        return {"hint": "You've completed the main line!"}
    
    expected_move = main_line[current_idx]
    
    # Provide progressively more specific hints based on number of mistakes
    mistakes_count = len([m for m in session.get("mistakes_made", []) if m.get("move_number") == current_idx])
    
    if mistakes_count == 0:
        # Generic hint
        hint = f"Think about: {expected_move['explanation'][:50]}..."
    elif mistakes_count == 1:
        # More specific hint
        move_san = expected_move["move"]
        piece = move_san[0] if move_san[0].isupper() else "Pawn"
        if piece == "N":
            piece = "Knight"
        elif piece == "B":
            piece = "Bishop"
        elif piece == "R":
            piece = "Rook"
        elif piece == "Q":
            piece = "Queen"
        elif piece == "K":
            piece = "King"
        elif piece == "O":
            piece = "Castling"
        hint = f"Consider moving your {piece}. {expected_move['explanation']}"
    else:
        # Give the answer
        hint = f"The correct move is {expected_move['move']}. {expected_move['explanation']}"
    
    return {
        "hint": hint,
        "hint_level": min(mistakes_count + 1, 3),
        "hints_used": int(session.get("hints_used") or 0) + 1,
    }


@router.post("/openings/practice/{session_id}/resign")
async def resign_practice_session(
    session_id: str,
    user: User = Depends(get_current_user)
):
    """
    End a practice session early.
    """
    result = await db.opening_practice_sessions.update_one(
        {
            "session_id": session_id,
            "user_id": user.user_id,
            "status": "active"
        },
        {"$set": {"status": "resigned"}}
    )
    
    if result.modified_count == 0:
        raise HTTPException(status_code=404, detail="Session not found or already completed")
    
    return {"message": "Practice session ended"}


async def _get_dynamic_coaching_for_practice(
    board: chess.Board,
    move_history: list,
    user_id: str,
    opening_name: str
) -> dict:
    """
    Generate dynamic coaching suggestions for practice mode.
    
    Connects the Behavioral Coaching Layer and Active Teaching Engine
    to provide personalized feedback during opening practice.
    """
    try:
        global db
        
        # 1. Try to get behavioral coaching
        behavioral_feedback = None
        try:
            from services.behavioral_coaching_layer import get_behavioral_coaching_feedback
            behavioral_feedback = await get_behavioral_coaching_feedback(
                db=db,
                user_id=user_id,
                current_position=board.fen(),
                move_history=[m.get("move", "") for m in move_history],
                context={
                    "mode": "opening_practice",
                    "opening_name": opening_name
                }
            )
        except Exception as e:
            logger.debug(f"Behavioral coaching not available: {e}")
        
        # 2. Try to get position analysis
        position_insights = None
        try:
            from services.intelligent_position_coach import analyze_position_and_suggest
            position_insights = await analyze_position_and_suggest(
                board=board,
                move_history=[m.get("move", "") for m in move_history],
                user_color="white" if len(move_history) % 2 == 0 else "black",
                user_id=user_id,
                db=db
            )
        except Exception as e:
            logger.debug(f"Position insights not available: {e}")
        
        # Build combined coaching response
        coaching = {}
        
        if behavioral_feedback and behavioral_feedback.get("feedback"):
            coaching["behavioral_tip"] = behavioral_feedback["feedback"]
            coaching["behavioral_type"] = behavioral_feedback.get("pattern_type")
        
        if position_insights:
            coaching["structure_name"] = position_insights.get("structure_name")
            coaching["game_phase"] = position_insights.get("game_phase")
            coaching["main_idea"] = position_insights.get("main_idea")
            coaching["key_characteristics"] = position_insights.get("key_characteristics", [])[:2]
        
        return coaching if coaching else None
        
    except Exception as e:
        logger.warning(f"Dynamic coaching generation failed: {e}")
        return None


async def generate_socratic_feedback(
    expected_move: str,
    played_move: str,
    explanation: str,
    board: chess.Board,
    opening_name: str
) -> Dict:
    """
    Generate Socratic feedback for an incorrect move.
    
    Instead of just saying "wrong", ask questions that guide
    the student to understand why the expected move is better.
    """
    first_clause = str(explanation or "Continue the plan").split(".")[0]
    return {
        "type": "socratic",
        "message": (
            f"You chose {played_move}. Before moving again, look at the plan "
            f"we are practising: {first_clause.lower()}. Which legal move does that now?"
        ),
        "encouragement": True
    }


# ==================== TRAP LIBRARY ENDPOINTS ====================

@router.get("/traps/statistics")
async def get_trap_statistics():
    """
    Get statistics about the trap library.
    """
    from services.trap_library import get_all_trap_statistics
    return get_all_trap_statistics()


@router.get("/traps/checkmates")
async def get_checkmate_traps():
    """
    Get all traps that end in checkmate.
    """
    from services.trap_library import get_checkmate_traps
    return {"traps": get_checkmate_traps()}


@router.get("/traps/difficulty/{difficulty}")
async def get_traps_by_difficulty_level(difficulty: str):
    """
    Get traps filtered by difficulty level.
    
    Args:
        difficulty: "beginner", "intermediate", or "advanced"
    """
    from services.trap_library import get_traps_by_difficulty
    
    if difficulty not in ["beginner", "intermediate", "advanced"]:
        raise HTTPException(status_code=400, detail="Invalid difficulty. Use: beginner, intermediate, advanced")
    
    return {"traps": get_traps_by_difficulty(difficulty)}


@router.post("/traps/suggest")
async def suggest_trap_for_position(moves: List[str]):
    """
    Check if a trap is available from the current position.
    
    Args:
        moves: List of moves played so far (SAN format)
    
    Returns:
        Trap suggestion if available, or null
    """
    from services.trap_library import get_trap_for_position
    
    trap_data = get_trap_for_position(moves)
    
    if trap_data:
        return {
            "trap_available": True,
            "trap": {
                "name": trap_data.get("name"),
                "description": trap_data.get("description"),
                "setup_remaining": trap_data.get("setup_remaining", []),
                "trap_line": trap_data.get("trap_line", []),
                "moves_until_trap": trap_data.get("moves_until_trap", 0),
                "result_type": trap_data.get("result_type"),
                "difficulty": trap_data.get("difficulty"),
                "opening_key": trap_data.get("opening_key")
            }
        }
    
    return {"trap_available": False, "trap": None}


@router.post("/traps/analyze-game")
async def analyze_game_traps(
    game_id: str,
    user: User = Depends(get_current_user)
):
    """
    Analyze a specific game for trap patterns.
    
    Returns:
    - traps_executed: Traps successfully played by the user
    - traps_fallen_into: Traps the user fell into
    - trap_opportunities_missed: Traps that could have been played
    """
    from services.trap_library import analyze_game_for_traps
    
    # Get game data
    game = await db.games.find_one({
        "game_id": game_id,
        "user_id": user.user_id
    }, {"_id": 0})
    
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    
    # Get analysis for moves
    analysis = await db.game_analyses.find_one({
        "game_id": game_id,
        "user_id": user.user_id
    }, {"_id": 0})
    
    if not analysis:
        raise HTTPException(status_code=404, detail="Game analysis not found")
    
    # Extract moves
    sf = analysis.get("stockfish_analysis", {})
    move_evaluations = sf.get("move_evaluations", [])
    game_moves = [m.get("move", "") for m in move_evaluations if m.get("move")]
    
    user_color = game.get("user_color", "white")
    
    trap_analysis = analyze_game_for_traps(game_moves, user_color)
    
    return {
        "game_id": game_id,
        "user_color": user_color,
        "opening": game.get("opening_name") or game.get("opening"),
        **trap_analysis
    }

