"""
Coach Play Routes — ALL coach/play endpoints live here.
=========================================================

Handles the "Play with Coach" feature including:
- Starting/ending sessions (start, end)
- Making moves (move, move/confirm, undo)
- Real-time feedback (messages, state, feedback, behaviors)
- Coaching (reflect, chat, evaluate, analysis)
- Opening curriculum (opening-guide, opening-assessment, pregame-intro)
- Candidate moves + position reader
- Endgame lessons
- Teaching mode

Fully extracted from server.py (April 2026).
"""

from fastapi import APIRouter, HTTPException, Depends, Body
from pydantic import BaseModel
from typing import Any, Optional, Dict, List
from datetime import datetime, timezone
import logging
import json
import os
import chess
import chess.engine

# Active Recall Integration (pedagogical Q&A enrichment)
from services.active_recall_integration import enrich_coaching_with_active_recall
from services.coach_memory import student_facing_name

logger = logging.getLogger(__name__)

async def _check_play_mode_gate(db, session_id: str, endpoint_name: str):
    """
    PLAY MODE GATE: Check if session is in play mode. If so, raise 403.
    This prevents ALL coaching from being generated/returned for play mode games.
    Call this at the START of every coaching endpoint.
    """
    session = await db.coach_sessions.find_one({"session_id": session_id})
    if not session:
        return  # Let the endpoint handle missing session

    if session.get("game_mode") == "play":
        logger.info(f"[{endpoint_name}] PLAY MODE - blocking coaching for session {session_id[:8]}")
        raise HTTPException(status_code=403, detail="Play mode - no coaching")

def _detect_opening_from_moves(moves: list, user_color: str) -> tuple:
    """Detect which curriculum opening matches these moves.

    Returns (opening_key, match_depth_plies). match_depth is how many plies the
    game followed the opening's line before diverging — a CONFIDENCE signal so
    callers can ignore a shallow match. E.g. 1.c4 then 2.e4 transposes out of the
    English at depth 2; don't label/teach 'English' off that. (Mohit 2026-06-09.)"""
    from services.opening_curriculum_engine import _load_curriculum
    curriculum = _load_curriculum()

    best_match = None
    best_depth = 0

    for key, opening in curriculum.items():
        if opening.get("color") != user_color:
            continue
        tree = opening.get("tree", {})
        if not tree:
            continue

        # Try to walk the tree with these moves
        first_key = list(tree.keys())[0]
        if not moves or moves[0] != first_key:
            continue

        # Walk as deep as possible
        depth = 1
        node = tree[first_key]
        for i in range(1, len(moves)):
            move = moves[i]
            is_user = (i % 2 == 0 and user_color == "white") or (i % 2 == 1 and user_color == "black")

            if not is_user:
                responses = node.get("responses", {})
                if move in responses:
                    node = responses[move]
                    depth += 1
                else:
                    break
            else:
                expected = node.get("next")
                if expected and move == expected:
                    depth += 1
                else:
                    break

        if depth > best_depth:
            best_depth = depth
            best_match = key

    return best_match, best_depth



# Create router for coach play endpoints
router = APIRouter(prefix="/coach/play", tags=["Coach Play"])

# Database reference - will be set by server.py
db = None

# LLM function reference - will be set by server.py
call_llm = None


# ─────────────────────────────────────────────────────────────────────────────
# SSE (Server-Sent Events) — per-session event queues for push notifications.
# Replaces the 1s polling loop on /move-feedback with real push.
# Any background worker that wants to notify the frontend calls
# `publish_session_event(session_id, {...})`.
# ─────────────────────────────────────────────────────────────────────────────
import asyncio as _asyncio
from fastapi.responses import StreamingResponse as _StreamingResponse

_session_queues: Dict[str, _asyncio.Queue] = {}
_session_queue_refcount: Dict[str, int] = {}


def _get_session_queue(session_id: str) -> _asyncio.Queue:
    q = _session_queues.get(session_id)
    if q is None:
        q = _asyncio.Queue()
        _session_queues[session_id] = q
    return q


def publish_session_event(session_id: str, event: Dict) -> None:
    """Non-blocking push. Safe to call from background tasks.
    If no subscriber is connected yet, the event still queues (bounded memory
    since we cap queue size below). Subscribers drain on connect."""
    if not session_id:
        return
    try:
        q = _get_session_queue(session_id)
        # Drop oldest if somehow runaway — keeps memory bounded without blocking.
        if q.qsize() > 200:
            try:
                q.get_nowait()
            except Exception:
                pass
        q.put_nowait(event)
    except Exception as _e:
        logger.debug(f"publish_session_event failed: {_e}")


def set_db(database):
    """Set the database reference for coach play routes"""
    global db
    db = database


def set_llm(llm_func):
    """Set the LLM function reference"""
    global call_llm
    call_llm = llm_func


# Import User model and get_current_user from auth routes
from routes.auth import User, get_current_user


# ==================== HELPER FUNCTIONS ====================

def is_common_opening_move(move_san: str) -> bool:
    """
    Check if a move is a common mainline opening move.
    We don't want to say "This is part of the Italian Game" for h6!
    """
    mainline_moves = {
        "e4", "d4", "c4", "Nf3", "g3", "e3", "d3", "c3",
        "e5", "d5", "c5", "c6", "e6", "d6",
        "Nc3", "Nc6", "Nf6",
        "Bc4", "Bb5", "Be2", "Bd3", "Bg2", "Bc5", "Bb4", "Be7", "Bf5", "Bg4",
        "O-O", "O-O-O",
        "Qd2",
    }
    
    if move_san in ["h3", "h4", "h6", "a3", "a4", "a6", "Rh3", "Ra3"]:
        return False
    
    return move_san in mainline_moves


def get_coach_move_explanation(move_san: str, fen_before: str, fen_after: str = "", move_number: int = 0) -> str:
    """
    Generate position-aware explanation for coach's move.
    Analyzes what the move actually DOES: captures, threats, development, etc.
    """
    try:
        board_before = chess.Board(fen_before)
        chess_move = board_before.parse_san(move_san)
        from_sq = chess_move.from_square
        to_sq = chess_move.to_square
        piece = board_before.piece_at(from_sq)
        captured = board_before.piece_at(to_sq)
        coach_color = piece.color if piece else chess.WHITE
        user_color = not coach_color

        if piece is None:
            return f"I played {move_san}."

        # Castling
        if board_before.is_castling(chess_move):
            side = "kingside" if board_before.is_kingside_castling(chess_move) else "queenside"
            return f"Castling {side} — king is safe, rook joins the fight."

        # Capture — explain what was taken and why
        if captured:
            cap_name = chess.piece_name(captured.piece_type)
            piece_name = chess.piece_name(piece.piece_type)
            if captured.piece_type > piece.piece_type:
                return f"Took your {cap_name} with my {piece_name} — winning material."
            elif captured.piece_type == piece.piece_type:
                return f"Traded {piece_name}s — simplifying the position."
            else:
                return f"Captured your {cap_name} on {chess.square_name(to_sq)}."

        # Make the move to check what it creates
        board_after = board_before.copy()
        board_after.push(chess_move)

        # Check
        if board_after.is_check():
            return f"{move_san} — check! Your king must respond."

        # New threats: does this move attack an undefended piece?
        new_threat = None
        for sq in chess.SQUARES:
            target = board_after.piece_at(sq)
            if target and target.color == user_color and target.piece_type != chess.KING:
                if to_sq in board_after.attacks(to_sq) or sq in board_after.attacks(to_sq):
                    # Check if newly attacked
                    attackers_after = board_after.attackers(coach_color, sq)
                    defenders = board_after.attackers(user_color, sq)
                    if to_sq in attackers_after and not defenders:
                        new_threat = (chess.piece_name(target.piece_type), chess.square_name(sq))
                        break
                    elif to_sq in attackers_after and len(defenders) < len(attackers_after):
                        target_val = {1: 1, 2: 3, 3: 3, 4: 5, 5: 9}.get(target.piece_type, 0)
                        piece_val = {1: 1, 2: 3, 3: 3, 4: 5, 5: 9}.get(piece.piece_type, 0)
                        if piece_val <= target_val:
                            new_threat = (chess.piece_name(target.piece_type), chess.square_name(sq))
                            break

        if new_threat:
            return f"{move_san} — now attacking your {new_threat[0]} on {new_threat[1]}. How will you respond?"

        # Piece-specific explanations
        if piece.piece_type == chess.PAWN:
            file = chess.square_file(to_sq)
            if file in (3, 4):
                return f"{move_san} — fighting for the center."
            elif file in (2, 5):
                return f"{move_san} — supporting central control."
            return f"{move_san} — advancing on the flank."

        if piece.piece_type == chess.KNIGHT:
            central = {chess.C3, chess.C6, chess.F3, chess.F6, chess.D4, chess.D5, chess.E4, chess.E5}
            if to_sq in central:
                return f"{move_san} — knight to an active central square."
            return f"{move_san} — repositioning the knight."

        if piece.piece_type == chess.BISHOP:
            # Count squares the bishop controls on its new diagonal
            mobility = len(list(board_after.attacks(to_sq)))
            if mobility >= 7:
                return f"{move_san} — bishop on a long diagonal, controlling {mobility} squares."
            return f"{move_san} — developing the bishop."

        if piece.piece_type == chess.ROOK:
            # Check if on an open/semi-open file
            file = chess.square_file(to_sq)
            own_pawns = any(board_after.piece_at(chess.square(file, r)) == chess.Piece(chess.PAWN, coach_color) for r in range(8))
            if not own_pawns:
                return f"{move_san} — rook on an open file. It controls the whole column."
            return f"{move_san} — activating the rook."

        if piece.piece_type == chess.QUEEN:
            return f"{move_san} — the queen enters play."

        return f"{move_san}."

    except Exception as e:
        logger.warning(f"Error generating coach move explanation: {e}")
        return f"I played {move_san}."


def get_teaching_explanation(move_san: str, fen_before: str, fen_after: str, move_number: int) -> str:
    """
    Generate TEACHING-FOCUSED explanation for coach's move.
    """
    try:
        board_before = chess.Board(fen_before)
        chess_move = board_before.parse_san(move_san)
        from_sq = chess_move.from_square
        to_sq = chess_move.to_square
        piece = board_before.piece_at(from_sq)
        
        if piece is None:
            return f"See this {move_san}? Think about what it's preparing."
        
        if piece.piece_type == chess.PAWN:
            file = chess.square_file(to_sq)
            rank = chess.square_rank(to_sq)
            
            if file in [3, 4]:
                return f"Watch this {move_san} - fighting for the center. What squares does this pawn control now?"
            elif file in [2, 5]:
                return f"This {move_san} supports the center. Can you see how it helps control d4/e4?"
            elif rank in [2, 5]:
                return f"This {move_san} is a useful waiting move. What do you think it prevents?"
            else:
                return f"See this pawn move {move_san}? Every pawn move changes the structure permanently."
        
        if board_before.is_castling(chess_move):
            if board_before.is_kingside_castling(chess_move):
                return "Castling kingside! The king is now safe, and the rook is ready to join the fight. Have you castled yet?"
            else:
                return "Castling queenside! This is aggressive - the rook immediately eyes the center. Be ready for action!"
        
        if piece.piece_type == chess.KNIGHT:
            central_squares = [chess.D4, chess.D5, chess.E4, chess.E5, chess.C4, chess.C5, chess.F4, chess.F5]
            development_squares = [chess.F3, chess.C3, chess.F6, chess.C6]
            
            if to_sq in central_squares:
                return f"Look at this knight on {chess.square_name(to_sq)}! From the center, a knight controls up to 8 squares. What does it threaten?"
            elif to_sq in development_squares:
                return f"Knight to {chess.square_name(to_sq)} - this is a natural developing move. Notice it's heading toward the center?"
            else:
                return f"Watch this knight maneuver to {chess.square_name(to_sq)}. Knights need good outposts - squares where they can't be chased away."
        
        if piece.piece_type == chess.BISHOP:
            if to_sq in [chess.G2, chess.B2, chess.G7, chess.B7]:
                return "Fianchetto! The bishop on this diagonal is a long-range sniper. See how it controls the whole diagonal?"
            elif to_sq in [chess.C4, chess.F4, chess.C5, chess.F5]:
                return "Active bishop! It's pointing right at your position. What targets can you see?"
            else:
                return "Developing the bishop. Bishops are strongest on long, open diagonals."
        
        if piece.piece_type == chess.QUEEN:
            if move_number <= 5:
                return "Early queen move! Usually risky - can you think of ways to attack it and gain time?"
            else:
                return "The queen joins the attack. This is the most powerful piece - watch where it points!"
        
        if piece.piece_type == chess.ROOK:
            file = chess.square_file(to_sq)
            if file in [3, 4]:
                return "Rook to the center! Rooks love open files. Is there an open file for your rook too?"
            else:
                return "The rook is repositioning. Rooks are most powerful on open files and the 7th rank."
        
        return f"See this {move_san}? Think about what it accomplishes. What's the idea?"
        
    except Exception as e:
        logger.warning(f"Error generating teaching explanation: {e}")
        return f"Watch this move - {move_san}. What do you think it's preparing?"


def classify_move(eval_before: float, eval_after: float, user_color: str) -> str:
    """Classify a move with winning-/losing-position grace.

    eval_before / eval_after are in pawns from white's perspective.
    cp_loss is computed from the moving player's POV.

    Mirrors stockfish_service.classify_move logic: in a position that
    was already completely winning (or losing), don't tag as
    blunder/mistake just for dropping cp — the player is still in
    the same practical state. This is what kept 41%-accuracy bug
    showing up on games Chess.com rated 85%.
    """
    if user_color == "white":
        cp_loss = (eval_before - eval_after) * 100
        eval_before_player = eval_before * 100
    else:
        cp_loss = (eval_after - eval_before) * 100
        eval_before_player = -eval_before * 100

    if cp_loss <= 0:
        return "good"

    eval_after_player = eval_before_player - cp_loss

    # Already completely winning AND still winning — worst case "inaccuracy"
    if eval_before_player >= 500 and eval_after_player >= 300:
        if cp_loss >= 150:
            return "inaccuracy"
        return "good"

    # Already losing badly AND still losing — don't pile on
    if eval_before_player <= -500 and eval_after_player <= -300:
        if cp_loss >= 200:
            return "inaccuracy"
        return "good"

    # Standard thresholds
    if cp_loss >= 300:
        return "blunder"
    elif cp_loss >= 100:
        return "mistake"
    elif cp_loss >= 50:
        return "inaccuracy"
    else:
        return "good"


def decision_grades_played_move(item, move_index: int, played_uci: str) -> bool:
    """Does this `coaching_decisions` row grade the move the student PLAYED?

    `/evaluate-pending` pushes one row per (move_index, uci) -- its
    `move_key`. A student who picks a piece up, sees the evaluation and puts
    it back leaves a row at the same index for a move they never played.
    Matching on move_index alone took the LAST row at that index, so the end
    screen could report a move the student only considered: a clean played
    move reading as an inaccuracy because the candidate beside it was one
    (report_2026-12-14, "Retest after releases 96-98", game 90c6f085 -- 6.f4
    and 7.Nf3 were both the engine's top move and both cards were clean, yet
    the screen counted them as inaccuracies losing 0.3 and 0.2 pawns).

    Two cases still match on the index alone, because there is nothing to
    compare and leaving the move ungraded is the worse answer: a row written
    before `move_key` existed, and a stored move that carries no `uci`.
    """
    if not isinstance(item, dict):
        return False
    if item.get("move_index") != move_index:
        return False
    if not played_uci:
        return True
    key = str(item.get("move_key") or "")
    if ":" not in key:
        return True
    return key.rsplit(":", 1)[1].lower() == played_uci.lower()


def coaching_rating_of(session_doc) -> int:
    """The one number that grades this student's moves and sets the register.

    Resolved once at session start by services.rating_resolver.resolve_
    coaching_rating (median of the last three games on one platform) and
    stored on the session, so every surface reads the same figure. A tester's
    end screen said "your 1200" beside "usual level 1407" while Home said
    1321: three places, three answers (report_2026-12-14).

    NOT session_doc["user_rating"]. That is the OPPONENT's strength, which
    move_quality_rating may lower from recent play. The two were split on
    purpose -- a 1490-rapid player whose strength resolved to 984 was being
    addressed as a beginner, because the beginner register is gated on the
    rating being under 1000. Strength may be re-estimated; register may not.

    Falls back to user_rating for sessions started before the register was
    stored, then to 1200.
    """
    session_doc = session_doc or {}
    for key in ("coaching_rating", "user_rating"):
        try:
            value = int(session_doc.get(key) or 0)
        except (TypeError, ValueError):
            continue
        if value > 0:
            return value
    return 1200


def card_grade_row(session_doc, move_index: int, played_uci: str):
    """The `coaching_decisions` row the student's card was graded from.

    The unified decision first -- it is the one the card was written from.
    Failing that, ANY decision that graded this move with a valid search,
    including the background fallback. Rows hold White's view of the score;
    the grade (`move_quality`) and the loss (`cp_loss`) are the student's.
    None when no search graded this move.

    One reader for the end screen (via `_unified_coach_turn`, which copies the
    row onto `move_history`) and for the board badge
    (/v5/interactive-feedback), so the two cannot pick different rows.
    """
    decisions = (session_doc or {}).get("coaching_decisions") or []

    def _is_this_move(item) -> bool:
        return decision_grades_played_move(item, move_index, played_uci)

    return next(
        (
            item
            for item in reversed(decisions)
            if item.get("source") == "pwc_unified_v1"
            and _is_this_move(item)
            and item.get("eval_valid")
        ),
        None,
    ) or next(
        (
            item
            for item in reversed(decisions)
            if _is_this_move(item)
            and item.get("eval_valid")
            and item.get("move_quality")
        ),
        None,
    )


# ==================== MODELS ====================

class CoachPlayStartRequest(BaseModel):
    user_color: str = "white"
    time_control: str = "15+10"
    starting_fen: Optional[str] = None
    practice_mode: bool = False
    source_game_id: Optional[str] = None


class CoachPlayMoveRequest(BaseModel):
    session_id: str
    move: str
    thinking_time_ms: Optional[int] = None


class CoachPlayReflectRequest(BaseModel):
    session_id: str
    move_number: int
    user_reasoning: str


class CoachPlayChatRequest(BaseModel):
    session_id: str
    message: str


class CoachPlayFeedbackRequest(BaseModel):
    session_id: str
    move_number: int
    feedback_type: str  # helpful, not_helpful, wrong
    comment: Optional[str] = ""


# ==================== PLACEHOLDER ENDPOINTS ====================
# These are placeholders - the actual implementations are still in server.py
# They will be migrated in subsequent refactoring phases

# NOTE: The following endpoints are currently handled in server.py:
# - POST /coach/play/start
# - POST /coach/play/move  
# - GET /coach/play/messages/{session_id}
# - POST /coach/play/reflect
# - POST /coach/play/chat
# - POST /coach/play/evaluate
# - POST /coach/play/move/confirm
# - GET /coach/play/state/{session_id}
# - GET /coach/play/feedback/{session_id}
# - POST /coach/play/end
# - POST /coach/play/analysis
# - GET /coach/play/active
# - GET /coach/play/history
# - GET /coach/play/identity
# - GET /coach/play/cpr/history
# - GET /coach/play/behaviors/{session_id}
# - POST /coach/play/feedback
# - POST /coach/play/endgame/start
# - POST /coach/play/endgame/move
# - GET /coach/play/opening-plan
# - POST /coach/play/teaching/start
# - POST /coach/play/teaching/move
# - POST /coach/play/teaching/exit
# - POST /coach/play/teaching/skip


@router.get("/export/{session_id}")
async def export_coach_session_bundle(
    session_id: str,
    user: User = Depends(get_current_user),
):
    """
    Export the full debug bundle for a Play with Coach session as one
    JSON document. Designed for Mohit + Parth (and any is_reviewer
    user) to snapshot a complete coaching game and share it for
    offline debugging.

    Bundle contents:
      _export    : exported_at, session_id, exported_by, schema version
      session    : the full coach_sessions doc (move_history is the
                   main payload — every move by both sides with
                   fen_before/fen_after, eval_before/after, best_move,
                   is_best_move, evaluation, time_spent, timestamp)
      messages   : every coach_messages record for this session
                   (message text, quality, teaching_type, trigger),
                   sorted by created_at
      postgame   : the postgame_analyses doc if generated (accuracy,
                   blunders, habits_improved/weak, performance_rating)

    Access:
      - Session owner: always allowed.
      - Reviewers (is_reviewer / role=super_admin): allowed across all
        users' sessions.
      - Anyone else: 403.

    Mirror of /api/lab/export/{game_id} but for the live PvC surface
    instead of imported games. Built after Mohit's 2026-05-19 request
    to debug a game-in-progress end-state.
    """
    global db

    session = await db.coach_sessions.find_one(
        {"session_id": session_id}, {"_id": 0}
    )
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    is_reviewer = (
        getattr(user, "is_reviewer", False)
        or getattr(user, "role", None) == "super_admin"
    )
    if session.get("user_id") != user.user_id and not is_reviewer:
        raise HTTPException(status_code=403, detail="Not your session")
    if not is_reviewer:
        from coach_play.coach_game_session import public_session_document

        session = public_session_document(session)

    # Coach messages — chronological so a debugger reading the bundle
    # can pair each message with the move it commented on.
    msg_cursor = db.coach_messages.find(
        {"session_id": session_id}, {"_id": 0}
    ).sort("created_at", 1)
    messages = await msg_cursor.to_list(length=2000)

    # Postgame analysis — present only if game ended and analyzer ran.
    postgame = await db.postgame_analyses.find_one(
        {"session_id": session_id}, {"_id": 0}
    )

    return {
        "_export": {
            "exported_at": datetime.now(timezone.utc).isoformat(),
            "exported_by": {
                "user_id": user.user_id,
                "email": getattr(user, "email", None),
                "is_reviewer": is_reviewer,
            },
            "session_id": session_id,
            "bundle_schema_version": 1,
            "surface": "play_with_coach",
        },
        "session": session,
        "messages": messages,
        "postgame": postgame,
    }


@router.get("/stats")
async def get_coach_play_stats(user: User = Depends(get_current_user)):
    """
    Get statistics about user's coach play sessions.
    
    This is a new endpoint added as part of the refactoring.
    """
    global db
    
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    
    # Get session count
    total_sessions = await db.coach_sessions.count_documents({
        "user_id": user.user_id
    })
    
    # Get completed sessions
    completed_sessions = await db.coach_sessions.count_documents({
        "user_id": user.user_id,
        "status": "completed"
    })
    
    # Get recent sessions
    recent_sessions = await db.coach_sessions.find({
        "user_id": user.user_id
    }).sort("created_at", -1).limit(5).to_list(5)
    
    # Calculate stats
    wins = 0
    losses = 0
    draws = 0
    
    for session in recent_sessions:
        result = session.get("result")
        if result == "win":
            wins += 1
        elif result == "loss":
            losses += 1
        elif result == "draw":
            draws += 1
    
    return {
        "total_sessions": total_sessions,
        "completed_sessions": completed_sessions,
        "recent_results": {
            "wins": wins,
            "losses": losses,
            "draws": draws
        },
        "recent_sessions": [
            {
                "session_id": s.get("session_id"),
                "created_at": s.get("created_at"),
                "user_color": s.get("user_color"),
                "result": s.get("result"),
                "status": s.get("status")
            }
            for s in recent_sessions
        ]
    }


def _unified_coaching(session_doc):
    """The coach for this game. Games started on the second page
    (/play-with-coach-2) have their own; every other game keeps today's."""
    if session_doc.get("pwc2"):
        from services import unified_pwc_coaching_2

        return unified_pwc_coaching_2
    from services import unified_pwc_coaching

    return unified_pwc_coaching


@router.get("/active")
async def get_active_coach_sessions(
    pwc2: bool = False,
    user: User = Depends(get_current_user)
):
    """
    Get user's active Play With Coach sessions.
    
    Returns list of active sessions (usually just one).
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    
    sessions = await db.coach_sessions.find(
        {"user_id": user.user_id, "status": "active",
         # Each page picks up only a game of its own.
         "pwc2": True if pwc2 else {"$ne": True}},
        {"_id": 0}
    ).sort("created_at", -1).limit(5).to_list(5)
    from coach_play.coach_game_session import public_session_document
    sessions = [public_session_document(session) for session in sessions]
    
    return {
        "active_sessions": sessions,
        "count": len(sessions)
    }


@router.get("/experience")
async def get_coach_play_experience(
    user: User = Depends(get_current_user),
):
    """Return setup capability before the player commits to a session."""
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")

    from services.pwc_experience import build_experience_config

    return await build_experience_config(db, user.user_id)


async def _review_of_this_game(user_id: str, session_id: str) -> Optional[str]:
    """Where this student's coach game is reviewed, or None while it is not
    there yet.

    The row is written when the game finishes (`coach_session_id` on `games`),
    so this asks rather than assumes: a link to a review that does not exist
    is worse than no link (ad, 10 Dec). Keyed on the student as well as the
    session, so it can only ever find his own game (ad, 10 Dec).
    """
    if db is None or not session_id or not user_id:
        return None
    try:
        game = await db.games.find_one(
            {"user_id": user_id, "coach_session_id": session_id},
            {"_id": 0, "game_id": 1})
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("coach_play: no review for %s (%s)", session_id, str(exc)[:160])
        return None
    return f"/game/{game['game_id']}" if game and game.get("game_id") else None


async def _review_once_written(user_id: str, session: Dict) -> Optional[str]:
    """The link to the game that has just ended, waiting a moment for its row.

    On the second page the last words no longer wait for the game to be gone
    through, so they can be asked for before the row is there. It is written
    within a few tenths of a second; a game too short to be kept has none.
    """
    if len(session.get("move_history") or []) < 4:
        return None
    for _ in range(10):
        href = await _review_of_this_game(user_id, session.get("session_id"))
        if href:
            return href
        await _asyncio.sleep(0.1)
    return None


@router.get("/welcome")
async def get_coach_welcome(user: User = Depends(get_current_user)):
    """What the coach says on the second page before a game; often nothing."""
    from routes.page_two import require_play_two

    await require_play_two(user)
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")

    from services.pwc2_welcome import last_finished_game, welcome_words

    return {"words": welcome_words(await last_finished_game(db, user.user_id))}


@router.get("/history")
async def get_coach_play_history(
    user: User = Depends(get_current_user),
    limit: int = 10
):
    """
    Get user's Play With Coach history.
    
    Returns completed and resigned sessions.
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    
    sessions = await db.coach_sessions.find(
        {
            "user_id": user.user_id,
            "status": {"$in": ["completed", "resigned", "abandoned"]}
        },
        {"_id": 0}
    ).sort("created_at", -1).limit(limit).to_list(limit)
    from coach_play.coach_game_session import public_session_document
    sessions = [public_session_document(session) for session in sessions]
    
    # Add summary stats
    wins = sum(1 for s in sessions if s.get("result") == "win")
    losses = sum(1 for s in sessions if s.get("result") == "loss")
    draws = sum(1 for s in sessions if s.get("result") == "draw")
    
    return {
        "sessions": sessions,
        "stats": {
            "total": len(sessions),
            "wins": wins,
            "losses": losses,
            "draws": draws
        }
    }


@router.get("/identity")
async def get_player_identity(
    user: User = Depends(get_current_user)
):
    """
    Get user's cognitive identity profile (Step 5).
    
    Identity is built from behavioral patterns across multiple sessions.
    Requires minimum 3 sessions for meaningful identity.
    
    Returns:
    - identity_label: e.g., "The Calculator", "The Warrior"
    - identity_description: Narrative description
    - trait_snapshot: Current trait values
    - confidence: How confident we are (0-1)
    - narrative_timeline: Recent session narratives
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    
    identity = await db.player_identity.find_one(
        {"user_id": user.user_id},
        {"_id": 0}
    )

    # ONE gate, and it is not a game count.
    #
    # The setup screen told the student "I remember your games. You tend to
    # play like the improviser." Measured in prod 2026-12-08: all 33 stored
    # identities say "The Improviser" and 0 of 33 have traits that satisfy
    # that label's own ranges. The old matcher returned the best-SCORING
    # label rather than a qualifying one, and a player with every trait at
    # zero scores highest on Improviser. So the sentence rested on nothing.
    #
    # The first version of this gate also required 3 sessions. That has been
    # removed: a minimum game count is exactly what the no-scientific-drift
    # directive forbids, and it was answering the wrong question. A coach who
    # has watched one game and seen a student attack at every opportunity may
    # say so, tentatively. A coach who has seen nothing may not invent it.
    # What matters is whether the reading is supported by what was observed,
    # not how many games it took -- so the only check is whether the label
    # holds up against the traits behind it.
    from coach_play.identity_engine import label_is_supported

    if identity and not label_is_supported(identity.get("identity_label"),
                                           identity.get("trait_snapshot")):
        identity = None

    if not identity:
        return {
            "has_identity": False,
            "message": "Play a game with me and I'll start to see how you play.",
        }

    return {
        "has_identity": True,
        "identity": identity
    }


# ==================== OBJECTIVE -> PRACTICE ====================
# docs/objective_practice_connection_scope.md. The objective and the board
# have existed side by side without touching: 0 of 516 coach sessions ever
# started from a position other than the opening, so "Today's goal" was a
# sentence beside a board that knew nothing about it. These two endpoints are
# the join -- one read that names a position from the student's own games for
# the objective they are on, and one write that records what they did with it.


class PracticeAttemptRequest(BaseModel):
    position_id: str
    fen: str
    objective_key: str
    move: str
    # What the student was shown before they moved. The read endpoint returns
    # the recall line and the question; a surface that also revealed the piece
    # or the winning move sends hint_shown so the attempt is not read later as
    # an unaided one.
    assistance: Optional[str] = None
    seconds: Optional[float] = None
    session_id: Optional[str] = None
    target_moves: Optional[List[str]] = None


@router.get("/practice-suggestion")
async def get_practice_suggestion(user: User = Depends(get_current_user)):
    """One position from this student's own games for their current objective.

    Answers `has_practice: false` with a reason rather than inventing a
    position. Two of the four stored objectives have no board source at all
    (measured 2026-12-08: king_safety 0 of 6 users have a position any
    shipped detector proves, and time_management is not a board objective),
    so a surface must be able to show the goal with no practice card.
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")

    # Restricted pilot. Gated HERE rather than in the client, which reads this
    # once on the setup screen for every account: without this, every player
    # who opened Play with Coach ran a practice-position search and could be
    # offered a card, which is a change to an ordinary game belonging to
    # somebody who is not in the pilot.
    if not await _pilot_is_open_for(user.user_id):
        return {"has_practice": False, "reason": "not_in_pilot", "strengths": []}

    from services.objective_practice import (
        coaching_carry, practice_hint, practice_history, recent_strengths,
        select_practice_situation,
    )

    situation = await select_practice_situation(db, user.user_id)

    # Appreciation travels with the offer whether or not there is a position
    # to practise: a student whose objective has no board source should still
    # hear what they do well.
    situation["strengths"] = await recent_strengths(db, user.user_id)

    if not situation.get("has_practice"):
        return situation

    # What the coach does differently because of how the last ones went.
    history = await practice_history(db, user.user_id,
                                     situation.get("topic_key"))
    carry = coaching_carry(history)
    situation["carry"] = carry
    situation["attempts_so_far"] = history.get("attempts")
    # The hint is only sent when the coach has decided to offer it. Sending
    # it always and hiding it in the client would mean an attempt recorded as
    # unaided could have been assisted.
    situation["hint"] = practice_hint(situation) if carry.get("offer_hint") else ""
    return situation


@router.post("/practice-attempt")
async def record_practice_attempt(
    request: PracticeAttemptRequest,
    user: User = Depends(get_current_user),
):
    """Grade one practice move against the objective and record the attempt.

    piece_safety is graded by its prover, with no engine. missed_tactic spends
    one engine search here, and deliberately: the request carries the move list
    the client was served, and a client is not the authority on what counts as
    a right answer. The same `endorse_target` the selection ran re-establishes
    from the position itself which nominated move is worth asking for and which
    OTHER moves the engine rates alongside its best -- so a student who finds a
    different good move is told they found one instead of being marked wrong.

    The record goes to `training_solve_attempts`, the store that already holds
    attempts in a resolvable `game_<id>_m<n>` form, carrying the five things
    the directive asks be preserved: the exact starting position, the
    objective, the source reference, the move actually played, and whether
    help was given.
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")

    # Restricted pilot: nobody outside it writes a practice attempt, even by
    # calling this directly.
    if not await _pilot_is_open_for(user.user_id):
        raise HTTPException(status_code=404, detail="Not available.")

    from services.objective_practice import (
        ASSIST_HINT, ASSIST_NONE, attempt_record, endorse_target,
        grade_attempt, practice_objective_for,
    )

    if practice_objective_for(request.objective_key) is None:
        raise HTTPException(
            status_code=400,
            detail=f"No practice objective is defined for {request.objective_key!r}.",
        )

    targets = list(request.target_moves or [])
    accepted: list = []
    ranking: list = []
    if request.objective_key == "missed_tactic" and targets:
        verdict = await _asyncio.to_thread(endorse_target, request.fen, targets)
        if verdict["status"] == "endorsed":
            targets = [e["uci"] for e in verdict["endorsed"]]
            accepted = verdict["accepted"]
            # What the engine scored, so the grader can tell a measured-worse
            # move from one it never looked at. Same search, no second cost.
            ranking = verdict["ranking"]
        elif verdict["status"] == "rejected":
            # The position was only served after an endorsement passed, so a
            # rejection here means the client sent a move list this position
            # does not support. Grade on nothing rather than on its word.
            logger.warning("practice-attempt: engine rejects the claimed "
                           "targets %s (%s)", targets, verdict["detail"][:160])
            targets = []
        else:
            # No engine. Keep the move list the selection already endorsed
            # rather than refusing to grade a student who has just answered.
            logger.warning("practice-attempt: no engine verdict (%s)",
                           verdict["detail"][:160])

    situation = {
        "topic_key": request.objective_key,
        "fen": request.fen,
        "position_id": request.position_id,
        "target_moves": targets,
        "accepted_moves": accepted,
        "ranking": ranking,
        "source": {},
    }
    graded = grade_attempt(situation, request.move)

    assistance = ASSIST_HINT if request.assistance == ASSIST_HINT else ASSIST_NONE
    record = attempt_record(
        user.user_id, situation, request.move, graded,
        assistance=assistance, seconds=request.seconds,
        session_id=request.session_id,
    )
    # The reference the read endpoint built already resolves to a game and a
    # move; split it back out so the row carries them as fields too.
    ref = str(request.position_id or "")
    if ref.startswith("game_") and "_m" in ref:
        body, _, number = ref.rpartition("_m")
        record["source_game_id"] = body[len("game_"):] or None
        try:
            record["source_move_number"] = int(number)
        except ValueError:
            record["source_move_number"] = None

    try:
        await db.training_solve_attempts.insert_one(dict(record))
    except Exception as exc:
        logger.warning("practice-attempt: could not record (%s)", str(exc)[:160])

    return {
        "verdict": graded.get("verdict"),
        "coaching": graded.get("coaching"),
        "objective_key": request.objective_key,
        "position_id": request.position_id,
        "assistance": assistance,
    }


# ============================================================================
# CLOCK PRACTICE (FOUNDATION/m9/9H_teach_the_clock_scope.md)
# Positions from his own games, played here from starting_fen with a short
# clock. Right = a move that keeps the result, made in time.
# ============================================================================

def _clock_engine():
    from config import STOCKFISH_PATH
    eng = chess.engine.SimpleEngine.popen_uci(STOCKFISH_PATH)
    eng.configure({"Threads": 1, "Hash": 64})
    return eng


_clock_refreshing: set = set()


async def _clock_refresh(user_id: str) -> None:
    from services.clock_practice import refresh
    try:
        await refresh(db, user_id, _clock_engine)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("clock practice: refresh failed (%s)", str(exc)[:160])
    finally:
        _clock_refreshing.discard(user_id)


@router.get("/clock-practice/review-line/{game_id}")
async def clock_practice_review_line(game_id: str, user: User = Depends(get_current_user)):
    """Game Review's clock line for one of his games (9H scope item 5): the
    watch's verdict on this game, at the habit's move, or {"line": None}."""
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    from services.clock_practice import review_line_for
    try:
        line = await review_line_for(db, user.user_id, game_id)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("clock review line failed for %s: %s", game_id, str(exc)[:160])
        line = None
    # One plain clock fact per big mistake, attached at that move
    # (SCOPE_STEP2.md). Added ALONGSIDE "line", never in place of it: the
    # review reads `.line` today and the game-level sentence keeps its place.
    # Its own try/except, so a fault here can never cost the student the line
    # that already works.
    try:
        from services.move_time_fact import facts_for_game
        move_facts = await facts_for_game(db, user.user_id, game_id)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("move time facts failed for %s: %s", game_id, str(exc)[:160])
        move_facts = []
    return {"game_id": game_id, "line": line, "move_time_facts": move_facts}


@router.get("/clock-practice")
async def clock_practice_positions(user: User = Depends(get_current_user)):
    """Up to five positions from his own games, read from the coach memory
    (picked after each analysed game), so the tap is instant. Games not
    looked at yet are read in the background; `preparing` says so."""
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    from services.clock_practice import DRILL_SIZE, END_LINES, has_unread, kept, to_serve
    doc = await kept(db, user.user_id)
    positions = to_serve(doc)
    preparing = user.user_id in _clock_refreshing
    if len(positions) < DRILL_SIZE and not preparing:
        # Claimed before the next await, so two requests arriving together
        # (the page mounts twice) start one engine job, not two.
        _clock_refreshing.add(user.user_id)
        if await has_unread(db, user.user_id, doc):
            _asyncio.create_task(_clock_refresh(user.user_id))
            preparing = True
        else:
            _clock_refreshing.discard(user.user_id)
    return {"positions": positions, "preparing": preparing, "end_lines": END_LINES}


class ClockAttemptRequest(BaseModel):
    position_id: str
    fen: str
    move: str
    seconds: Optional[float] = None
    session_id: Optional[str] = None


def _clock_grade_sync(fen: str, uci: str):
    from services.clock_practice import keeps_result
    eng = _clock_engine()
    try:
        return keeps_result(fen, uci, eng)
    finally:
        eng.quit()


@router.post("/clock-practice/attempt")
async def clock_practice_attempt(request: ClockAttemptRequest,
                                 user: User = Depends(get_current_user)):
    """Grade one clock-practice move: safe (the engine says it keeps the
    result) and fast (made within the position's time). One plain line back,
    and the try goes into the coach memory on time_management."""
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    from services.clock_practice import LINES, MOVE_SECONDS, as_uci, mark_tried, record_try, verdict
    try:
        uci = as_uci(request.fen, request.move)
    except ValueError:
        uci = None
    if not uci:
        raise HTTPException(status_code=400, detail="Not a legal move in that position.")
    safe = await _asyncio.to_thread(_clock_grade_sync, request.fen, uci)
    if safe is None:
        # No engine answer: say nothing rather than guess at "safe".
        return {"verdict": None, "coaching": None}
    code = verdict(safe, request.seconds, MOVE_SECONDS)
    await record_try(db, user.user_id, request.session_id, code)
    await mark_tried(db, user.user_id, request.position_id)
    return {"verdict": "met" if code == "safe_fast" else "not_met", "code": code,
            "coaching": LINES[code], "position_id": request.position_id}


@router.get("/cpr/history")
async def get_cpr_history(
    user: User = Depends(get_current_user),
    limit: int = 10
):
    """
    Get user's CPR (Cognitive Performance Rating) history.
    
    Returns CPR scores from recent sessions.
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    
    sessions = await db.coach_sessions.find(
        {
            "user_id": user.user_id,
            "cpr_after": {"$exists": True, "$ne": None}
        },
        {"_id": 0, "session_id": 1, "cpr_after": 1, "created_at": 1, "result": 1}
    ).sort("created_at", -1).limit(limit).to_list(limit)
    
    cpr_scores = [s.get("cpr_after") for s in sessions if s.get("cpr_after")]
    
    return {
        "history": sessions,
        "average_cpr": sum(cpr_scores) / len(cpr_scores) if cpr_scores else None,
        "sessions_count": len(sessions)
    }


@router.get("/behaviors/{session_id}")
async def get_session_behaviors(
    session_id: str,
    user: User = Depends(get_current_user)
):
    """
    Get behavioral events from a specific session.
    
    Returns detailed behavior analysis for review.
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    
    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")
    
    behavior_events = session_doc.get("behavior_events", [])
    
    # Categorize events
    positive = [e for e in behavior_events if e.get("behavior_type") in [
        "calculated_sacrifice", "positional_patience", "tactical_alertness",
        "threat_addressed", "accurate_under_pressure"
    ]]
    negative = [e for e in behavior_events if e.get("behavior_type") in [
        "impulse_move", "threat_ignored", "panic_defense",
        "rapid_streak", "time_pressure_mistake", "repeated_mistake"
    ]]
    
    return {
        "session_id": session_id,
        "total_events": len(behavior_events),
        "positive_behaviors": len(positive),
        "negative_behaviors": len(negative),
        "events": behavior_events,
        "summary": {
            "positive": positive,
            "negative": negative
        }
    }


@router.post("/feedback")
async def submit_coach_feedback(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """
    Submit feedback on a coach message (for beta users).
    
    Body:
    - session_id: The game session ID
    - message_id: The coach message ID
    - feedback_type: "confusing" | "wrong" | "obvious" | "not_relevant" | "other"
    - comment: Optional user comment
    
    Returns:
    - success: True if feedback was recorded
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    
    session_id = request.get("session_id")
    message_id = request.get("message_id")
    feedback_type = request.get("feedback_type", "other")
    comment = request.get("comment", "")
    
    if not session_id:
        raise HTTPException(status_code=400, detail="session_id is required")
    if not message_id:
        raise HTTPException(status_code=400, detail="message_id is required")
    
    # Validate feedback_type
    valid_types = ["confusing", "wrong", "obvious", "not_relevant", "helpful", "other"]
    if feedback_type not in valid_types:
        feedback_type = "other"
    
    # Get session to verify ownership and get context
    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")
    
    # Get the message for context
    message_doc = await db.coach_messages.find_one({"_id": message_id})
    message_context = {}
    if message_doc:
        message_context = {
            "message": message_doc.get("message", ""),
            "trigger": message_doc.get("trigger", ""),
            "move": message_doc.get("move", ""),
            "rule_id": message_doc.get("rule_id", ""),
            "is_wisdom_based": message_doc.get("is_wisdom_based", False),
        }
    
    # Store feedback
    await db.coach_feedback.insert_one({
        "user_id": user.user_id,
        "session_id": session_id,
        "message_id": message_id,
        "feedback_type": feedback_type,
        "comment": comment,
        "current_fen": session_doc.get("current_fen", ""),
        "message_context": message_context,
        "user_rating": session_doc.get("user_rating", 1200),
        "created_at": datetime.now(timezone.utc),
    })
    
    logger.info(f"Coach feedback recorded: type={feedback_type}, session={session_id}, message={message_id}")
    
    return {
        "success": True,
        "message": "Thank you for your feedback! It helps us improve the coach."
    }



COACH_MOVING_TEXT = "Your coach is still choosing a move. One moment."


async def _coach_is_moving_answer(session_doc: Dict[str, Any], move: str):
    """The answer to a student move sent while the coach still owes its reply.

    Tester, 2026-12-14, game 40f8b01f: a deploy killed the reply to 6.c3. The page
    gave up waiting after a minute and said "Your turn", and every move after that
    hit a board where Black was to move: IllegalMoveError, a 500, the move "ignored"
    -- and nothing restarted the coach, because only GET /state did that. Now the
    move routes restart it too and say the coach is moving (409, `coach_moving`), so
    the page goes back to waiting instead of the game dying. The student's move
    that the coach owes a reply to is already stored and is the one answered.

    None when the coach owes nothing: the move goes on as before.
    """
    from fastapi.responses import JSONResponse
    from services import coach_turn_recovery as recovery

    reason = recovery.coach_owes_a_move(session_doc)
    if not reason or reason.startswith("not resumable"):
        return None
    await _resume_the_coachs_turn_if_owed(session_doc)
    history = session_doc.get("move_history") or []
    last = history[-1] if history else {}
    return JSONResponse(status_code=409, content={
        "detail": COACH_MOVING_TEXT,
        "coach_moving": True,
        "awaiting_coach": True,
        # A resend of the move already stored is not lost: it is the move the
        # coach is answering.
        "user_move_recorded": (last or {}).get("move") == move,
        "current_fen": session_doc.get("current_fen"),
    })


async def _resume_the_coachs_turn_if_owed(session_doc: Dict[str, Any]) -> bool:
    """Re-queue the coach's reply when a restart lost the task that owed it.

    The reply runs as `asyncio.create_task(_process_move_and_respond(...))`,
    so a deploy mid-game kills it and `coach_move_pending` stays True with
    nothing left to clear it — the tester lost 2 of 4 games that way on
    2026-12-14. Safe to call on any read: `services.coach_turn_recovery`
    decides from the stored POSITION (not the flag alone) whether the coach
    really is to move, holds off for RESUME_AFTER_S so a running task is not
    duplicated, and the move itself still lands through
    _append_move_atomically's expected_history_length check, which no
    duplicate can pass twice.

    Returns True when a resume was queued. Never raises.
    """
    try:
        from services import coach_turn_recovery as recovery

        if not recovery.resume_is_due(session_doc):
            return False
        kwargs = recovery.resume_arguments(session_doc)
        if not kwargs:
            return False

        session_id = kwargs["session_id"]
        recovery.mark_resuming(session_id)

        async def _run():
            try:
                await _process_move_and_respond(**kwargs)
            except Exception as exc:
                logger.error(f"[RESUME] coach reply failed for {session_id}: {exc}")
            finally:
                recovery.clear_resuming(session_id)

        logger.info(
            "[RESUME] re-queuing the coach's reply for %s after %s",
            session_id[:8], kwargs["user_move"],
        )
        # _asyncio: the module-level alias. A bare `asyncio` is not bound at
        # module scope here (only inside functions that import it locally).
        _asyncio.create_task(_run())
        return True
    except Exception as exc:
        logger.info(f"[RESUME] check failed (non-critical): {exc}")
        return False


@router.get("/state/{session_id}")
async def get_coach_play_state(
    session_id: str,
    user: User = Depends(get_current_user)
):
    """
    Get current state of a Play With Coach session.
    
    Returns:
    - session: Full session state
    - current_fen: Current board position
    - is_player_turn: Whether it's the player's turn
    - legal_moves: List of legal moves in SAN notation
    - move_count: Number of moves played
    - game_over: Whether the game has ended
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    
    from coach_play.coach_game_session import get_session_state
    
    # Verify session belongs to user
    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")
    
    # A deploy kills the asyncio task that owes this game the coach's reply.
    # Whoever asks for the state next re-queues it, so a game survives a
    # restart instead of sitting on "Your turn" forever.
    await _resume_the_coachs_turn_if_owed(session_doc)

    state = await get_session_state(db, session_id)
    if not state:
        raise HTTPException(status_code=404, detail="Session not found")

    # Surface pending_prediction (a raw DB field, not on the session dataclass) so the frontend can show
    # the predict-coach-move panel while the coach's reply is deferred. Additive + fail-safe.
    try:
        if isinstance(state, dict) and isinstance(state.get("session"), dict):
            state["session"]["pending_prediction"] = session_doc.get("pending_prediction")
    except Exception:
        pass

    # 2026-07-03 (P1): Live mission scoreboard — computed from move_history each
    # request. Cheap (in-memory), no schema migration, no race conditions.
    try:
        from services.mission_scoreboard import (
            rebuild_scoreboard_from_history, build_postgame_summary,
            compute_today_focus_count, build_recall_callout,
        )
        base_sb = session_doc.get("mission_scoreboard")
        if base_sb and base_sb.get("focus_topic"):
            user_color = session_doc.get("user_color", "white")
            live_sb = rebuild_scoreboard_from_history(
                base_sb, session_doc.get("move_history", []), user_color,
            )
            if isinstance(state.get("session"), dict):
                state["session"]["mission_scoreboard"] = live_sb
                state["session"]["mission_postgame_summary"] = build_postgame_summary(live_sb)

                # Live in-game recall: how many focus moments TODAY (across
                # ALL games) BEFORE this session's misses. Injected next to
                # the scoreboard so the frontend can render "3rd miss today."
                try:
                    today_before_session = await compute_today_focus_count(
                        db, session_doc.get("user_id"),
                        live_sb["focus_topic"], live_sb.get("focus_subtype"),
                    )
                    session_misses = live_sb.get("handled_incorrectly", 0)
                    state["session"]["mission_today_total"] = today_before_session + session_misses
                    callout = build_recall_callout(live_sb, today_before_session + session_misses - 1)
                    if callout:
                        state["session"]["mission_recall_callout"] = callout
                except Exception:
                    pass
    except Exception as _e:
        logger.warning(f"live mission_scoreboard failed: {_e}")

    # Board Geometry uses the same session state and postgame surface. Raw
    # evidence fields are not on the session dataclass, so project them here.
    try:
        if isinstance(state, dict) and isinstance(state.get("session"), dict):
            focus_module = session_doc.get("geometry_focus_module")
            if focus_module:
                from services.board_geometry_service import postgame_summary
                state["session"]["geometry_focus_module"] = focus_module
                state["session"]["geometry_events"] = session_doc.get("geometry_events") or []
                state["session"]["geometry_prompt_count"] = int(
                    session_doc.get("geometry_prompt_count") or 0
                )
                if state["session"].get("status") == "completed":
                    state["session"]["geometry_postgame_summary"] = postgame_summary(session_doc)
    except Exception as _geometry_state_error:
        logger.warning(f"geometry state projection failed: {_geometry_state_error}")

    # The session's own coaching moment rides along on the state read the
    # client already makes, so watching for the objective costs no extra
    # request and no second channel.
    try:
        state["session_moment"] = _pending_session_moment(session_doc)
        state["session_objective"] = session_doc.get("session_objective")
    except Exception as _moment_error:
        logger.warning(f"session moment projection failed: {_moment_error}")

    # Both clocks, the instant they were true at, and which side is running.
    # The browser draws a running clock from these and never keeps time of its
    # own: a clock the client decides is a clock the client can cheat, and two
    # tabs on one game would disagree. In its own try/except so a clock fault
    # can never cost the state read.
    try:
        from services.coach_clock import shown_clocks

        if isinstance(state.get("session"), dict):
            state["session"].update(
                shown_clocks(session_doc, datetime.now(timezone.utc))
            )
    except Exception as _clock_error:
        logger.warning(f"clock projection failed: {_clock_error}")

    if session_doc.get("pwc2"):
        try:
            if isinstance(state.get("session"), dict):
                # The board in `state` was read after session_doc. The coach's
                # move can land in between, and the page does not ask again:
                # what the coach has to say about that move would be lost.
                if state["session"].get("current_fen") != session_doc.get("current_fen"):
                    session_doc = await db.coach_sessions.find_one(
                        {"session_id": session_id}) or session_doc
                state["session"]["coach_threat"] = (
                    _unified_coaching(session_doc).coach_threat_for_player(session_doc)
                )
                from services.pwc2_good_move import good_move_for_player

                from services.pwc2_take_back import take_back_offer, what_i_took

                state["session"]["good_move"] = (
                    good_move_for_player(session_doc) or what_i_took(session_doc))
                state["session"]["take_back"] = take_back_offer(session_doc)
        except Exception as _threat_error:
            logger.warning(f"coach threat failed: {_threat_error}")

    return state


@router.get("/events/{session_id}")
async def coach_play_events(
    session_id: str,
    user: User = Depends(get_current_user),
):
    """Server-Sent Events stream for a Play with Coach session.

    Frontend opens a single EventSource at game start; backend pushes notifications
    like `coach_moved`, `coach_message`, `game_over`. Replaces the 1s polling loop.

    Events emitted (see `publish_session_event` callers):
      - `connected`  — sent once on subscribe
      - `coach_turn_ready` — coach has finished thinking; client should fetch state
      - `coach_message` — a new coaching message was stored
      - `game_over` — game ended

    Nginx must proxy this route with `proxy_buffering off` (otherwise events
    are batched until the connection closes — defeats the purpose).
    """
    # Authorize: session must belong to this user
    session_doc = await db.coach_sessions.find_one(
        {"session_id": session_id}, {"_id": 0, "user_id": 1}
    )
    if not session_doc or session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")

    _session_queue_refcount[session_id] = _session_queue_refcount.get(session_id, 0) + 1

    async def event_generator():
        q = _get_session_queue(session_id)
        try:
            yield f"event: connected\ndata: {json.dumps({'session_id': session_id})}\n\n"
            while True:
                try:
                    # Heartbeat every 15s — keeps intermediaries (Nginx, CDNs) alive.
                    evt = await _asyncio.wait_for(q.get(), timeout=15.0)
                    yield f"data: {json.dumps(evt)}\n\n"
                    if evt.get("type") == "game_over":
                        break
                except _asyncio.TimeoutError:
                    yield ": ping\n\n"
        except _asyncio.CancelledError:
            return
        finally:
            # Drop the queue when last subscriber disconnects
            remaining = _session_queue_refcount.get(session_id, 1) - 1
            if remaining <= 0:
                _session_queue_refcount.pop(session_id, None)
                _session_queues.pop(session_id, None)
            else:
                _session_queue_refcount[session_id] = remaining

    return _StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",  # also tells Nginx to disable buffering
        },
    )


from services.pwc_tracer import trace_pwc_endpoint as _trace_pwc_endpoint
def _pwc_get_db():
    return db


@router.get("/move-feedback/{session_id}")
@_trace_pwc_endpoint("GET /coach/play/move-feedback", _pwc_get_db)
async def get_coach_play_move_feedback(
    session_id: str,
    user: User = Depends(get_current_user)
):
    """
    Get comprehensive coaching feedback for the last move made.

    This is the key endpoint for real-time teaching - returns:
    - Assessment of user's move quality
    - Best move explanation
    - Coach's response explanation
    - Personalized coaching message
    
    Returns:
    - feedback: Complete MoveFeedback object
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    
    from services.realtime_coaching_feedback import get_last_move_feedback
    from services.pwc_caption_bridge import caption_for_pwc_move

    # Verify session belongs to user
    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")

    # The client polls this while it waits for the coach. If a deploy killed
    # the task that owes the reply, that wait would never end — re-queue it.
    await _resume_the_coachs_turn_if_owed(session_doc)

    # Play Mode: no coaching captions. Return empty feedback for pure chess.
    if session_doc.get("game_mode") == "play":
        return {"feedback": None}

    feedback = await get_last_move_feedback(db, session_id, user.user_id)

    # Route the visible coaching message through the same V5 caption
    # pipeline Lab review uses (Mohit 2026-05-20). Same JSON content
    # backs both surfaces — adding a new opening/trap/principle in
    # backend/data/captions/ updates Lab AND PWC simultaneously.
    # Falls back to the legacy realtime_coaching_feedback message when
    # V5 returns no caption for this move (silence is honest).
    if feedback:
        try:
            v5_caption = await caption_for_pwc_move(db, session_id)
            if v5_caption:
                feedback["coaching_message"] = v5_caption
        except Exception as _bridge_exc:
            logger.info(
                f"[pwc_caption_bridge] failed for {session_id}: {_bridge_exc}; "
                "falling back to legacy coaching_message"
            )

    # Record the rendered caption so PWC coaching has a HISTORY. It was
    # previously ephemeral — generated live on every poll and discarded, so
    # there was no record of what the coach actually said (auditing captions
    # required replaying the whole game). Persist the exact feedback the user
    # saw, keyed by move number so repeated polling upserts the same doc
    # instead of duplicating. Best-effort: recording must NEVER break the
    # feedback response. (Mohit 2026-06-08.)
    if feedback and (feedback.get("coaching_message") or "").strip():
        try:
            _mh = session_doc.get("move_history") or []
            _move_num = sum(1 for _m in _mh if _m.get("by") == "player")
            if _move_num:
                await db.coach_messages.update_one(
                    {"session_id": session_id, "type": "move_feedback", "move_number": _move_num},
                    {"$set": {
                        "session_id": session_id,
                        "type": "move_feedback",
                        "move_number": _move_num,
                        "feedback": feedback,
                        "rendered_at": datetime.now(timezone.utc),
                    }},
                    upsert=True,
                )
        except Exception as _rec_exc:
            logger.info(f"[pwc_caption_record] failed for {session_id}: {_rec_exc}")

    # The session's own coaching moment rides along on the poll the client
    # already makes, so watching for the objective costs no extra request.
    return {"feedback": feedback,
            "session_moment": _pending_session_moment(session_doc)}


async def _pilot_is_open_for(user_id: Any) -> bool:
    """Is the in-game coaching pilot open for this account?

    The same two-switch gate the Game Review conversation uses -- the env
    switch AND the per-user flag -- read fresh rather than cached, so the owner
    can close the pilot without a deploy. Not a second flag invented for this
    surface.

    Every entry point to the pilot goes through here. There are two, and on
    2026-12-09 only one of them was gated: the move path returned early for
    everybody else, but game START still called `session_objective` for every
    account, which reads the session goal, the practice history and the last
    session's carry, and stored an `opening_line` on the session. That is three
    extra database reads and a new field on an ordinary game belonging to
    somebody who is not in the pilot. A gate on the interesting path is not a
    gate on the feature.

    A gate that cannot be read is a closed gate: an account is in the pilot
    only if the switches positively say so.
    """
    if not user_id:
        return False
    try:
        from services.game_review_contracts import coaching_conversation_enabled

        account = await db.users.find_one(
            {"user_id": user_id}, {"_id": 0, "feature_flags": 1})
        return bool(coaching_conversation_enabled(account or {}))
    except Exception as exc:
        logger.info("in-game coaching: gate unavailable (%s)", str(exc)[:100])
        return False


async def _observe_session_objective(*, session_id: str, move_san: str,
                                     move_number: Any) -> None:
    """Watch for the one thing this session is about, and decide what to do.

    Everything is taken from a fresh read of the session rather than from
    locals of the calling function: this runs inside the unified coach turn,
    where the position and the engine's verdict are not in scope under
    predictable names, and reaching for them by name silently disabled this
    whole block on its first live run.

    Silence is the normal outcome. Nothing is written unless the objective's
    own moment occurred and the game's interruption budget allows it.
    """
    from coach_play.session_coaching import (
        coach_turn, decision_record, objective_moment, spoken_so_far,
        worth_a_coaching_turn,
    )

    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        return
    objective_key = (session_doc.get("session_objective") or {}).get("objective_key")
    if not objective_key:
        return

    user_id = session_doc.get("user_id")
    if not await _pilot_is_open_for(user_id):
        return

    # The position the student moved FROM, rebuilt by replaying the stored
    # moves from the session's own starting position. `fen_history` is not
    # used: it holds a single entry on a practice session, which silently
    # disabled this block on its first live run.
    moves = [m.get("move") for m in (session_doc.get("move_history") or [])
             if m.get("move")]
    start_fen = (session_doc.get("starting_fen")
                 or (session_doc.get("fen_history") or [None])[0]
                 or chess.STARTING_FEN)
    # Everything up to, but not including, the student's move being judged.
    try:
        index = len(moves) - 1 - moves[::-1].index(move_san)
    except ValueError:
        return
    try:
        board = chess.Board(start_fen)
        for earlier in moves[:index]:
            board.push_san(earlier)
        fen_before = board.fen()
        played = board.parse_san(move_san)
    except Exception as exc:
        logger.info("session objective: could not rebuild the position (%s)",
                    str(exc)[:100])
        return

    # The engine's verdict on the move played, as already stored on the move
    # history entry by the block above. No extra engine call.
    entry = {}
    for item in reversed(session_doc.get("move_history") or []):
        if item.get("by") == "player":
            entry = item
            break
    best_uci = None
    best_san = entry.get("best_move")
    if best_san:
        try:
            best_uci = board.parse_san(str(best_san)).uci()
        except Exception:
            best_uci = None

    from services.coach_game_scores import student_loss

    cp_loss = student_loss(entry) or 0
    engine_witness = {
        "best_move_uci": best_uci,
        "evaluation": entry.get("evaluation"),
        "cp_loss": cp_loss,
    }

    # --- the deterministic half: was there really something here, and may the
    # --- coach interrupt the game for it? Both answered without a model call,
    # --- which is why an ordinary move costs nothing.
    moment = objective_moment(objective_key, fen_before, played.uci(), engine_witness)
    spoken = await spoken_so_far(db, user_id, session_id)
    gate = worth_a_coaching_turn(moment, spoken)
    if not gate.get("proceed"):
        return

    # --- the AI half: what, if anything, to do about it. The coach gets the
    # --- position, the ranked alternatives, what he has said before and what
    # --- he is working on, and chooses the act and how he may answer. Its own
    # --- board verifier polices every move it names; silence is a valid
    # --- outcome and a common one.
    result = await coach_turn(
        db, user_id=user_id, session_id=session_id,
        fen_before=fen_before, played_san=move_san, move_number=move_number,
        stored={"best_move": entry.get("best_move"),
                "cp_loss": cp_loss,
                "evaluation": entry.get("evaluation")},
        asks_spent=bool(gate.get("asks_spent")),
    )
    act = (result or {}).get("act") or {}
    if not result.get("available") or act.get("kind") in (None, "silent"):
        logger.info("session objective: coach stayed quiet (%s)",
                    act.get("rationale") or result.get("reason"))
        return

    # Did the game move on while the coach was thinking? A turn can take tens
    # of seconds, and "Hold on a second -- what did you expect after Kxf1?"
    # shown over a position three moves later is the coach talking about a
    # board the student is no longer looking at. The moment is still kept, it
    # is simply not put in front of him mid-game; the review is where a stale
    # one belongs.
    fresh = await db.coach_sessions.find_one(
        {"session_id": session_id}, {"_id": 0, "move_history": 1})
    played_since = [m for m in ((fresh or {}).get("move_history") or [])
                    if m.get("by") == "player"]
    still_the_latest = bool(played_since) and played_since[-1].get("move") == move_san
    if not still_the_latest:
        logger.info("session objective: answer arrived late, keeping it for the "
                    "review rather than showing it against a changed position")

    record = decision_record(objective_key, move_number, moment, act,
                             fen_before=fen_before, move_san=move_san,
                             reflection_id=result.get("reflection_id"))
    # Deliberately a separate field from `outcome`: he did not answer this, and
    # recording a non-answer as one would corrupt what he has actually said.
    record["surfaced"] = still_the_latest
    if not still_the_latest:
        record["not_surfaced_reason"] = "position_moved_on_while_the_coach_thought"
    await db.coach_sessions.update_one(
        {"session_id": session_id},
        {"$push": {"coaching_decisions": record}},
    )


def _pending_session_moment(session_doc: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """The latest thing the coach said that the student has not dealt with yet.

    `input_mode` and `options` are the COACH's choice for this position, passed
    through untouched. They are not a fixed vocabulary: there may be no options
    at all, or options written for this board, and the answer may be free text
    or moves played out instead. The frontend must branch on `input_mode`
    rather than always drawing a row of buttons -- doing that unconditionally
    is exactly what turned the Game Review moment into a form.
    """
    from coach_play.session_coaching import READ_VERSIONS

    for decision in reversed(session_doc.get("coaching_decisions") or []):
        if decision.get("schema_version") not in READ_VERSIONS:
            continue
        if decision.get("action") not in ("ask", "explain", "demonstrate",
                                          "appreciate"):
            continue
        if decision.get("surfaced") is False:
            # The coach's answer arrived after the position had changed. It is
            # kept for the review and never shown mid-game.
            continue
        if decision.get("outcome"):
            return None          # already dealt with; nothing is pending
        return {
            "decision_id": decision.get("delivered_at"),
            "action": decision.get("action"),
            "objective_key": decision.get("objective_key"),
            "motif": decision.get("motif"),
            "move_number": decision.get("move_number"),
            "text": decision.get("coach_said"),
            "input_mode": decision.get("input_mode") or "none",
            "options": list(decision.get("options") or []),
            "if_skipped": decision.get("if_skipped") or "",
            "fen_before": decision.get("fen_before"),
            "move_san": decision.get("move_san"),
        }
    return None


class SessionMomentReply(BaseModel):
    """However the student chose to answer. All four forms are accepted.

    No `reason_key` and no closed vocabulary: the previous version took one of
    four fixed keys, which is what made the interaction a questionnaire.
    """

    session_id: str
    decision_id: Optional[str] = None
    text: Optional[str] = None
    moves: Optional[List[str]] = None
    option: Optional[str] = None
    skipped: bool = False


@router.post("/session-moment/respond")
async def respond_to_session_moment(
    request: SessionMomentReply,
    user: User = Depends(get_current_user),
):
    """The student answers the coach, and the coach answers him back.

    The answer is read by the same AI that asked, with the position and the
    verified alternatives in front of it. What he said is kept as evidence;
    what the coach makes of it is kept separately and marked tentative, because
    "I saw it but it looked bad" reports an evaluation, not a reason.
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")

    # Restricted pilot: no account outside it reaches the coaching
    # conversation, even by calling this directly.
    if not await _pilot_is_open_for(user.user_id):
        raise HTTPException(status_code=404, detail="Not available.")

    from coach_play.session_coaching import READ_VERSIONS, coach_reply

    session_doc = await db.coach_sessions.find_one(
        {"session_id": request.session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")

    decisions = session_doc.get("coaching_decisions") or []
    index = None
    for i in range(len(decisions) - 1, -1, -1):
        d = decisions[i]
        if d.get("schema_version") not in READ_VERSIONS:
            continue
        if d.get("action") not in ("ask", "explain", "demonstrate", "appreciate"):
            continue
        if request.decision_id and d.get("delivered_at") != request.decision_id:
            continue
        index = i
        break
    if index is None:
        raise HTTPException(status_code=404,
                            detail="No open coaching moment on this session")

    decision = decisions[index]
    answered_with = {
        "text": (request.text or "").strip(),
        "moves": [str(m) for m in (request.moves or []) if str(m).strip()],
        "option": (request.option or "").strip(),
        "skipped": bool(request.skipped),
    }

    reply_text = ""
    remember: Dict[str, Any] = {}
    act: Dict[str, Any] = {}
    assisted = False
    try:
        result = await coach_reply(
            db, user_id=user.user_id, session_id=request.session_id,
            fen_before=decision.get("fen_before") or "",
            played_san=decision.get("move_san") or "",
            move_number=decision.get("move_number"),
            asked={"kind": decision.get("action") or "ask",
                   "text": decision.get("coach_said") or "",
                   "focus_san": decision.get("move_san") or "",
                   "if_skipped": decision.get("if_skipped") or ""},
            reflection_id=decision.get("reflection_id"),
            **answered_with,
        )
        act = (result or {}).get("act") or {}
        reply_text = act.get("text") or ""
        remember = dict(act.get("remember") or {})
        assisted = bool((result or {}).get("assisted"))
    except Exception as exc:
        logger.warning("session-moment reply failed: %s", str(exc)[:200])

    # Fall back to the lesson the coach already prepared for the case where he
    # says nothing: §4 of the scope -- skipping must not cost him the lesson.
    if not reply_text:
        reply_text = decision.get("if_skipped") or ""

    from datetime import datetime, timezone
    await db.coach_sessions.update_one(
        {"session_id": request.session_id},
        {"$set": {
            # The evidence: what he actually did. Not a diagnosis.
            f"coaching_decisions.{index}.outcome": (
                answered_with["text"] or answered_with["option"]
                or (" ".join(answered_with["moves"]) if answered_with["moves"]
                    else "skipped")),
            f"coaching_decisions.{index}.answered_with": answered_with,
            f"coaching_decisions.{index}.coach_replied": reply_text,
            # The reading, kept apart from the evidence and labelled.
            f"coaching_decisions.{index}.tentative_reading":
                remember.get("interpretation") or "",
            f"coaching_decisions.{index}.demonstrated":
                remember.get("observation") or "",
            f"coaching_decisions.{index}.alternatives_open":
                list(remember.get("alternatives_open") or []),
            # Shown, not found. Kept apart from the answer itself.
            f"coaching_decisions.{index}.assisted": bool(assisted),
            f"coaching_decisions.{index}.answered_at":
                datetime.now(timezone.utc).isoformat(),
        }},
    )

    return {
        "answered_with": answered_with,
        "coach_said": reply_text,
        "action": act.get("kind") or "",
        "input_mode": act.get("input_mode") or "none",
        "options": list(act.get("options") or []),
        "demonstrated": remember.get("observation") or "",
        "assisted": assisted,
        "tentative_reading": remember.get("interpretation") or "",
        "alternatives_open": list(remember.get("alternatives_open") or []),
    }


class SessionLineRequest(BaseModel):
    """The student plays out the line he had in mind. The engine does not reply."""

    session_id: str
    fen_before: str
    moves: List[str] = []


@router.post("/session-moment/line")
async def play_session_moment_line(
    request: SessionLineRequest,
    user: User = Depends(get_current_user),
):
    """Validate a line the student is showing, without the engine answering it.

    Straight passthrough to the validator the Game Review conversation already
    uses: when he is demonstrating what he intended, both sides of the line are
    his, because what we are trying to learn is the reply HE expected.
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")

    # Restricted pilot: no account outside it reaches the coaching
    # conversation, even by calling this directly.
    if not await _pilot_is_open_for(user.user_id):
        raise HTTPException(status_code=404, detail="Not available.")
    session_doc = await db.coach_sessions.find_one(
        {"session_id": request.session_id}, {"_id": 0, "user_id": 1})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")

    from coach_play.session_coaching import demonstration_line

    return demonstration_line(request.fen_before, request.moves)


@router.get("/session-objective/{session_id}")
async def get_session_objective(
    session_id: str,
    user: User = Depends(get_current_user),
):
    """What this game is about, and the line the coach opened with."""
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")
    return session_doc.get("session_objective") or {"has_objective": False}


@router.post("/end")
@_trace_pwc_endpoint("POST /coach/play/end", _pwc_get_db)
async def end_coach_play_session(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """
    End a Play With Coach session (resign, abort).
    
    Body:
    - session_id: Session ID
    - reason: Reason for ending ("resigned", "abandoned")
    
    Returns:
    - success: bool
    - session: Final session state
    - summary: Game summary
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    
    from coach_play.coach_game_session import end_coach_session
    
    session_id = request.get("session_id")
    reason = request.get("reason", "resigned")
    
    if not session_id:
        raise HTTPException(status_code=400, detail="session_id is required")
    
    # Verify session belongs to user
    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")
    
    try:
        # Save behavior summary before ending
        try:
            _behavior_cache = getattr(evaluate_pending_move, '_behavior_cache', {})
            if session_id in _behavior_cache:
                from services.player_behavior_tracker import save_session_behavior
                await save_session_behavior(db, session_id, _behavior_cache[session_id])
                del _behavior_cache[session_id]
        except Exception as e:
            logger.warning(f"Behavior save at end failed: {e}")

        # Extract puzzles from this coach session
        try:
            from services.coach_puzzle_extractor import extract_puzzles_from_coach_session
            puzzles = await extract_puzzles_from_coach_session(db, session_id, user.user_id)
            if puzzles:
                logger.info(f"[COACH] Extracted {len(puzzles)} puzzles from session {session_id[:8]}")
        except Exception as e:
            logger.warning(f"Coach puzzle extraction failed: {e}")

        # Opening-game evidence is written only after engine analysis. The old
        # path incremented mastery here from exact curriculum matching and the
        # analysis worker incremented it again from cp-loss evidence, so one
        # coached game could count twice and sound alternatives were punished.
        try:
            session_for_mastery = await db.coach_sessions.find_one({"session_id": session_id})
            if session_for_mastery:
                teaching_opening = session_for_mastery.get("opening_to_teach") or session_for_mastery.get("opening_key")
                if teaching_opening:
                    await db.coach_sessions.update_one(
                        {"session_id": session_id, "user_id": user.user_id},
                        {"$set": {
                            "opening_mastery_evidence_status": "awaiting_analysis",
                            "opening_mastery_opening_key": teaching_opening,
                        }},
                    )
        except Exception as e:
            logger.warning(f"Opening mastery evidence marker failed: {e}")

        # Update focus after game (detect root problem, set/update focus)
        try:
            from services.focus_engine import update_focus_after_game
            from services.root_behavior_engine import get_root_problem_for_session

            session_for_focus = await db.coach_sessions.find_one({"session_id": session_id})
            if session_for_focus:
                beh_summary = session_for_focus.get("behavior_summary", {})
                _thinking = await db.thinking_scores.find(
                    {"user_id": user.user_id}, {"_id": 0, "habit_scores": 1}
                ).sort("calculated_at", -1).limit(5).to_list(5)
                _problems = await db.problem_lifecycle.find(
                    {"user_id": user.user_id}, {"_id": 0, "category": 1, "count": 1}
                ).to_list(10)
                root = get_root_problem_for_session(beh_summary, _thinking, _problems)
                await update_focus_after_game(db, user.user_id, beh_summary, root)
        except Exception as e:
            logger.warning(f"Focus update at end failed: {e}")

        result = await end_coach_session(
            db=db,
            session_id=session_id,
            reason=reason
        )

        if not result.get("success"):
            raise HTTPException(status_code=400, detail=result.get("error", "End failed"))

        # Promote AFTER end_coach_session so result/status are set
        try:
            await _promote_session_to_game(db, session_id, user.user_id)
        except Exception as e:
            logger.warning(f"[COACH] Session-to-game promotion failed (non-fatal): {e}")

        try:
            ended_session = await db.coach_sessions.find_one({
                "session_id": session_id,
                "user_id": user.user_id,
            })
            if ended_session:
                if ended_session.get("pwc2"):
                    from services import unified_pwc_coaching_2

                    from services import coach_game_idea

                    unified_pwc_coaching_2.attach_unified_postgame_to_end_result(
                        result=result,
                        session_doc=ended_session,
                        review_href=await _review_once_written(
                            user.user_id, ended_session
                        ),
                        idea=await coach_game_idea.for_session(db, user.user_id, ended_session),
                    )
                elif ended_session.get("experience_version") == "unified_v1":
                    _unified_coaching(ended_session).attach_unified_postgame_to_end_result(
                        result=result,
                        session_doc=ended_session,
                    )

                if ended_session.get("geometry_focus_module"):
                    from services.board_geometry_service import postgame_summary
                    result.setdefault("session", {})["geometry_postgame_summary"] = (
                        postgame_summary(ended_session)
                    )
        except Exception as _geometry_end_error:
            logger.warning(
                f"end-session projection failed (non-fatal): {_geometry_end_error}"
            )

        return result
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Error ending session: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/analysis")
@_trace_pwc_endpoint("POST /coach/play/analysis", _pwc_get_db)
async def get_postgame_analysis(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """
    Get comprehensive post-game analysis.
    
    Includes:
    - Performance rating (estimated rating based on move quality)
    - Mistake breakdown with explanations
    - Habit check (comparing to known weaknesses)
    - Personalized recommendations
    - Coach summary and encouragement
    
    Body:
    - session_id: Session ID
    
    Returns:
    - PostGameAnalysis object with all components
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    
    from services.postgame_analysis import analyze_postgame
    
    session_id = request.get("session_id")
    
    if not session_id:
        raise HTTPException(status_code=400, detail="session_id is required")
    
    # Get session data
    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")
    
    try:
        # Get evaluations from stored data
        evaluations = session_doc.get("evaluations", [])
        
        # Perform analysis
        analysis = await analyze_postgame(
            db=db,
            session_id=session_id,
            user_id=user.user_id,
            move_history=session_doc.get("move_history", []),
            evaluations=evaluations,
            game_result=session_doc.get("result", "draw"),
            user_rating=coaching_rating_of(session_doc),
            user_color=session_doc.get("user_color", "white"),
            time_controls=session_doc.get("time_controls")
        )
        
        # Convert to dict for JSON response - includes MEMORY INSIGHTS
        result = {
            "session_id": analysis.session_id,
            "game_result": analysis.game_result,
            # Both are null when the engine did not judge enough of the
            # game. The end screen shows nothing rather than a number built
            # out of moves nobody looked at.
            "performance_rating": {
                "estimated": analysis.performance_rating.estimated_rating,
                "confidence": analysis.performance_rating.confidence,
                "vs_actual": analysis.performance_rating.comparison_to_actual,
                "factors": analysis.performance_rating.key_factors
            } if analysis.performance_rating else None,
            "accuracy": analysis.accuracy_percentage,
            "judged_moves": analysis.judged_moves,
            "student_moves": analysis.student_moves,
            "mistakes": {
                "blunders": analysis.total_blunders,
                "mistakes": analysis.total_mistakes,
                "inaccuracies": analysis.total_inaccuracies,
                "details": [
                    {
                        "move_number": m.move_number,
                        "move": m.move_played,
                        "type": m.mistake_type.value,
                        "severity": m.severity,
                        "explanation": m.explanation,
                        "better_move": m.better_move
                    }
                    for m in analysis.mistakes[:5]
                ]
            },
            "habits": {
                "violations": [
                    {
                        "habit": v.habit_type.value,
                        "move_number": v.move_number,
                        "description": v.description
                    }
                    for v in analysis.habit_violations
                ],
                # Names, not our ids: the end screen printed "overconfidence"
                # (report_2026-12-14). One naming rule, in coach_memory.
                "improved": [n for n in map(student_facing_name, analysis.habits_improved or []) if n],
                "still_weak": [n for n in map(student_facing_name, analysis.habits_still_weak or []) if n],
            },
            # MEMORY INSIGHTS - This is what makes the coach feel human
            "memory": {
                "games_together": analysis.games_together,
                "coach_knows_you": analysis.coach_knows_you,
                "insights": [
                    {
                        "type": insight.insight_type,
                        "message": insight.message,
                        "pattern": insight.pattern_name,
                        "count": insight.occurrence_count,
                        "improving": insight.is_improving
                    }
                    for insight in analysis.memory_insights
                ]
            },
            "recommendations": {
                "priority": analysis.priority_focus,
                "suggestions": analysis.training_suggestions,
                "opening_to_learn": analysis.opening_to_learn
            },
            "coach_summary": analysis.coach_summary,
            "encouragement": analysis.encouragement
        }
        
        return result
        
    except Exception as e:
        logger.error(f"Error generating post-game analysis: {e}")
        import traceback
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))



@router.get("/messages/{session_id}")
@_trace_pwc_endpoint("GET /coach/play/messages", _pwc_get_db)
async def get_coach_messages(
    session_id: str,
    user: User = Depends(get_current_user)
):
    """
    Poll for new coach messages.
    Frontend calls this periodically to get coach commentary.
    
    Returns unread messages and marks them as read.
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    
    # Verify session belongs to user
    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")
    
    # Get unread messages
    cursor = db.coach_messages.find({
        "session_id": session_id,
        "read": False
    }).sort("created_at", 1)
    
    messages = []
    message_ids = []
    
    async for msg in cursor:
        msg_data = {
            "id": str(msg["_id"]),
            "type": msg.get("type", "coach"),
            "message": msg.get("message", ""),
            "trigger": msg.get("trigger"),
            "move": msg.get("move"),
            "move_number": msg.get("move_number"),
            "timestamp": msg.get("created_at").isoformat() if msg.get("created_at") else None,
            # Always include opening info if present (for "Learn Opening" button)
            "opening_key": msg.get("opening_key"),
            "opening_name": msg.get("opening_name"),
        }
        
        # Include opening teaching offer fields
        if msg.get("type") == "opening_teaching_offer":
            msg_data["options"] = msg.get("options")
            msg_data["trap_name"] = msg.get("trap_name")
        
        # Include endgame teaching offer fields
        if msg.get("type") == "endgame_teaching_offer":
            msg_data["endgame_type"] = msg.get("endgame_type")
            msg_data["lesson_name"] = msg.get("lesson_name")
            msg_data["key_concepts"] = msg.get("key_concepts")
            msg_data["options"] = msg.get("options")

        # Include V5 teaching block fields (Phase 1.1, 2026-05-18)
        if msg.get("type") == "v5_teaching":
            msg_data["anchor_name"] = msg.get("anchor_name")
            msg_data["anchor_detail"] = msg.get("anchor_detail")
            msg_data["principle_id"] = msg.get("principle_id")
            msg_data["shape_pattern_id"] = msg.get("shape_pattern_id")
            msg_data["polish_status"] = msg.get("polish_status", "draft")
            msg_data["is_coach_move_teaching"] = msg.get("is_coach_move_teaching", False)
            msg_data["move_san"] = msg.get("move_san")
            # Phase 2.4 — cross-game recall block. Optional; absent
            # when no past gold moment matched. Frontend renders this
            # under the V5 block with click-through to the past game.
            _recall = msg.get("recall_block")
            if _recall:
                msg_data["recall_block"] = {
                    "recall_text":      _recall.get("recall_text"),
                    "ref_game_id":      _recall.get("ref_game_id"),
                    "ref_move_number":  _recall.get("ref_move_number"),
                    "ref_occurred_at":  (
                        _recall["ref_occurred_at"].isoformat()
                        if hasattr(_recall.get("ref_occurred_at"), "isoformat")
                        else _recall.get("ref_occurred_at")
                    ),
                    "anchor_name":      _recall.get("anchor_name"),
                    "gold_class":       _recall.get("gold_class"),
                    "source":           _recall.get("source"),
                }
            # Phase 800-1400 vocab — first-encounter glossary prefix.
            # Present only on the FIRST time a sub-1400 user sees this
            # named principle. Frontend renders above the main caption.
            _glossary = msg.get("glossary_prefix")
            if _glossary:
                msg_data["glossary_prefix"] = _glossary

        messages.append(msg_data)
        message_ids.append(msg["_id"])
    
    # Mark as read
    if message_ids:
        await db.coach_messages.update_many(
            {"_id": {"$in": message_ids}},
            {"$set": {"read": True}}
        )
    
    return {
        "success": True,
        "messages": messages,
        "count": len(messages)
    }


@router.post("/reflect")
async def get_coach_reflection_feedback(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """
    Get Socratic coaching feedback after a move.
    
    User explains WHY they played a move, coach compares to reality.
    
    Body:
    - session_id: Session ID
    - move_index: Index of the move to reflect on
    - user_reasoning: User's explanation for why they played the move
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    
    from coach_play.coach_commentary import get_coach_feedback
    
    session_id = request.get("session_id")
    move_index = request.get("move_index")
    user_reasoning = request.get("user_reasoning", "")
    
    if not session_id:
        raise HTTPException(status_code=400, detail="session_id is required")
    if move_index is None:
        raise HTTPException(status_code=400, detail="move_index is required")
    if not user_reasoning:
        raise HTTPException(status_code=400, detail="user_reasoning is required")
    
    # Verify session belongs to user
    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")
    
    # Get the move from history
    move_history = session_doc.get("move_history", [])
    if move_index < 0 or move_index >= len(move_history):
        raise HTTPException(status_code=400, detail="Invalid move_index")
    
    move_data = move_history[move_index]
    
    if move_data.get("by") != "player":
        raise HTTPException(status_code=400, detail="Can only reflect on your own moves")
    
    fen_before = move_data.get("fen_before")
    move_san = move_data.get("move")
    fen_after = move_data.get("fen_after")
    move_number = (move_index // 2) + 1
    
    try:
        feedback = await get_coach_feedback(
            fen_before=fen_before,
            move_san=move_san,
            fen_after=fen_after,
            user_reasoning=user_reasoning,
            user_color=session_doc.get("user_color", "white"),
            move_number=move_number
        )
        
        return {
            "success": True,
            "move": move_san,
            "move_index": move_index,
            **feedback
        }
        
    except Exception as e:
        logger.error(f"Error getting coach feedback: {e}")
        raise HTTPException(status_code=500, detail=str(e))


#: Ask your coach, on the GAME REVIEW page only. Off unless the environment
#: says otherwise, and the default is the "off" string so a missing variable
#: can never turn it on. Play with Coach's own chat (`session_id`) is a
#: different path and is NOT gated by this.
ASK_YOUR_COACH_FLAG = "ASK_YOUR_COACH_REVIEW_ENABLED"
_ON = ("1", "true", "yes", "on")


def ask_your_coach_on() -> bool:
    """Read at call time, never at import, so a test and a restart agree."""
    return str(os.environ.get(ASK_YOUR_COACH_FLAG, "0")).strip().lower() in _ON


@router.get("/chat/available")
async def coach_chat_available(user: User = Depends(get_current_user)):
    """Is "Ask your coach" open on the game-review page?

    404 when it is off, so the page can treat it exactly like any other thing
    that is not there and render no chat at all. A GET, so the page can ask
    without saying anything to the coach.
    """
    if not ask_your_coach_on():
        raise HTTPException(status_code=404, detail="Not found")
    return {"available": True}


async def _reviewed_position(db, user: User, request: Dict):
    """The board on the game-review page, built from the student's own game.

    The page sends `game_id`, `move_number` (the full move, as the move list
    on the page numbers it), `is_user_move`, and any `tried` moves. It does
    NOT send a position: a page that could name its own FEN could ask the
    coach about a game this student never played. The half-move is worked out
    here, from the game's own `user_color`, because the page's move list does
    not always carry the opponent's plies and so cannot be counted.

    The cp_loss already stored for the game comes along by fen_before, so a
    position out of his own game costs no engine run.
    """
    from services import coach_chat
    from services.access_scope import user_scope_filter

    game = await db.games.find_one(
        {"game_id": str(request.get("game_id")), **user_scope_filter(user)},
        {"_id": 0, "pgn": 1, "user_color": 1, "result": 1, "user_result": 1})
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")

    full = request.get("move_number")
    ply = None
    if isinstance(full, (int, float)) and full >= 1:
        white_moved = (str(game.get("user_color") or "white").lower() != "black"
                       ) == bool(request.get("is_user_move", True))
        ply = (int(full) - 1) * 2 + (1 if white_moved else 2)
    tried = [str(t) for t in (request.get("tried") or [])][:8]

    # The grade, the best move and both lines, as the card itself was written
    # from. Named fields only: a whole game_analyses document is ~300 KB and
    # no request reads one. Never a find() over the collection.
    #
    # The ONE card he is looking at rides along in the same read: $elemMatch
    # returns a single record, not the whole decryption_v5_data array. The
    # card is the written, checked explanation, and where the board proves no
    # reason it is a better answer than "I can't show you" (20 Dec).
    rows: Dict[str, Dict[str, Any]] = {}
    costs: Dict[str, int] = {}
    fields: Dict[str, Any] = {
        "_id": 0, **{f"stockfish_analysis.move_evaluations.{f}": 1 for f in (
            "fen_before", "move", "move_number", "cp_loss", "is_opponent_move",
            "best_move", "candidates", "pv_after_played", "pv_after_best",
            # eval_before: the turning-move reader needs it, and it is read
            # over the whole game, not the plies before the one on screen.
            "eval_before")}}
    if isinstance(full, (int, float)) and full >= 1:
        fields["decryption_v5_data"] = {"$elemMatch": {
            "move_number": int(full),
            "is_user_move": bool(request.get("is_user_move", True))}}
    doc = await db.game_analyses.find_one(
        {"game_id": str(request.get("game_id"))}, fields)
    for m in ((doc or {}).get("stockfish_analysis") or {}).get("move_evaluations") or []:
        # Opponent moves carry no engine truth of his to read.
        if m.get("is_opponent_move") or not m.get("fen_before"):
            continue
        rows[str(m["fen_before"])] = m
        if isinstance(m.get("cp_loss"), (int, float)):
            costs[str(m["fen_before"])] = int(m["cp_loss"])

    # What the WHOLE game turned on. The same reader the story and the pick
    # use (student_evidence.turning_move), so all three name one move, and it
    # does not change with the ply on screen (coordinator, 21 Dec).
    every = ((doc or {}).get("stockfish_analysis") or {}).get("move_evaluations") or []
    colour = str(game.get("user_color") or "white")
    outcome = str(game.get("user_result") or game.get("result") or "")
    turning = None
    lost = None
    try:
        from services.student_evidence import turning_move, user_lost

        lost = user_lost({"user_color": colour, "result": outcome})
        turning = turning_move(every, colour, outcome)
    except Exception as exc:                               # noqa: BLE001
        logger.warning("coach chat: turning move unavailable: %s", exc)

    one = ((doc or {}).get("decryption_v5_data") or [None])[0] or {}
    card = one.get("caption")
    card_rule = one.get("rule_name")
    # The grade the CARD shows, so the chat is not a third grader. The word
    # in its own text first, then the tier it was built with. The analysis
    # row's `evaluation` is not used: it disagrees with the card both ways
    # (G-S03-28 m24 row 49cp "blunder" vs card 9039cp; G-S10-12 m33 row
    # "inaccuracy" where the card says blunder and mate).
    card_grade = (one.get("caption_severity_word") or one.get("severity")
                  or one.get("severity_canonical"))
    # The better move the card itself puts forward. A card that names one
    # cannot leave the chat calling the move good, and a card whose "better"
    # move is the move he played cannot make it worse.
    card_best = one.get("best_move_san")
    # Which move the card is ABOUT. The chat can land on another move of the
    # same game -- "Where did I lose this game?" answered about Bf4 while
    # holding move 24's card, and offered a mate that is not there (shot run,
    # 20 Dec) -- so the card travels with its own move's name.
    card_san = one.get("move_san")

    pos = coach_chat.position_from_game(game, ply=ply, costs=costs, tried=tried)
    if pos is None:
        raise HTTPException(status_code=404, detail="No moves to talk about")
    return (pos, rows, card, card_rule, card_grade, card_best, card_san,
            int(one.get("move_number") or 0) or None,
            one.get("is_user_move"), turning, lost)


@router.post("/chat")
@_trace_pwc_endpoint("POST /coach/play/chat", _pwc_get_db)
async def coach_chat_message(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """The student asks the coach something. services/coach_chat.py answers.

    Three boards, one coach. `session_id` is a game he is playing. `game_id`
    with `move_number` is a game he has finished and is reviewing: the board
    is walked here from the stored PGN, never taken from the page, and the
    game must be his. `tried` are moves he has pushed on the review board
    himself, each checked as legal. With none of them it is the same coach and
    no board. `history` is this conversation so far,
    [{"role": "user"|"coach", "content": "..."}].
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")

    from services import coach_chat

    session_id = request.get("session_id")
    game_id = request.get("game_id")
    message = str(request.get("message") or "").strip()
    if not message:
        raise HTTPException(status_code=400, detail="message is required")
    history = request.get("history")
    if not isinstance(history, list):
        history = []

    reviewed = reviewed_rows = card = card_rule = None
    card_grade = card_best = card_san = None
    card_number = card_is_his = turning = game_lost = None
    turning_known = False
    if game_id and not session_id:
        # Ask your coach on the game-review page is OFF until its answers pass
        # the bar (coordinator, 22 Dec: run 4 was 7 wrong in 110, and rerun 5
        # has not been run). 404, not 403: the page treats "not found" as
        # "this does not exist here" and renders nothing at all.
        if not ask_your_coach_on():
            raise HTTPException(status_code=404, detail="Not found")
        (reviewed, reviewed_rows, card, card_rule, card_grade, card_best,
         card_san, card_number, card_is_his, turning,
         game_lost) = await _reviewed_position(db, user, request)
        turning_known = True

    session_doc = None
    if session_id:
        session_doc = await db.coach_sessions.find_one(
            {"session_id": session_id},
            {"_id": 0, "user_id": 1, "status": 1, "current_fen": 1,
             "user_color": 1, "move_history": 1, "game_mode": 1})
        if not session_doc:
            raise HTTPException(status_code=404, detail="Session not found")
        if session_doc.get("user_id") != user.user_id:
            raise HTTPException(status_code=403, detail="Not your session")
        # He chose to play without the coach. The page hides the chat; this is
        # what makes it true. Same answer as _check_play_mode_gate.
        if session_doc.get("game_mode") == "play":
            raise HTTPException(status_code=403, detail="Play mode - no coaching")

    if coach_chat.too_many(user.user_id):
        # With no game on the board, "play a few moves" is the wrong advice.
        return {"success": True, "source": "limit",
                "response": coach_chat.limit_words(
                    in_a_game=session_doc is not None or reviewed is not None)}
    try:
        answer = await coach_chat.answer_student(
            db, user_id=user.user_id, question=message,
            session=session_doc, position=reviewed, reviewed=reviewed_rows,
            card=card, card_rule=card_rule, card_grade=card_grade,
            card_best=card_best, card_move=card_san,
            card_number=card_number, card_is_his=card_is_his,
            turning=turning, turning_known=turning_known,
            game_lost=game_lost, history=history)
    except Exception as e:
        logger.error(f"Error in coach chat: {e}")
        raise HTTPException(status_code=500, detail="The coach could not answer.")
    out = {"success": True, "response": answer["text"],
           "source": answer["source"], "subject": answer["subject"],
           "subject_san": answer.get("subject_san") or "",
           "link": answer.get("link")}
    if answer.get("link_label"):
        # The link is not a game ("Which game was it?" links his games list).
        out["link_label"] = answer["link_label"]
    if request.get("surface") == "home" and session_doc is None:
        # Ask your coach on Home 1: today's practice for the weakness the
        # answer names, and what coach memory keeps of it. Never raises.
        async def diagnostic_status():
            from routes.diagnostic import get_status
            return (await get_status(user)).get("status")

        out["next_step"] = await coach_chat.after_home_answer(
            db, user.user_id, answer, tz_name=str(request.get("tz") or "") or None,
            question=message, diagnostic_status=diagnostic_status)
    return out


async def _append_move_atomically(
    db,
    session_id: str,
    *,
    entry: Dict,
    fen_before: str,
    fen_after: str,
    expected_history_length: int,
    extra_set: Optional[Dict] = None,
) -> bool:
    """Append ONE move to a session, but only if nobody else moved meanwhile.

    Every writer used to do read-modify-write on the whole array:

        move_history = session_doc.get("move_history", [])   # read
        move_history.append({...})                            # modify
        {"$set": {"move_history": move_history}}              # write it ALL back

    Five sites did that, and THREE of them append a coach move --
    trigger_coach_move_endpoint, _apply_coach_move and
    _process_move_and_respond -- so two writers could resolve the same turn
    concurrently. The last writer won and silently discarded the other's move.

    Observed in a real game on 2026-09-10: the API returned coach_move "e5" and
    a FEN with the pawn on e5, while the stored history recorded "e6"; the board
    then resynced to e6, so a black pawn appeared to move backwards. The same
    game stored "dxe4" twice with byte-identical fen_before/fen_after. The HAR
    showed paired requests landing in the same millisecond four separate times.

    This replaces that with a compare-and-swap:

      * $push appends atomically, so no concurrent write can be lost.
      * current_fen must still equal the board this caller reasoned from.
      * move_history.<N> must not exist, i.e. the array is still exactly N long.

    Returns True if this caller's move landed. False means someone else already
    resolved this turn -- the caller must NOT treat its move as played; re-read
    the session and return the stored state instead.
    """
    condition: Dict[str, Any] = {
        "session_id": session_id,
        "current_fen": fen_before,
        f"move_history.{int(expected_history_length)}": {"$exists": False},
    }
    update: Dict[str, Any] = {
        "$push": {"move_history": entry},
        "$set": {"current_fen": fen_after, **(extra_set or {})},
    }
    result = await db.coach_sessions.update_one(condition, update)
    won = bool(result.modified_count)
    if not won:
        logger.info(
            "[move-cas] %s lost the race appending %s at index %s (fen_before=%s)",
            session_id[:8],
            entry.get("move"),
            expected_history_length,
            fen_before[:24],
        )
    return won


async def _insert_coach_message_once(db, doc: Dict) -> bool:
    """Insert one coach message, at most once per (session, type, move).

    The move pipeline is re-entrant: the client calls /v5/interactive-feedback
    several times per move, and each pass re-ran the warning inserts. On
    2026-09-10 one game produced the same Qxe6+ warning SIX times, the same a4
    warning five times, each with a slightly different cp figure as the async
    re-evaluations landed. To the player that reads as a coach shouting the
    same thing over and over and not agreeing with itself.

    Keying on the move (not the text) is deliberate: a later pass with a
    refined cp number must not create a second message.
    """
    key = {
        "session_id": doc.get("session_id"),
        "type": doc.get("type"),
        "move_san": doc.get("move_san"),
    }
    if not all(key.values()):
        await db.coach_messages.insert_one(doc)
        return True
    result = await db.coach_messages.update_one(
        key, {"$setOnInsert": doc}, upsert=True
    )
    return bool(result.upserted_id)


def _coach_evaluate_sync(current_fen: str, move: str):
    """Sync Stockfish eval for /evaluate. Run in a thread executor so it does NOT
    block the async event loop — a blocking eval was stalling the /state and
    /messages polls (HAR showed 3s poll waits = pure queuing behind the eval), which
    is what made the coach move feel slow. 2026-06-24.

    Returns (eval_before, eval_after, best_move_san, best_line_san, punishment_line).
    """
    # This helper runs in a thread executor, so it does NOT inherit the caller's
    # function-local imports. 455b1a60 (2026-06-24) extracted this body out of
    # evaluate_coach_play_move and left `from stockfish_service import
    # StockfishEngine` behind in that function's scope, so every call raised
    # NameError. The caller catches Exception and logs a warning, so the guardian
    # silently ran with eval_before/eval_after = None -- blind -- for 78 days.
    from stockfish_service import StockfishEngine

    eval_before = eval_after = None
    best_move_san = None
    best_line_san = []
    punishment_line = []
    engine = StockfishEngine()
    engine.start()
    try:
        board_before = chess.Board(current_fen)
        eval_before_cp, best_move_obj, best_line_san = engine.analyse_full(
            board_before, depth=12, pv_length=6)
        eval_before = eval_before_cp / 100.0
        if best_move_obj:
            best_move_san = board_before.san(best_move_obj)
        chess_move = board_before.parse_san(move)
        board_after = board_before.copy()
        board_after.push(chess_move)
        eval_after_cp, _, punishment_line = engine.analyse_full(
            board_after, depth=12, pv_length=4)
        eval_after = eval_after_cp / 100.0
    finally:
        engine.stop()
    return eval_before, eval_after, best_move_san, best_line_san, punishment_line


@router.post("/evaluate")
async def evaluate_coach_play_move(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """
    Evaluate a move BEFORE making it - Pre-Move Guardian.
    
    Stop bad moves before they happen.
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    
    import chess
    from stockfish_service import StockfishEngine
    
    session_id = request.get("session_id")
    move = request.get("move")
    
    if not session_id:
        raise HTTPException(status_code=400, detail="session_id is required")
    if not move:
        raise HTTPException(status_code=400, detail="move is required")
    
    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        session_doc = await db.play_sessions.find_one({"session_id": session_id})
    
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")
    if session_doc.get("status") != "active":
        raise HTTPException(status_code=400, detail="Session not active")
    
    current_fen = session_doc.get("current_fen")
    user_color = session_doc.get("user_color")
    
    eval_before = None
    eval_after = None
    best_move_san = None
    best_line_san = []
    punishment_line = []
    guardian_engine_available = True

    try:
        # Run the Stockfish work in a thread so it does NOT block the async event
        # loop — otherwise concurrent /state and /messages polls stall behind it
        # (the real "coach move slow"). 2 analyses (analyse_full), depth 12. 2026-06-24.
        import asyncio as _asyncio
        loop = _asyncio.get_event_loop()
        eval_before, eval_after, best_move_san, best_line_san, punishment_line = \
            await loop.run_in_executor(None, _coach_evaluate_sync, current_fen, move)

    except Exception as e:
        # Without an engine eval the guardian falls back to heuristics and, in
        # practice, never intervenes -- it is blind, not lenient. This was a
        # warning for 78 days while every user played unguarded, so it is an
        # error and it is reported in the response.
        guardian_engine_available = False
        logger.error(
            "Stockfish evaluation failed; PRE-MOVE GUARDIAN IS BLIND for this "
            "move (session=%s move=%s): %s",
            session_id, move, e, exc_info=True,
        )

    from coach_play.pre_move_guardian import PreMoveGuardian

    guardian = PreMoveGuardian(session_doc.get("remaining_interventions", 3))
    guardian_result = guardian.evaluate_move(
        fen=current_fen,
        move_san=move,
        user_color=user_color,
        stockfish_eval_before=eval_before,
        stockfish_eval_after=eval_after
    )

    result = guardian_result.to_dict()
    result["remaining_interventions"] = session_doc.get("remaining_interventions", 3)
    # Honest provenance: say when this verdict was reached without an engine, so
    # "no intervention" can never again be mistaken for "the move is fine".
    result["engine_available"] = guardian_engine_available

    details = result.get("details", {})
    if details.get("good_trade"):
        result["good_trade"] = True
    elif details.get("stockfish_approved"):
        result["stockfish_approved"] = True

    # Add engine analysis for the "Think Again" popup
    if result.get("should_intervene"):
        cp_loss = round((eval_before - eval_after) * 100) if eval_before is not None and eval_after is not None else 0
        # Flip for black
        if user_color == "black":
            cp_loss = -cp_loss

        # Categorize the mistake
        risk_type = result.get("risk_type", "")
        if risk_type in ("hanging_piece", "material_loss"):
            mistake_category = "one_move_blunder"
        elif risk_type in ("blunder_into_tactic",):
            mistake_category = "tactical_miss"
        elif risk_type in ("ignore_threat",):
            mistake_category = "threat_blindness"
        elif cp_loss > 200:
            mistake_category = "calculation_error"
        else:
            mistake_category = "positional_mistake"

        result["analysis"] = {
            "best_move": best_move_san,
            "best_line": best_line_san,  # e.g. ["Bc4", "Nf6", "d3", "Bc5"]
            "punishment_line": punishment_line,  # What opponent does after your bad move
            "cp_loss": cp_loss,
            "eval_before": round(eval_before, 1) if eval_before is not None else None,
            "eval_after": round(eval_after, 1) if eval_after is not None else None,
            "mistake_category": mistake_category,
        }

        # CoachPlaySidebar renders guardianIntervention.alternative_moves and
        # nothing else -- it never reads analysis.best_move. But
        # _suggest_alternatives only handles HANGING_PIECE and IGNORE_THREAT,
        # so a MATERIAL_LOSS intervention -- now the most common kind, since
        # catastrophic losses finally reach CRITICAL -- arrived with an empty
        # list. The coach would stop the player and offer nothing. Seed it
        # from the engine best move we already computed above.
        if not result.get("alternative_moves") and best_move_san:
            result["alternative_moves"] = [best_move_san]

    return result


@router.post("/move/confirm")
async def confirm_risky_move(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """Atomically commit a warned move and continue the game."""
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")

    session_id = request.get("session_id")
    move = request.get("move")
    risk_level = request.get("risk_level", "medium")
    try:
        interruption_duration_ms = max(
            0, min(1_800_000, int(request.get("interruption_duration_ms") or 0))
        )
    except (TypeError, ValueError):
        interruption_duration_ms = 0

    if not session_id:
        raise HTTPException(status_code=400, detail="session_id is required")
    if not move:
        raise HTTPException(status_code=400, detail="move is required")

    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")
    coach_moving = await _coach_is_moving_answer(session_doc, move)
    if coach_moving is not None:
        return coach_moving

    time_spent = request.get("time_spent", 0)
    try:
        current_fen = session_doc.get("current_fen")
        board = chess.Board(current_fen)
        chess_move = board.parse_san(move)
        board.push(chess_move)
        fen_after_user = board.fen()

        move_history = session_doc.get("move_history", [])
        move_number = len([m for m in move_history if m.get("by") == "player"]) + 1
        action_revision = int(session_doc.get("action_revision") or 0) + 1
        game_over = board.is_game_over()
        result = None
        if game_over:
            result = "win" if board.is_checkmate() else "draw"

        _confirmed_entry = {
            "move": move,
            "uci": chess_move.uci(),
            "by": "player",
            "fen_before": current_fen,
            "fen_after": fen_after_user,
            "time_spent": time_spent,
            "risk_acknowledged": risk_level,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        extra_set = {
            "coach_move_pending": not game_over,
            "action_revision": action_revision,
        }
        is_unified = session_doc.get("experience_version") == "unified_v1"
        if is_unified and move_number == 1:
            extra_set["unified_journey.first_move_at"] = (
                datetime.now(timezone.utc).isoformat()
            )
        if game_over:
            extra_set.update({
                "status": "completed",
                "result": result,
                "ended_at": datetime.now(timezone.utc).isoformat(),
            })
            if is_unified:
                extra_set["unified_journey.completed_at"] = (
                    datetime.now(timezone.utc).isoformat()
                )
                extra_set["unified_journey.completion_result"] = result

        committed = await _append_move_atomically(
            db,
            session_id,
            entry=_confirmed_entry,
            fen_before=current_fen,
            fen_after=fen_after_user,
            expected_history_length=len(move_history),
            extra_set=extra_set,
        )
        if not committed:
            latest = await db.coach_sessions.find_one(
                {"session_id": session_id},
                {"_id": 0, "current_fen": 1, "move_history": {"$slice": -1},
                 "remaining_interventions": 1, "coach_move_pending": 1,
                 "status": 1, "result": 1},
            )
            latest_move = ((latest or {}).get("move_history") or [{}])[-1]
            if (
                latest_move.get("by") == "player"
                and latest_move.get("move") == move
                and latest_move.get("fen_before") == current_fen
            ):
                return {
                    "success": True,
                    "idempotent": True,
                    "user_move_recorded": True,
                    "move": move,
                    "intervention_consumed": True,
                    "remaining_interventions": (latest or {}).get(
                        "remaining_interventions", 0
                    ),
                    "current_fen": (latest or {}).get("current_fen"),
                    "awaiting_coach": bool(
                        (latest or {}).get("coach_move_pending")
                    ),
                    "game_over": (latest or {}).get("status") == "completed",
                    "result": (latest or {}).get("result"),
                }
            raise HTTPException(
                status_code=409,
                detail="The position changed before this move could be committed.",
            )

        move_history.append(_confirmed_entry)
        remaining = max(
            0, int(session_doc.get("remaining_interventions", 3)) - 1
        )
        await db.coach_sessions.update_one(
            {"session_id": session_id},
            {
                "$set": {"remaining_interventions": remaining},
                "$push": {"guardian_overrides": {
                    "move": move,
                    "risk_level": risk_level,
                    "interruption_duration_ms": interruption_duration_ms,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                }},
            },
        )
        if is_unified:
            move_key = f"{len(move_history) - 1}:{chess_move.uci()}"
            await db.coach_sessions.update_one(
                {"session_id": session_id, "coaching_decisions.move_key": move_key},
                {"$set": {
                    "coaching_decisions.$.move_committed_at": datetime.now(
                        timezone.utc
                    ).isoformat(),
                    "coaching_decisions.$.resolved_at": datetime.now(
                        timezone.utc
                    ).isoformat(),
                    "coaching_decisions.$.outcome": "overridden",
                    "coaching_decisions.$.interruption_duration_ms": (
                        interruption_duration_ms
                    ),
                }},
            )

        # Confirmation is a complete commit path, not a logging prelude to
        # /move. It must schedule the same opponent turn as a normal move.
        import asyncio
        user_rating = int(session_doc.get("user_rating") or 1200)
        user_color = str(session_doc.get("user_color") or "white")
        is_play_mode = session_doc.get("game_mode") == "play"
        if is_unified:
            asyncio.create_task(
                _process_move_and_respond(
                    session_id=session_id,
                    user_move=move,
                    fen_before=current_fen,
                    fen_after_user=fen_after_user,
                    user_rating=user_rating,
                    user_color=user_color,
                    move_number=move_number,
                    game_over=game_over,
                    expected_action_revision=action_revision,
                )
            )
        elif not is_play_mode:
            asyncio.create_task(
                _process_move_and_respond(
                    session_id=session_id,
                    user_move=move,
                    fen_before=current_fen,
                    fen_after_user=fen_after_user,
                    user_rating=user_rating,
                    user_color=user_color,
                    move_number=move_number,
                    game_over=game_over,
                    expected_action_revision=action_revision,
                )
            )
        elif not game_over:
            asyncio.create_task(
                _play_mode_coach_move(
                    session_id=session_id,
                    fen_after_user=fen_after_user,
                    user_rating=user_rating,
                )
            )

        return {
            "success": True,
            "user_move_recorded": True,
            "move": move,
            "intervention_consumed": True,
            "remaining_interventions": remaining,
            "current_fen": fen_after_user,
            "awaiting_coach": not game_over,
            "game_over": game_over,
            "result": result,
        }
    except HTTPException:
        raise
    except (ValueError, chess.InvalidMoveError, chess.IllegalMoveError) as exc:
        raise HTTPException(status_code=400, detail="Move is not legal here.") from exc
    except Exception as e:
        logger.error(f"[GUARDIAN] Move execution after confirm failed: {e}")
        raise HTTPException(
            status_code=500,
            detail="The move was not committed. Please try again.",
        ) from e




# ========================================
# OPENING TEACHING ENDPOINTS
# ========================================

@router.post("/trap/dismiss")
async def dismiss_trap_warning(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """
    User clicked 'I understand' on a trap warning — mark it as known.
    Stores the trap in coach_memory so we don't warn about this trap again
    for this user, and returns to the game.

    Body:
    - session_id: Current game session
    - trap_id: ID of the trap being dismissed
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")

    session_id = request.get("session_id")
    trap_id = request.get("trap_id")
    if not session_id or not trap_id:
        raise HTTPException(status_code=400, detail="session_id and trap_id required")

    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")

    # Record trap attempt in skill progress.
    #
    # "I understand" records:
    #   1. The individual trap (by trap_id) — old behavior, individual tracking
    #   2. The matching Engine 2 trap_set skill (if any) — so the set graduates
    #
    # trap_set graduates on 1 seen + 1 correct, so one "I understand" click
    # on any trap in the set counts as both the seen AND correct signal.
    try:
        from services.coach_memory import (
            get_or_create_memory, record_skill_attempt, _memory_to_doc
        )
        memory = await get_or_create_memory(db, user.user_id)

        # Acknowledging a warning proves exposure, not recognition or recall.
        record_skill_attempt(memory, trap_id, "trap", "seen")

        # (2) trap_set at the Engine 2 level — look up which set this trap belongs to.
        # trap_id is the opening key (e.g. "italian-game", from TRAP_LIBRARY), or it might
        # be a trap name. We match against the tree's trap_set nodes by content_ref.
        try:
            from services.engine2_skill_builder import list_skills_by_kind, get_skill_node
            session_doc = session_doc or await db.coach_sessions.find_one({"session_id": session_id})
            opening_key = (session_doc or {}).get("detected_opening") or (session_doc or {}).get("opening_to_teach")
            # Normalize to hyphen-style used by TRAP_LIBRARY (italian-game not italian_game)
            candidates = {
                (opening_key or "").replace("_", "-"),
                (opening_key or "").replace("-", "_"),
                trap_id.split(":")[0] if ":" in trap_id else None,
                trap_id,
            }
            matched_set_skill = None
            for sid in list_skills_by_kind("trap_set"):
                node = get_skill_node(sid) or {}
                if node.get("content_ref") in candidates:
                    matched_set_skill = sid
                    break
            if matched_set_skill:
                record_skill_attempt(memory, matched_set_skill, "trap_set", "seen")
                logger.info(f"[TRAP] matched trap_set skill {matched_set_skill} — recorded seen")
        except Exception as _e2:
            logger.debug(f"[TRAP] trap_set lookup non-fatal: {_e2}")

        await db.coach_memory.update_one(
            {"user_id": user.user_id},
            {"$set": _memory_to_doc(memory)},
            upsert=True,
        )
        logger.info(f"[TRAP] User {user.user_id} dismissed {trap_id} — recorded as correct attempt")
    except Exception as e:
        logger.warning(f"Failed to record trap dismissal: {e}")

    # Clear the trap warning from session
    await db.coach_sessions.update_one(
        {"session_id": session_id},
        {"$set": {"trap_warning_dismissed": trap_id}},
    )

    return {"success": True, "message": "Noted. You know this one."}


@router.post("/teaching/start")
async def start_teaching(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """
    Start an interactive lesson during the game.

    Body:
    - session_id: Current game session
    - lesson_type: "learn_trap" | "learn_main_line" | "trap" | "endgame"
    - trap_key: (for lesson_type=trap) Key of the trap to practice
    - category: (for lesson_type=endgame) Endgame category
    - lesson_key: (for lesson_type=endgame) Specific lesson
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    
    from services.teaching_engine import start_lesson
    
    session_id = request.get("session_id")
    lesson_type = request.get("lesson_type", "learn_trap")
    
    if not session_id:
        raise HTTPException(status_code=400, detail="session_id is required")
    
    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")
    
    result = await start_lesson(db, session_id, user.user_id, lesson_type, request)
    
    if result.get("error"):
        raise HTTPException(status_code=400, detail=result["error"])
    
    return result


@router.post("/teaching/move")
async def process_teaching_move(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """
    Process a move during any teaching mode (opening, trap, endgame).
    Dispatches to the correct handler based on session's lesson_type.
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    
    from services.teaching_engine import process_lesson_move
    
    session_id = request.get("session_id")
    move = request.get("move")
    
    if not session_id:
        raise HTTPException(status_code=400, detail="session_id is required")
    if not move:
        raise HTTPException(status_code=400, detail="move is required")
    
    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")
    
    result = await process_lesson_move(db, session_id, move)
    
    if result.get("error"):
        raise HTTPException(status_code=400, detail=result["error"])
    
    return result


@router.post("/teaching/exit")
async def exit_teaching_mode(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """
    Exit any teaching mode and optionally restore the game.
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    
    from services.teaching_engine import exit_lesson
    
    session_id = request.get("session_id")
    choice = request.get("choice", "continue_game")
    
    if not session_id:
        raise HTTPException(status_code=400, detail="session_id is required")
    
    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")
    
    result = await exit_lesson(db, session_id, choice)
    
    if result.get("error"):
        raise HTTPException(status_code=400, detail=result["error"])
    
    return result


@router.post("/teaching/skip")
async def skip_opening_offer(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """
    Skip the opening teaching offer (user chose "Just play").
    
    Body:
    - session_id: Current game session
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    
    session_id = request.get("session_id")
    
    if not session_id:
        raise HTTPException(status_code=400, detail="session_id is required")
    
    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")
    
    await db.coach_sessions.update_one(
        {"session_id": session_id},
        {"$set": {"opening_offer_shown": True}}
    )
    
    return {"success": True, "message": "Got it! Let's play on."}


@router.get("/teaching/catalog")
async def get_teaching_catalog(
    user: User = Depends(get_current_user)
):
    """Return all available lesson types for the lesson picker UI."""
    from services.teaching_engine import get_lesson_catalog
    return get_lesson_catalog()


@router.post("/escape-squares/check")
async def check_escape_squares(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """
    Check if the current position is a good moment for escape squares quiz.

    Body:
    - session_id: Current game session
    - fen: (optional) Override FEN. If not provided, uses session's current_fen.

    Returns:
    - has_quiz: bool
    - quiz: Quiz data if has_quiz is True
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")

    from services.escape_squares_service import is_escape_squares_teaching_moment

    session_id = request.get("session_id")
    if not session_id:
        raise HTTPException(status_code=400, detail="session_id is required")

    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")

    fen = request.get("fen") or session_doc.get("current_fen")
    user_color = session_doc.get("user_color", "white")

    if not fen:
        return {"has_quiz": False}

    # DISABLED 2026-06-26 (Coach Conductor LAW 1: state, never ask). The escape-
    # squares quiz ("how many escape squares does the king have?") is a quiz; the
    # coach states what's on the board instead. docs/pwc_coach_conductor_scope.md.
    return {"has_quiz": False}


@router.post("/escape-squares/answer")
async def answer_escape_squares(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """
    Validate user's answer to the escape squares quiz.

    Body:
    - session_id: Current game session
    - answer: int (user's count of escape squares)
    - quiz_data: The quiz object returned from /escape-squares/check

    Returns:
    - result: Validation result with feedback message
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")

    from services.escape_squares_service import validate_escape_squares_answer

    session_id = request.get("session_id")
    answer = request.get("answer")
    quiz_data = request.get("quiz_data")

    if session_id is None or answer is None or quiz_data is None:
        raise HTTPException(status_code=400, detail="session_id, answer, and quiz_data are required")

    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")

    result = validate_escape_squares_answer(quiz_data, int(answer))

    # Track quiz results in session for stats
    await db.coach_sessions.update_one(
        {"session_id": session_id},
        {"$push": {"escape_square_quizzes": {
            "correct": result["correct"],
            "user_answer": int(answer),
            "correct_answer": result["correct_answer"],
            "fen": session_doc.get("current_fen"),
        }}}
    )

    return {"result": result}


@router.post("/predict-move/offer")
async def predict_move_offer(request: Dict = Body(...), user: User = Depends(get_current_user)):
    """Called by the frontend right AFTER /move (which already applied + returned the coach's reply) and
    BEFORE that reply is revealed on the board. Reads the coach's JUST-PLAYED move from move_history (so
    it is the exact move /move applied — no recompute), decides whether a prediction should fire, and if
    so returns 2-3 options (the coach move + decoys, without saying which) + stores pending_prediction.

    /move itself is UNTOUCHED. Fully fail-open: any problem returns {has_prediction: False} so a game
    never blocks on a prediction. The coach move is NOT returned here (the frontend gets it from /answer
    after guessing), so the answer can't be read off the network. See docs/predict_coach_move_scope.md."""
    global db
    import asyncio
    import chess
    import chess.engine
    from services.predict_coach_move import should_fire, build_options, difficulty_for
    from stockfish_service import STOCKFISH_PATH
    try:
        session_id = request.get("session_id")
        if not session_id:
            return {"has_prediction": False}
        session_doc = await db.coach_sessions.find_one({"session_id": session_id})
        if not session_doc or session_doc.get("user_id") != user.user_id:
            return {"has_prediction": False}
        mh = session_doc.get("move_history") or []
        if not mh or not isinstance(mh[-1], dict) or mh[-1].get("by") != "coach":
            return {"has_prediction": False}
        coach_move = mh[-1].get("move")
        fen_before = mh[-1].get("fen_before")
        if not coach_move or not fen_before:
            return {"has_prediction": False}
        rating = session_doc.get("user_rating", 1200)
        board = chess.Board(fen_before)

        def _multipv(fen, n=5):
            b = chess.Board(fen)
            out = []
            try:
                with chess.engine.SimpleEngine.popen_uci(STOCKFISH_PATH) as eng:
                    for info in eng.analyse(b, chess.engine.Limit(time=0.4), multipv=n):
                        pv = info.get("pv")
                        if pv:
                            out.append((b.san(pv[0]), info["score"].pov(b.turn).score(mate_score=10000)))
            except Exception as e:
                logger.warning(f"[predict-offer] multipv failed: {e}")
            return out

        multipv = await asyncio.to_thread(_multipv, fen_before, 5)
        if not multipv:
            return {"has_prediction": False}
        rank = next((i + 1 for i, (s, _) in enumerate(multipv) if s == coach_move), None)
        if not should_fire(rank, board.legal_moves.count(),
                           session_doc.get("predictions_this_game", 0), rating):
            return {"has_prediction": False}
        options = build_options(multipv, coach_move, rating)
        if not options or coach_move not in options:
            return {"has_prediction": False}
        await db.coach_sessions.update_one(
            {"session_id": session_id},
            {"$set": {"pending_prediction": {
                "coach_move": coach_move, "fen_before": fen_before,
                "options": options, "difficulty": difficulty_for(rating),
            }}},
        )
        return {"has_prediction": True, "options": options, "fen_before": fen_before,
                "prompt": "What do you think I'll play?"}
    except Exception as e:
        logger.warning(f"[predict-offer] non-fatal: {e}")
        return {"has_prediction": False}


@router.post("/predict-move/answer")
async def predict_move_answer(request: Dict = Body(...), user: User = Depends(get_current_user)):
    """Record the guess; return hit/miss + the coach's actual move + the reveal text. Does NOT apply the
    move — the frontend then calls /trigger-coach-move, which applies the stored pending move (same one)."""
    global db
    from services.predict_coach_move import prediction_log_row

    session_id = request.get("session_id")
    guessed = request.get("guessed_move")
    if not session_id or guessed is None:
        raise HTTPException(status_code=400, detail="session_id and guessed_move are required")
    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")
    pending = session_doc.get("pending_prediction")
    if not pending:
        raise HTTPException(status_code=400, detail="No pending prediction")

    coach_move = pending["coach_move"]
    fen_before = pending.get("fen_before") or pending.get("fen")
    move_history = session_doc.get("move_history", [])
    try:
        reveal = get_coach_move_explanation(coach_move, fen_before, "", len(move_history) // 2, move_history)
    except Exception:
        reveal = ""
    row = prediction_log_row(
        session_id=session_id, user_id=user.user_id, move_number=len(move_history) // 2 + 1,
        fen_before=fen_before, options=pending.get("options", []), coach_move=coach_move,
        guessed_move=guessed, rating=session_doc.get("user_rating", 1200),
        difficulty=pending.get("difficulty"), fired_reason="top3_cap",
        ts=datetime.now(timezone.utc).isoformat(),
    )
    await db.move_predictions.insert_one(dict(row))
    # Count this prediction toward the per-game cap. Do NOT clear pending here — /trigger-coach-move
    # reads it to apply the SAME move, then clears it. (Logging only; the move is applied on reveal.)
    await db.coach_sessions.update_one(
        {"session_id": session_id}, {"$inc": {"predictions_this_game": 1}}
    )
    return {"correct": guessed == coach_move, "coach_move": coach_move, "reveal": reveal}


@router.post("/rate-move/log")
async def rate_move_log(request: Dict = Body(...), user: User = Depends(get_current_user)):
    """Log a self-rating guess (the student graded their OWN move before the verdict was shown). LOG ONLY
    — the actual quality was already computed by the V5 feedback; this records {guessed, actual, correct}
    to move_self_ratings, the student model's second evidence interface (alongside move_predictions).
    Fully fail-open: any problem returns {ok: False} and never raises. See docs/rate_your_move_scope.md."""
    global db
    from services.rate_your_move import rating_correct
    try:
        session_id = request.get("session_id")
        if not session_id:
            return {"ok": False}
        session_doc = await db.coach_sessions.find_one(
            {"session_id": session_id}, {"user_id": 1, "user_rating": 1, "move_history": 1}
        )
        if not session_doc or session_doc.get("user_id") != user.user_id:
            return {"ok": False}
        guessed = request.get("guessed_quality")
        actual = request.get("actual_quality")
        mh = session_doc.get("move_history") or []
        correct = rating_correct(guessed, actual)
        await db.move_self_ratings.insert_one({
            "session_id": session_id,
            "user_id": user.user_id,
            "move_number": (len(mh) + 1) // 2,
            "fen_before": request.get("fen_before"),
            "played_move": request.get("played_move"),
            "options": request.get("options", []),
            "guessed_quality": guessed,
            "actual_quality": actual,
            "correct": correct,
            "rating": session_doc.get("user_rating", 1200),
            "ts": datetime.now(timezone.utc).isoformat(),
        })
        return {"ok": True, "correct": correct}
    except Exception as e:
        logger.warning(f"[rate-move] log failed (non-fatal): {e}")
        return {"ok": False}


@router.get("/rate-move/calibration")
async def rate_move_calibration(user: User = Depends(get_current_user)):
    """Self-rating calibration — the first CONSUMER of move_self_ratings
    (2026-07-14). Until now the student model's self-grades were write-only:
    collected on every Rate-Your-Move answer, read by nothing. This turns them
    into the calibration insight: how often the student's own verdict matches
    the engine's, and the blindspot rate — real mistakes/blunders the student
    graded as 'Good'. Gated on >=10 rated moves so small samples never render.
    Fail-open: errors return {available: False}."""
    global db
    MIN_RATINGS = 10
    try:
        rows = await db.move_self_ratings.find(
            {"user_id": user.user_id},
            {"_id": 0, "guessed_quality": 1, "actual_quality": 1, "correct": 1},
        ).to_list(2000)

        total = len(rows)
        if total < MIN_RATINGS:
            return {"available": False, "total": total, "needed": MIN_RATINGS}

        from services.rate_your_move import quality_bucket
        accurate = sum(1 for r in rows if r.get("correct"))
        real_mistakes = [r for r in rows
                         if quality_bucket(r.get("actual_quality")) == "mistake_blunder"]
        blind = sum(1 for r in real_mistakes
                    if (r.get("guessed_quality") or "").lower() == "good")
        good_moves = [r for r in rows
                      if quality_bucket(r.get("actual_quality")) == "good"]
        harsh = sum(1 for r in good_moves
                    if (r.get("guessed_quality") or "").lower() == "mistake_blunder")

        return {
            "available": True,
            "total": total,
            "accuracy_pct": round(100 * accurate / total),
            "blindspot_pct": round(100 * blind / len(real_mistakes)) if real_mistakes else None,
            "blindspot_count": blind,
            "real_mistakes_rated": len(real_mistakes),
            "harsh_pct": round(100 * harsh / len(good_moves)) if good_moves else None,
        }
    except Exception as e:
        logger.warning(f"[rate-move] calibration failed (non-fatal): {e}")
        return {"available": False, "error": True}


@router.get("/opening-plan")
async def get_opening_plan(
    session_id: str,
    user: User = Depends(get_current_user)
):
    """
    Get opening guidance for the current position.
    
    Returns opening name, main ideas, and suggestions.
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    
    from services.opening_library_service import get_opening_for_position, get_opening_name
    
    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")
    
    current_fen = session_doc.get("current_fen")
    
    opening = get_opening_for_position(current_fen)
    
    lichess_name = ""
    try:
        lichess_name = await get_opening_name(current_fen)
    except Exception:
        pass
    
    if opening:
        return {
            "success": True,
            "opening_name": opening.name,
            "lichess_name": lichess_name,
            "main_ideas": opening.main_ideas,
            "key_squares": opening.key_squares,
            "typical_mistakes": opening.typical_mistakes,
            "simple_explanation": opening.simple_explanation,
            "eco_codes": opening.eco_codes,
        }
    elif lichess_name:
        return {
            "success": True,
            "opening_name": lichess_name,
            "lichess_name": lichess_name,
            "main_ideas": [
                "Develop your knights and bishops",
                "Control the center",
                "Castle to protect your king"
            ],
            "key_squares": [],
            "typical_mistakes": [],
            "simple_explanation": f"This is the {lichess_name}. Focus on development and king safety.",
            "eco_codes": [],
        }
    else:
        return {
            "success": True,
            "opening_name": None,
            "lichess_name": None,
            "main_ideas": [
                "Develop your pieces",
                "Control the center",
                "Keep your king safe"
            ],
            "key_squares": [],
            "typical_mistakes": [],
            "simple_explanation": "Focus on basic opening principles.",
            "eco_codes": [],
        }



@router.post("/trigger-coach-move")
async def trigger_coach_move_endpoint(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """
    Trigger the coach to make a move when it's their turn.
    
    Used when resuming a game that was interrupted during coach's turn.
    
    Body:
    - session_id: Current game session
    
    Returns:
    - success: bool
    - coach_move: The move played by coach (if successful)
    - current_fen: Updated position
    - is_player_turn: Should now be True
    """
    global db
    import chess
    
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    
    session_id = request.get("session_id")
    
    if not session_id:
        raise HTTPException(status_code=400, detail="session_id is required")
    
    # Get session
    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")
    if session_doc.get("status") != "active":
        raise HTTPException(status_code=400, detail="Session not active")
    
    # Check if it's actually coach's turn
    current_fen = session_doc.get("current_fen")
    user_color = session_doc.get("user_color")
    
    try:
        board = chess.Board(current_fen)
    except ValueError:
        raise HTTPException(status_code=400, detail="Invalid board position")
    
    is_white_turn = board.turn == chess.WHITE
    is_player_turn = (is_white_turn and user_color == "white") or (not is_white_turn and user_color == "black")
    
    if is_player_turn:
        return {
            "success": True,
            "message": "It's already your turn!",
            "current_fen": current_fen,
            "is_player_turn": True
        }

    # A reconnect must not switch a unified session back onto the legacy
    # opponent/message path. Resume through the same quiet controller used by
    # the original move request, then report the stored board truth.
    if session_doc.get("experience_version") == "unified_v1":
        move_history = session_doc.get("move_history") or []
        last_player_move = next(
            (
                item.get("move")
                for item in reversed(move_history)
                if item.get("by") == "player" and item.get("move")
            ),
            "",
        )
        await _unified_coach_turn(
            session_id=session_id,
            user_move=last_player_move,
            fen_after_user=current_fen,
            user_rating=int(session_doc.get("user_rating") or 1200),
            move_number=sum(1 for item in move_history if item.get("by") == "player"),
            game_over=False,
            expected_action_revision=int(session_doc.get("action_revision") or 0),
        )
        latest = await db.coach_sessions.find_one(
            {"session_id": session_id},
            {"_id": 0, "current_fen": 1, "move_history": 1},
        ) or {}
        latest_history = latest.get("move_history") or []
        latest_move = latest_history[-1] if latest_history else {}
        latest_fen = latest.get("current_fen") or current_fen
        latest_board = chess.Board(latest_fen)
        latest_is_white_turn = latest_board.turn == chess.WHITE
        latest_is_player_turn = (
            latest_is_white_turn and user_color == "white"
        ) or (
            not latest_is_white_turn and user_color == "black"
        )
        return {
            "success": latest_is_player_turn,
            "coach_move": (
                latest_move.get("move")
                if latest_move.get("by") == "coach"
                else None
            ),
            "current_fen": latest_fen,
            "is_player_turn": latest_is_player_turn,
            "message": None,
        }
    
    # It's coach's turn - make a move
    from coach_play.coach_opponent import CoachOpponent
    
    try:
        user_rating = session_doc.get("user_rating", 1200)
        # If a prediction was just answered for THIS position, apply the same pending move (don't
        # re-compute — it must match what was predicted). See predict_coach_move / defer-at-source.
        _pend = session_doc.get("pending_prediction")
        if _pend and _pend.get("fen_before") == current_fen and _pend.get("coach_move"):
            coach_move = _pend["coach_move"]
            await db.coach_sessions.update_one(
                {"session_id": session_id}, {"$unset": {"pending_prediction": ""}}
            )
        else:
            coach = CoachOpponent(user_rating=user_rating)
            # Get coach's move using FEN - returns SAN notation
            from coach_play.coach_opponent import session_history_to_uci
            coach_move = await coach.get_move(
                current_fen,
                session_history_to_uci(
                    session_doc.get("move_history", []), current_fen
                ),
            )

        if not coach_move:
            raise HTTPException(status_code=500, detail="Coach couldn't find a move")
        
        # Parse move - could be SAN or UCI
        try:
            # Try parsing as SAN first (most likely)
            chess_move = board.parse_san(coach_move)
            coach_move_san = coach_move
            coach_move_uci = chess_move.uci()
        except ValueError:
            # Try parsing as UCI
            try:
                chess_move = board.parse_uci(coach_move)
                coach_move_san = board.san(chess_move)
                coach_move_uci = coach_move
            except ValueError:
                raise HTTPException(status_code=500, detail=f"Invalid move format: {coach_move}")
        
        # Make the move
        board.push(chess_move)
        new_fen = board.fen()
        
        # Update session. Three paths can append a coach move for one turn, so
        # this is a compare-and-swap, not a read-modify-write: if another path
        # already resolved this turn we must return ITS move, never overwrite it
        # with ours. See _append_move_atomically.
        move_history = session_doc.get("move_history", [])
        move_number = len(move_history) + 1

        landed = await _append_move_atomically(
            db,
            session_id,
            entry={
                "move": coach_move_san,
                "uci": coach_move_uci,
                "by": "coach",
                "move_number": move_number,
                "fen_before": current_fen,
                "fen_after": new_fen,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            },
            fen_before=current_fen,
            fen_after=new_fen,
            expected_history_length=len(move_history),
            extra_set=apply_game_over_to_update(
                board,
                {
                    "coach_move_pending": False,
                    "last_coach_move": {
                        "move": coach_move_san,
                        "san": coach_move_san,
                        "uci": coach_move_uci,
                        "explanation": get_coach_move_explanation(coach_move_san, current_fen),
                    },
                    # the coach just moved, so a mate here is the USER mated
                    "_user_is_mated": True,
                },
                session_doc,
            ),
        )
        if not landed:
            # Another writer played this turn. Report the stored truth rather
            # than the move we computed, so the client and the database can
            # never disagree about what the coach played.
            latest = await db.coach_sessions.find_one(
                {"session_id": session_id},
                {"_id": 0, "current_fen": 1, "move_history": 1, "last_coach_move": 1},
            ) or {}
            stored = (latest.get("move_history") or [])
            stored_last = stored[-1] if stored else {}
            return {
                "success": True,
                "coach_move": stored_last.get("move"),
                "current_fen": latest.get("current_fen"),
                "is_player_turn": True,
                "already_resolved": True,
            }

        # SSE: notify any connected EventSource subscriber
        publish_session_event(session_id, {
            "type": "coach_turn_ready",
            "move": coach_move_san,
            "fen": new_fen,
        })

        # Add a coach message
        await db.coach_messages.insert_one({
            "session_id": session_id,
            "type": "coach",
            "message": f"I played {coach_move_san}. Your turn!",
            "trigger": "resume_coach_move",
            "move": coach_move_san,
            "move_number": move_number,
            "created_at": datetime.now(timezone.utc),
            "read": False
        })
        
        return {
            "success": True,
            "coach_move": coach_move_san,
            "current_fen": new_fen,
            "is_player_turn": True,
            "message": f"Coach played {coach_move_san}. Your turn!"
        }
        
    except Exception as e:
        logger.error(f"Error triggering coach move: {e}")
        raise HTTPException(status_code=500, detail=str(e))



# ==================== V5 COACHING INTEGRATION ====================

@router.post("/v5/feedback")
async def get_v5_coaching_feedback(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """
    Get V5 "Thinking Simulator" coaching feedback for a move.
    
    This uses the SAME coaching logic as Lab (Game Decryption), ensuring
    consistent coaching tone and quality across both pages.
    
    Body:
    - session_id: Coach play session ID
    - move_san: The move just played (SAN notation)
    - fen_before: Position before the move
    - fen_after: Position after the move
    - is_user_move: Whether this was the user's move (vs coach's move)
    - best_move: Best move according to engine (optional)
    - pv_after_played: PV after the played move (optional)
    - pv_after_best: PV after the best move (optional)
    - cp_loss: Centipawn loss (optional)
    
    Returns:
    - V5Coaching object with narrative, consequence, candidates, learning, etc.
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    
    from services.shared_coaching_v5 import generate_move_coaching, CoachingContext
    
    session_id = request.get("session_id")
    move_san = request.get("move_san")
    fen_before = request.get("fen_before")
    is_user_move = request.get("is_user_move", True)
    best_move = request.get("best_move")
    pv_after_played = request.get("pv_after_played", [])
    pv_after_best = request.get("pv_after_best", [])
    cp_loss = request.get("cp_loss", 0)
    
    if not move_san or not fen_before:
        raise HTTPException(status_code=400, detail="move_san and fen_before are required")
    
    # Verify session belongs to user
    if session_id:
        session_doc = await db.coach_sessions.find_one({"session_id": session_id})
        if session_doc and session_doc.get("user_id") != user.user_id:
            raise HTTPException(status_code=403, detail="Not your session")
    
    try:
        board = chess.Board(fen_before)
        move = board.parse_san(move_san)
        
        # Get user's color from session
        user_color = "white"
        if session_id:
            session_doc = await db.coach_sessions.find_one({"session_id": session_id})
            if session_doc:
                user_color = session_doc.get("user_color", "white")
        
        # Determine game phase based on move count
        fullmove = board.fullmove_number
        if fullmove <= 10:
            phase = "opening"
        elif fullmove <= 30:
            phase = "middlegame"
        else:
            phase = "endgame"
        
        # Determine coaching context
        context = CoachingContext.LIVE_AFTER_USER if is_user_move else CoachingContext.LIVE_AFTER_COACH
        
        # Move history for book-theory check inside the critique pipeline
        _move_history_san = []
        if session_id:
            _session_for_hist = await db.coach_sessions.find_one(
                {"session_id": session_id}, {"_id": 0, "move_history": 1}
            )
            if _session_for_hist:
                _move_history_san = [
                    m.get("move", "") for m in _session_for_hist.get("move_history", [])
                    if m.get("move")
                ]
                if is_user_move and move_san:
                    _move_history_san = _move_history_san + [move_san]

        # Strong openings + style — protects the user's proven lines and their
        # established style choices from generic principle lectures.
        _strong = set()
        _style = {}
        try:
            from services.player_performance import get_strong_openings, get_player_style
            _strong = await get_strong_openings(db, user.user_id)
            _style = await get_player_style(db, user.user_id)
        except Exception:
            pass

        # Generate V5 coaching
        coaching = await generate_move_coaching(
            board_before=board,
            move=move,
            best_move_san=best_move,
            pv_after_played=pv_after_played,
            pv_after_best=pv_after_best,
            cp_loss=cp_loss,
            phase=phase,
            is_user_move=is_user_move,
            context=context,
            user_color=user_color,
            user_rating=request.get("user_rating", 1200),
            move_history_san=_move_history_san,
            strong_openings=_strong,
            player_style=_style,
            # Single-source narrative inputs — eval (white-POV pawns) from
            # the request when the client supplies it; absent → central
            # falls back to cp_loss-only severity.
            eval_before_cp=(int(round(request["eval_before"] * 100)) if request.get("eval_before") is not None else None),
            eval_after_cp=(int(round(request["eval_after"] * 100)) if request.get("eval_after") is not None else None),
        )

        return coaching.to_dict()
        
    except ValueError as e:
        raise HTTPException(status_code=400, detail=f"Invalid move or FEN: {e}")
    except Exception as e:
        logger.error(f"Error generating V5 coaching: {e}")
        raise HTTPException(status_code=500, detail=str(e))



@router.post("/v5/interactive-feedback")
async def get_interactive_coaching(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """
    Get INTERACTIVE coaching for Play with Coach.
    
    Supports phased calls:
    - phase="user_move" → Return only user move V5 coaching (call RIGHT after user moves)
    - phase="coach_move" → Return only coach move explanation (call after coach responds)
    - phase=None → Return both (default, backward compat)
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    
    from services.shared_coaching_v5 import (generate_move_coaching, CoachingContext,
                                              quick_stockfish_eval, player_notation)
    from services.player_habits_service import generate_behavioral_coaching, get_player_profile
    
    session_id = request.get("session_id")
    phase = request.get("phase")  # "user_move", "coach_move", or None (both)
    # Client-supplied eval (browser WASM) for the LAST USER MOVE — lets us skip the
    # server-side quick_stockfish_eval recompute (the ~2s caption latency). Shape:
    # {best_move(san), eval_before, eval_after (pawns, white-POV), pv_after_played,
    # pv_after_best}. Absent → server eval (stored / quick) as before. 2026-06-24.
    client_eval = request.get("client_eval") or {}

    if not session_id:
        raise HTTPException(status_code=400, detail="session_id is required")
    
    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")

    # Play Mode: no coaching feedback. Return empty response.
    game_mode = session_doc.get("game_mode", "MISSING")
    logger.info(f"[/v5/interactive-feedback] session {session_id[:8]} game_mode={game_mode}")
    if game_mode == "play":
        logger.info(f"[/v5/interactive-feedback] PLAY MODE DETECTED for session {session_id[:8]} — returning null coaching")
        return {
            "user_move_coaching": None,
            "coach_move_coaching": None,
            "behavioral_coaching": None,
            "is_user_turn": True
        }
    logger.info(f"[/v5/interactive-feedback] COACH MODE for session {session_id[:8]} — generating coaching")

    user_color = session_doc.get("user_color", "white")
    move_history = session_doc.get("move_history", [])
    evaluations = session_doc.get("evaluations", [])
    
    result = {
        "user_move_coaching": None,
        "coach_move_coaching": None,
        "behavioral_coaching": None,
        "is_user_turn": True
    }
    
    if not move_history:
        return result
    
    # Find last user move and last coach move
    last_user_move = None
    last_coach_move = None
    
    for m in reversed(move_history):
        if m.get("by") == "player" and not last_user_move:
            last_user_move = m
        elif m.get("by") == "coach" and not last_coach_move:
            last_coach_move = m
        if last_user_move and last_coach_move:
            break
    
    # Determine whose turn
    if move_history:
        result["is_user_turn"] = move_history[-1].get("by") == "coach"
    
    # === USER MOVE COACHING (phase="user_move" or both) ===
    if phase in (None, "user_move") and last_user_move and last_user_move.get("fen_before"):
        try:
            fen_before = last_user_move["fen_before"]
            # The session writes the move in engine notation ("d2d4"). Keep
            # that string for matching rows written by the same hand, and say
            # it the way a player would everywhere a person reads it.
            move_stored = last_user_move["move"]
            board = chess.Board(fen_before)
            move = board.parse_san(move_stored)
            move_san = player_notation(fen_before, move_stored)
            
            # Client-supplied eval first (browser WASM) — instant, skips the server
            # recompute. Then stored analysis data, then the evaluations list, then
            # a server quick eval. Each layer is a fallback for the one before.
            best_move = client_eval.get("best_move") or last_user_move.get("best_move")
            # The browser's scores and the engine's are from White's side, and
            # so is everything below. The stored ones are the student's.
            from services.coach_game_scores import white_scores

            stored_before, stored_after = white_scores(
                last_user_move, user_color
            ) or (0, 0)
            eval_before = client_eval.get("eval_before", stored_before)
            eval_after = client_eval.get("eval_after", stored_after)
            pv_after_played = client_eval.get("pv_after_played") or last_user_move.get("pv_after_played", [])
            pv_after_best = client_eval.get("pv_after_best") or last_user_move.get("pv_after_best", [])

            # Fallback: check evaluations list
            if not best_move and evaluations:
                for ev in reversed(evaluations):
                    if ev.get("move") in (move_stored, move_san) and ev.get("by") == "player":
                        best_move = ev.get("best_move")
                        eval_before, eval_after = white_scores(
                            ev, user_color
                        ) or (eval_before, eval_after)
                        break
            
            # If STILL no analysis data, run quick Stockfish eval inline
            if not best_move:
                sf_eval = await quick_stockfish_eval(fen_before, move_san, user_color)
                best_move = sf_eval["best_move"]
                eval_before = sf_eval["eval_before"]
                eval_after = sf_eval["eval_after"]
                pv_after_played = sf_eval["pv_after_played"]
                pv_after_best = sf_eval["pv_after_best"]
            
            # Calculate cp_loss
            if user_color == "white":
                cp_loss = max(0, int((eval_before - eval_after) * 100))
            else:
                cp_loss = max(0, int((eval_after - eval_before) * 100))

            # The loss and grade the student's CARD was given, when a search
            # graded this move in /evaluate-pending. The difference of two
            # scores above is a second number for the same move; the badge
            # must be the card's grade, which is what the end screen repeats.
            from services.shared_coaching_v5 import (
                book_rule_applies as _book_rule_applies,
            )

            card_grade = None
            _user_index = next(
                (i for i in range(len(move_history) - 1, -1, -1)
                 if move_history[i] is last_user_move),
                -1,
            )
            _card = card_grade_row(
                session_doc, _user_index,
                str(last_user_move.get("uci") or "").lower(),
            )
            if _card and _card.get("cp_loss") is not None:
                cp_loss = max(0, int(round(float(_card["cp_loss"]))))
                card_grade = _card.get("move_quality")
            else:
                # /evaluate-pending timed out on the client (it auto-commits
                # after 3s) and its row is not stored yet, so the badge is
                # graded from the two scores above. Logged so the rate is
                # measured, not guessed.
                logger.info(
                    f"[badge] no card grade for session {session_id[:8]} "
                    f"move {_user_index}; graded from the score difference"
                )

            # Persist the evaluated move facts immediately. Geometry reuses this
            # record during the later coach-phase call even if optional caption
            # enrichments fail, so it never needs a second engine verdict.
            geometry_evidence = {
                **last_user_move,
                "move_number": len([
                    item for item in move_history if item.get("by") == "player"
                ]),
                "best_move": best_move,
                "eval_before": eval_before,
                "eval_after": eval_after,
                "cp_loss": cp_loss,
                "pv_after_played": pv_after_played,
                "pv_after_best": pv_after_best,
            }
            session_doc["geometry_last_user_evidence"] = geometry_evidence
            try:
                await db.coach_sessions.update_one(
                    {"session_id": session_id},
                    {"$set": {"geometry_last_user_evidence": geometry_evidence}},
                )
            except Exception as _geometry_store_error:
                logger.warning(
                    f"geometry evidence persistence failed (non-fatal): "
                    f"{_geometry_store_error}"
                )

            # ── TOPIC-AWARE FOCUS COACH MESSAGE (2026-07-03) ──
            # If the mistake maps to the user's active focus topic (not
            # time_management, which impulse_warning owns), fire a
            # topic-specific coach message that names the pattern.
            _focus_coach_fired = False
            try:
                _sb_for_focus = session_doc.get("mission_scoreboard") or {}
                _focus_topic = _sb_for_focus.get("focus_topic")
                _focus_subtype = _sb_for_focus.get("focus_subtype")
                if _focus_topic and _focus_topic != "time_management" and cp_loss >= 100:
                    from services.focus_move_coaching import (
                        build_focus_coach_message, should_fire_focus_coach,
                    )
                    _tspent_fc = last_user_move.get("time_spent") if last_user_move else None
                    _move_uci_fc = last_user_move.get("uci") if last_user_move else ""
                    _is_critical_fc = bool(last_user_move.get("is_critical")) if last_user_move else False
                    _should = await should_fire_focus_coach(
                        _focus_topic, fen_before, _move_uci_fc, user_color,
                        _is_critical_fc, _tspent_fc, cp_loss,
                    )
                    if _should:
                        # Recall count for this topic today
                        try:
                            from services.mission_scoreboard import compute_today_focus_count
                            _today_topic = await compute_today_focus_count(
                                db, session_doc.get("user_id"),
                                _focus_topic, _focus_subtype,
                            )
                        except Exception:
                            _today_topic = 0
                        _fc_msg = build_focus_coach_message(
                            _focus_topic, _focus_subtype, move_san, cp_loss, _today_topic,
                        )
                        if _fc_msg:
                            await _insert_coach_message_once(db, {
                                "session_id": session_id,
                                "type": "focus_coach",
                                "move_san": move_san,
                                "message": _fc_msg,
                                "focus_topic": _focus_topic,
                                "focus_subtype": _focus_subtype,
                                "cp_loss": cp_loss,
                                "today_topic_count": _today_topic,
                                "created_at": datetime.now(timezone.utc),
                                "read": False,
                            })
                            _focus_coach_fired = True
                            logger.info(f"[focus_coach] fired for {session_id} topic={_focus_topic} subtype={_focus_subtype} cp={cp_loss}")
            except Exception as _fc_e:
                logger.warning(f"focus_coach check failed: {_fc_e}")

            # ── IMPULSE-ON-MISTAKE COACH MESSAGE (2026-07-03, Mohit's rule) ──
            # Simple rule: if the user made a MISTAKE (cp_loss >= 100) and
            # played it FAST (<3s), the coach says so. The mistake itself is
            # the evidence that thinking would have helped — no complex
            # complexity-detection needed.
            try:
                _tspent = last_user_move.get("time_spent") if last_user_move else None
                # Skip if focus_coach already emitted — no double-post per move
                if (not _focus_coach_fired
                    and _tspent is not None and _tspent < 3.0 and cp_loss >= 100):
                    # Fetch how many impulsive events today for a real recall line
                    try:
                        from services.mission_scoreboard import compute_today_focus_count
                        _today = await compute_today_focus_count(
                            db, session_doc.get("user_id"),
                            "time_management", "impulsive_critical",
                        )
                    except Exception:
                        _today = 0
                    _tspent_disp = round(_tspent, 1)
                    if cp_loss >= 300:
                        _grade = "blunder"
                    elif cp_loss >= 150:
                        _grade = "big mistake"
                    else:
                        _grade = "mistake"
                    # Goal anchor (Phase 2, 2026-07-08): if the user's active
                    # focus IS time_management, the impulse warning IS the
                    # goal in action. Anchor the message to it so the coach
                    # voice + goal card read as connected — instead of the
                    # goal card sitting dead upstairs. When focus is anything
                    # else, we still fire the impulse warning (universal
                    # rule) but skip the anchor.
                    _tm_focus = (
                        session_doc.get("session_focus") or {}
                    ).get("topic_key") == "time_management"
                    _anchor = (
                        " That's your time management focus this week."
                        if _tm_focus else ""
                    )
                    # The running tally ("that's your 17th impulsive move
                    # today") was a scoreboard of failures. Repeated once per
                    # async re-evaluation, it read as the app telling the
                    # player they are bad at chess -- which is what one player
                    # reported on 2026-09-10 after seeing it six times in a
                    # single game. Name the habit, ask for one thing, never
                    # keep count.
                    #
                    # A 0.0s reading means no thinking time reached the server,
                    # not that the player moved instantly. Never call someone
                    # impulsive on missing data -- say what the move did.
                    _timed = isinstance(_tspent, (int, float)) and _tspent >= 0.5
                    if _timed:
                        _lead = (f"You played {move_san} in {_tspent_disp}s — that "
                                 f"turned into a {_grade} ({cp_loss}cp lost).")
                    else:
                        _lead = f"{move_san} turned into a {_grade} ({cp_loss}cp lost)."
                    _recurring = (
                        " This keeps coming up today — it is the one habit to change."
                        if _today >= 5 else ""
                    )
                    _msg = (f"{_lead} Give the next one a few more seconds."
                            f"{_recurring}{_anchor}")
                    await _insert_coach_message_once(db, {
                        "session_id": session_id,
                        "type": "impulse_warning",
                        "move_san": move_san,
                        "message": _msg,
                        "time_spent": _tspent,
                        "cp_loss": cp_loss,
                        "today_impulsive_count": _today,
                        "created_at": datetime.now(timezone.utc),
                        "read": False,
                    })
                    logger.info(f"[impulse] fired for {session_id} move={move_san} time={_tspent_disp}s cp={cp_loss} tm_focus={_tm_focus}")
            except Exception as _imp_e:
                logger.warning(f"impulse-warning check failed: {_imp_e}")

            # ── FOCUS WARNING (refactored 2026-07-09) ─────────────────
            # Dispatches to a per-focus branch registered in
            # services.focus_coaching_branches. First branch: piece_safety.
            # Adding king_safety / piece_activity / others = register the
            # branch class; this call auto-fires with no route changes.
            # docs/pwc_memory_wiring_scope.md for the shared architecture.
            try:
                from services.focus_coaching_branches import (
                    get_branch_for_focus as _get_branch, fire_focus_warning as _fire_warning,
                )
                _focus_key = (session_doc.get("session_focus") or {}).get("topic_key")
                _branch = _get_branch(_focus_key)
                if _branch:
                    await _fire_warning(
                        db, session_doc, _branch, move_san, cp_loss,
                        fen_after or "", user_color, session_id,
                    )
            except Exception as _fb_warn_e:
                logger.warning(f"focus warning dispatch failed: {_fb_warn_e}")

            # ── PHASE 2: FAST-BUT-CORRECT AFFIRMATION ─────────────────
            # Mirror of impulse_warning. When the user is on the time_management
            # focus AND plays fast (< 3s) on a critical position AND the move
            # was actually GOOD (cp_loss < 50), the coach acknowledges the
            # instinct but names the risk. Prevents the goal from feeling
            # one-sided ("coach only calls me out when I'm wrong") — a great
            # coach also catches when your instinct was right.
            # Restraint: fires at most ONCE per session (checked below via
            # coach_messages count for this session + type).
            try:
                _sf_topic = (session_doc.get("session_focus") or {}).get("topic_key")
                _tspent_aff = last_user_move.get("time_spent") if last_user_move else None
                _is_critical_aff = bool(last_user_move.get("is_critical")) if last_user_move else False
                if (
                    _sf_topic == "time_management"
                    and _tspent_aff is not None and _tspent_aff < 3.0
                    and cp_loss < 50
                    and _is_critical_aff
                ):
                    _already_fired = await db.coach_messages.count_documents({
                        "session_id": session_id, "type": "fast_good_affirm",
                    })
                    if _already_fired == 0:
                        _t_disp = round(_tspent_aff, 1)
                        _aff_msg = (
                            f"Fast — {move_san} in {_t_disp}s on a critical position. "
                            f"You spotted it. Trust that instinct ONLY when you see "
                            f"the pattern; when you don't, take the clock. "
                            f"That's your time management focus this week."
                        )
                        await db.coach_messages.insert_one({
                            "session_id": session_id,
                            "type": "fast_good_affirm",
                            "move_san": move_san,
                            "message": _aff_msg,
                            "time_spent": _tspent_aff,
                            "cp_loss": cp_loss,
                            "created_at": datetime.now(timezone.utc),
                            "read": False,
                        })
                        logger.info(f"[fast_good_affirm] fired for {session_id} move={move_san} time={_t_disp}s cp={cp_loss}")
            except Exception as _aff_e:
                logger.warning(f"fast_good_affirm check failed: {_aff_e}")

            # ── FOCUS AFFIRMATION (refactored 2026-07-09) ─────────────
            # Same dispatch shape as the warning above. Branch's
            # find_improvements + affirm_text handle the specifics.
            try:
                from services.focus_coaching_branches import (
                    get_branch_for_focus as _get_branch, fire_focus_affirm as _fire_affirm,
                )
                _focus_key_aff = (session_doc.get("session_focus") or {}).get("topic_key")
                _branch_aff = _get_branch(_focus_key_aff)
                if _branch_aff:
                    await _fire_affirm(
                        db, session_doc, _branch_aff, move_san, cp_loss,
                        fen_before or "", fen_after or "", user_color, session_id,
                    )
            except Exception as _fb_aff_e:
                logger.warning(f"focus affirm dispatch failed: {_fb_aff_e}")

            # ── PHASE 3: MID-GAME PACE CHECK (2026-07-08) ──
            # Once per game, after ≥8 user moves on a time_management focus
            # session, look at the user's rolling avg time-per-move. If the
            # user is CONSISTENTLY fast (<5s avg) across the last 6 moves,
            # coach fires a pace check — the "hey, you're moving quick, watch
            # the clock" surface that fills the gap between impulse-on-blunder
            # (only fires on mistakes) and the goal card (never fires).
            try:
                _sf = session_doc.get("session_focus") or {}
                if _sf.get("topic_key") == "time_management":
                    _user_moves = [
                        m for m in (session_doc.get("move_history") or [])
                        if m.get("by") == "player" and m.get("time_spent") is not None
                    ]
                    # Include the just-played move whose time_spent we already have
                    if last_user_move and last_user_move.get("time_spent") is not None:
                        _user_moves = _user_moves + [last_user_move]
                    if len(_user_moves) >= 8:
                        _tail = _user_moves[-6:]
                        _avg = sum(m.get("time_spent", 0) for m in _tail) / len(_tail)
                        if _avg < 5.0:
                            _already = await db.coach_messages.count_documents({
                                "session_id": session_id, "type": "pace_check",
                            })
                            if _already == 0:
                                _pace_msg = (
                                    f"You're moving quick today — averaging {_avg:.1f}s "
                                    f"across your last 6 moves. On the next critical position, "
                                    f"take the clock. That's your time management focus this week."
                                )
                                await db.coach_messages.insert_one({
                                    "session_id": session_id,
                                    "type": "pace_check",
                                    "message": _pace_msg,
                                    "avg_time_last_6": round(_avg, 2),
                                    "created_at": datetime.now(timezone.utc),
                                    "read": False,
                                })
                                logger.info(f"[pace_check] fired for {session_id} avg={_avg:.2f}s")
            except Exception as _pc_e:
                logger.warning(f"pace_check failed: {_pc_e}")

            # ── FOCUS STREAK (refactored 2026-07-09) ──────────────────
            # Mid-game clean-run acknowledgment. Dispatches per branch.
            try:
                from services.focus_coaching_branches import (
                    get_branch_for_focus as _get_branch, fire_focus_streak as _fire_streak,
                )
                _focus_key_st = (session_doc.get("session_focus") or {}).get("topic_key")
                _branch_st = _get_branch(_focus_key_st)
                if _branch_st:
                    await _fire_streak(
                        db, session_doc, _branch_st, fen_after or "",
                        user_color, session_id,
                    )
            except Exception as _fb_st_e:
                logger.warning(f"focus streak dispatch failed: {_fb_st_e}")

            # Determine game phase
            fullmove = board.fullmove_number
            phase_str = "opening" if fullmove <= 10 else ("middlegame" if fullmove <= 30 else "endgame")
            
            # Get opponent's last move for fundamentals checking
            opp_last_move = None
            if board.move_stack:
                opp_last_move = board.move_stack[-1]

            # Try to match opening for opening ideas
            opening_match = None
            try:
                from services.opening_theory_tree_service import match_opening_by_moves
                # Reconstruct move list from board
                temp = board.copy()
                move_list_san = []
                moves_to_pop = list(temp.move_stack)
                temp.reset()
                for m in moves_to_pop:
                    move_list_san.append(temp.san(m))
                    temp.push(m)
                opening_match = match_opening_by_moves(move_list_san)
            except Exception:
                pass

            # Get coach's teaching intent from last coach move (v2 data)
            _coach_intent = None
            if last_coach_move and last_coach_move.get("v2"):
                _coach_intent = last_coach_move.get("teaching_intent")

            # Move history (SAN) including the just-played move — enables the
            # critique's book-theory gate. Without this the Scandinavian Qxd5
            # would incorrectly be flagged as a "queen early" principle miss.
            _mhist_v5 = [
                m.get("move", "") for m in (session_doc.get("move_history") or [])
                if m.get("move")
            ]
            if move_san and (not _mhist_v5 or _mhist_v5[-1] != move_san):
                _mhist_v5 = _mhist_v5 + [move_san]

            # Strong openings + style — protect proven lines and style
            # choices from generic principle lectures.
            _strong_v5 = set()
            _style_v5 = {}
            try:
                from services.player_performance import get_strong_openings, get_player_style
                _uid = session_doc.get("user_id")
                _strong_v5 = await get_strong_openings(db, _uid)
                _style_v5 = await get_player_style(db, _uid)
            except Exception:
                pass

            # ─── Coach Conductor (PWC_COACH_CONDUCTOR, default off) ──────────
            # Load the player's motif digest (lazily, cached on the session) and the
            # restraint set, so the central door can surface a personalized motif
            # THREAD as the caption when an engine-confirmed weak pattern recurs.
            # docs/pwc_coach_conductor_scope.md.
            import os as _os
            _conductor_digest = None
            _opening_digest = None
            _conductor_pulled = set(session_doc.get("conductor_threads_pulled") or [])
            if _os.environ.get("PWC_COACH_CONDUCTOR", "false").lower() == "true":
                try:
                    _conductor_digest = session_doc.get("player_motif_threads")
                    if _conductor_digest is None:
                        from services.coach_conductor import player_motif_threads as _pmt
                        _mp = await db.player_profiles.find_one(
                            {"user_id": session_doc.get("user_id")},
                            {"_id": 0, "motif_profile": 1, "motif_recognition": 1,
                             "motif_anticipation": 1, "games_analyzed_count": 1},
                        ) or {}
                        _conductor_digest = _pmt(
                            _mp.get("motif_profile"), _mp.get("motif_recognition"),
                            _mp.get("games_analyzed_count") or 0,
                            motif_anticipation_raw=_mp.get("motif_anticipation"))
                        await db.coach_sessions.update_one(
                            {"session_id": session_id},
                            {"$set": {"player_motif_threads": _conductor_digest}},
                        )
                except Exception as _cd_exc:
                    logger.warning(f"[conductor] digest load failed: {_cd_exc}")
                    _conductor_digest = None
                # Opening-recurrence digest — the player's engine-confirmed recurring
                # opening mistakes (cached on the session; the underlying profile is
                # hourly-cached + auto-recomputes at version 4). docs/pwc_coach_conductor_scope.md.
                try:
                    _opening_digest = session_doc.get("player_opening_threads")
                    if _opening_digest is None:
                        from services.coach_conductor import player_opening_threads as _pot
                        from services.user_opening_profile import get_opening_profile
                        _oprof = await get_opening_profile(db, session_doc.get("user_id"))
                        _opening_digest = _pot(_oprof)
                        await db.coach_sessions.update_one(
                            {"session_id": session_id},
                            {"$set": {"player_opening_threads": _opening_digest}},
                        )
                except Exception as _od_exc:
                    logger.warning(f"[conductor] opening digest load failed: {_od_exc}")
                    _opening_digest = None
                # Concept-mastery digest — user_concept_understanding weaknesses +
                # strengths (docs/pwc_memory_wiring_scope.md §5 Item B, shipped
                # 2026-07-08). Cached on the session; the underlying collection is
                # updated per game analysis so no per-session backfill needed.
                _concept_digest = None
                try:
                    _concept_digest = session_doc.get("player_concept_threads")
                    if _concept_digest is None:
                        from services.coach_conductor import player_concept_threads as _pct
                        _concept_digest = await _pct(db, session_doc.get("user_id"))
                        await db.coach_sessions.update_one(
                            {"session_id": session_id},
                            {"$set": {"player_concept_threads": _concept_digest}},
                        )
                except Exception as _cc_exc:
                    logger.warning(f"[conductor] concept digest load failed: {_cc_exc}")
                    _concept_digest = None
                # Identity lead-in (Item C, docs/pwc_memory_wiring_scope.md).
                # High-confidence identity narrative from the identity engine;
                # decorates the first-fired conductor thread of the session.
                _identity = None
                try:
                    _identity = session_doc.get("player_identity")
                    if _identity is None:
                        from services.coach_conductor import player_identity_lead_in as _pil
                        _identity = await _pil(db, session_doc.get("user_id"))
                        await db.coach_sessions.update_one(
                            {"session_id": session_id},
                            {"$set": {"player_identity": _identity}},
                        )
                except Exception as _id_exc:
                    logger.warning(f"[conductor] identity load failed: {_id_exc}")
                    _identity = None
                # Session focus (Phase 1 goal-filter, 2026-07-08). The active
                # weekly focus from focus_bridge — same reader the FocusCard
                # + session_goal_service use, so the goal card and the coach
                # voice speak with one anchor. When a thread fires whose kind
                # aligns with focus.topic_key, the door appends a short
                # "that's your [topic] focus this week" line.
                _session_focus = None
                try:
                    _session_focus = session_doc.get("session_focus")
                    if _session_focus is None:
                        from services.focus_bridge import get_active_focus_bundle
                        _session_focus = await get_active_focus_bundle(db, session_doc.get("user_id"))
                        await db.coach_sessions.update_one(
                            {"session_id": session_id},
                            {"$set": {"session_focus": _session_focus}},
                        )
                except Exception as _sf_exc:
                    logger.warning(f"[conductor] session_focus load failed: {_sf_exc}")
                    _session_focus = None

            # Run V5 coaching — SAME function Lab uses!
            coaching = await generate_move_coaching(
                board_before=board,
                move=move,
                best_move_san=best_move,
                pv_after_played=pv_after_played,
                pv_after_best=pv_after_best,
                cp_loss=cp_loss,
                card_grade=card_grade,
                book_allowed=_book_rule_applies(session_doc),
                phase=phase_str,
                is_user_move=True,
                context=CoachingContext.LIVE_AFTER_USER,
                user_color=user_color,
                opponent_last_move=opp_last_move,
                opening_match=opening_match,
                coach_intent=_coach_intent,
                user_rating=coaching_rating_of(session_doc),
                move_history_san=_mhist_v5,
                strong_openings=_strong_v5,
                player_style=_style_v5,
                # Single-source narrative inputs (Mohit "full replacement"
                # 2026-05-27): evals (white-POV centipawns) + session move
                # evals let the central caption reach review parity.
                eval_before_cp=int(round((eval_before or 0) * 100)),
                eval_after_cp=int(round((eval_after or 0) * 100)),
                move_evaluations=session_doc.get("move_evaluations") or None,
                player_motif_threads=_conductor_digest,
                player_opening_threads=_opening_digest,
                player_concept_threads=_concept_digest,
                player_identity=_identity,
                session_focus=_session_focus,
                session_conductor_threads_pulled=_conductor_pulled,
            )

            # Persist conductor restraint — keys pulled this game (mutated in place
            # by the door when a thread fires), so a thread fires at most once/game.
            if _conductor_pulled:
                try:
                    await db.coach_sessions.update_one(
                        {"session_id": session_id},
                        {"$set": {"conductor_threads_pulled": list(_conductor_pulled)}},
                    )
                except Exception:
                    pass

            coaching_dict = coaching.to_dict()
            coaching_dict["move_san"] = move_san
            coaching_dict["fen_before"] = fen_before  # Needed for board preview of alternatives

            # Track fundamental violations for post-game summary
            if coaching_dict.get("fundamental_violated"):
                try:
                    await db.coach_sessions.update_one(
                        {"session_id": session_id},
                        {"$push": {"fundamental_violations": {
                            "move_number": board.fullmove_number,
                            "fundamental": coaching_dict["fundamental_violated"],
                            "move": move_san,
                        }}}
                    )
                except Exception:
                    pass

            # Check if student followed the previous coaching plan
            active_plan = session_doc.get("active_coach_plan")
            if active_plan and coaching.severity == "good":
                # Student played a good move after getting a plan — acknowledge it
                coaching_dict["narrative"] = f"{coaching_dict.get('narrative', '')} You're following the plan."
                # Clear the plan after acknowledgment
                try:
                    await db.coach_sessions.update_one(
                        {"session_id": session_id},
                        {"$unset": {"active_coach_plan": ""}}
                    )
                except Exception:
                    pass

            # Enhance Socratic question for mistakes/blunders via the
            # central caption pipeline (PR-6E of 5, 2026-05-27). Single
            # source of truth per Mohit ("can't afford 2 sources" —
            # memory/feedback_one_source_of_truth). socratic_feedback_
            # for_live_move is the only path; smart_coaching.generate_
            # smart_user_feedback has been deleted along with
            # services/smart_coaching.py entirely.
            if coaching.severity in ("mistake", "blunder"):
                try:
                    # Build SAN history from session for opening-theory gate
                    _mh_san = []
                    for entry in (session_doc.get("move_history") or []):
                        m = entry.get("move") if isinstance(entry, dict) else None
                        if m:
                            _mh_san.append(m)

                    from services.live_v5_teaching import socratic_feedback_for_live_move
                    smart_fb = socratic_feedback_for_live_move(
                        fen_before=board.fen(),
                        played_san=move_san,
                        user_color=user_color,
                        severity=coaching.severity,
                        fundamental_violated=coaching_dict.get("fundamental_violated"),
                        coach_intent=_coach_intent,
                        phase=phase_str,
                        cp_loss=cp_loss,
                        user_rating=coaching_rating_of(session_doc),
                        pv_after_played=pv_after_played,
                        move_history_san=_mh_san,
                        best_move_san=best_move,
                    )
                    if smart_fb:
                        logger.info(
                            f"[SOCRATIC] Central layer produced output for "
                            f"{move_san!r} (severity={coaching.severity}): "
                            f"narrative={smart_fb.get('narrative', '')[:60]!r}"
                        )
                    else:
                        logger.info(
                            f"[SOCRATIC] Central layer suppressed for "
                            f"{move_san!r} (gate fired or severity skip — "
                            f"matches prior smart_coaching None semantics)"
                        )
                    if smart_fb:
                        if smart_fb.get("question"):
                            coaching_dict["socratic_question"] = smart_fb["question"]
                        if smart_fb.get("hint"):
                            coaching_dict["socratic_hint"] = smart_fb["hint"]

                    # Explain WHY the best move is better
                    if best_move and best_move != move_san:
                        try:
                            from services.move_comparison import compare_moves
                            comparison = compare_moves(
                                board, move_san, best_move, user_color,
                                pv_after_best=pv_after_best,
                            )
                            if comparison and comparison.get("reasons"):
                                coaching_dict["why_best_is_better"] = comparison["summary"]
                                coaching_dict["comparison_reasons"] = comparison["reasons"][:3]
                        except Exception:
                            pass
                        if smart_fb:
                            if smart_fb.get("narrative"):
                                coaching_dict["narrative"] = smart_fb["narrative"]
                            if smart_fb.get("plan"):
                                coaching_dict["focus_plan"] = smart_fb["plan"]
                                # Store the plan on the session so we can check if student follows it
                                try:
                                    await db.coach_sessions.update_one(
                                        {"session_id": session_id},
                                        {"$set": {"active_coach_plan": smart_fb["plan"]}}
                                    )
                                except Exception:
                                    pass
                except Exception as smart_err:
                    logger.debug(f"Smart user feedback failed (using template): {smart_err}")

            # Compute best_move_uci for board arrow drawing
            if best_move and best_move != move_san:
                try:
                    best_move_obj = board.parse_san(best_move)
                    coaching_dict["best_move_uci"] = best_move_obj.uci()
                except Exception:
                    coaching_dict["best_move_uci"] = ""
            else:
                coaching_dict["best_move_uci"] = ""
            
            # === MID-GAME ADAPTATION ===
            # Detect tempo, tilt, hot/cold streaks — adjust coaching in real-time
            try:
                from services.midgame_adaptation import compute_game_adaptation
                adaptation = compute_game_adaptation(move_history, user_color, evaluations)

                # Nudges like "You're speeding up" previously got prepended to
                # the narrative, producing double-voice ("You're speeding up.
                # Stay focused. Nc3 was stronger here."). The critique+policy
                # pipeline already handles pedagogy; the nudge is now surfaced
                # as a separate field the frontend can show subtly (or ignore).
                if adaptation.get("nudge"):
                    coaching_dict["tempo_nudge"] = adaptation["nudge"]

                if adaptation.get("momentum") == "hot_streak" and coaching.severity in ("good", "brilliant"):
                    streak = adaptation.get("good_moves_streak", 0)
                    if streak >= 3:
                        # Voice 2026-05-19 per Agent-1 voice audit: removed
                        # "You're locked in" (streamer slang) per patient-
                        # academic calibration. Plain process framing.
                        coaching_dict["encouragement"] = f"{streak} consecutive good decisions. Keep the process."

                coaching_dict["adaptation"] = {
                    "tempo": adaptation.get("tempo", "unknown"),
                    "momentum": adaptation.get("momentum", "neutral"),
                    "tilt_risk": adaptation.get("tilt_risk", False),
                }
            except Exception as adapt_err:
                logger.debug(f"Mid-game adaptation failed (non-fatal): {adapt_err}")

            # === PATTERN MEMORY + STRENGTH AWARENESS ===
            # Adapts coaching based on what user knows vs doesn't know
            if coaching.severity in ("mistake", "blunder", "inaccuracy") and cp_loss >= 100:
                try:
                    from services.pattern_memory_service import get_pattern_for_mistake

                    cognitive_gap = coaching.concept_id or coaching.severity
                    pattern_data = await get_pattern_for_mistake(db, user.user_id, cognitive_gap)

                    if pattern_data and pattern_data.get("confrontation_message"):
                        # Check if user has been TRAINING this pattern and doing well
                        try:
                            from services.community_training_service import get_user_pattern_stats
                            puzzle_stats = await get_user_pattern_stats(db, user.user_id)
                            puzzle_map = {s["pattern"]: s for s in puzzle_stats}
                            gap_stats = puzzle_map.get(cognitive_gap)

                            if gap_stats and gap_stats.get("total_attempts", 0) >= 3:
                                solve_rate = gap_stats.get("solve_rate", 0)
                                if solve_rate >= 70:
                                    # They KNOW this pattern but still missed it in-game
                                    coaching_dict["pattern_memory"] = (
                                        f"You know this pattern — you solve it in training. "
                                        f"This was a focus lapse, not a knowledge gap. Slow down."
                                    )
                                else:
                                    # They're still learning this pattern
                                    coaching_dict["pattern_memory"] = pattern_data["confrontation_message"]
                            else:
                                coaching_dict["pattern_memory"] = pattern_data["confrontation_message"]
                        except Exception:
                            coaching_dict["pattern_memory"] = pattern_data["confrontation_message"]
                except Exception as pm_err:
                    logger.warning(f"Pattern memory injection failed (non-critical): {pm_err}")
            
            # === CONVERSATION THREAD ===
            # "I told you this on move 10. Same thing happening again."
            try:
                from services.game_conversation_thread import get_thread

                thread = get_thread(session_id)
                move_num = board.fullmove_number

                if coaching.severity in ("mistake", "blunder", "inaccuracy"):
                    # Check if we coached this behavior before in this game
                    behavior_key = coaching.concept_id or coaching.concept_type or coaching.severity
                    callback = thread.get_callback(move_num, behavior_key)

                    if callback:
                        # Store callback as SEPARATE field — do not mix with narrative.
                        # The main coaching narrative stays focused on the actual move.
                        # The frontend can show the callback as a preamble or badge.
                        coaching_dict["conversation_callback"] = callback

                    # Record this coaching moment
                    rule = coaching.transferable_learning or coaching_dict.get("better_approach", "")
                    thread.record(move_num, behavior_key, coaching.severity, rule)
                else:
                    # Good move — track it for "you listened for X moves then stopped"
                    thread.record_good_move()

            except Exception as thread_err:
                logger.debug(f"Conversation thread failed (non-fatal): {thread_err}")

            # === TRAP DETECTION (Escape Square Awareness) ===
            # Detect opponent pieces with limited escape squares
            try:
                from services.trap_detection_service import detect_trap_opportunities, generate_trap_coaching_message, track_trap_opportunity

                # Analyze AFTER user's move — what traps exist now?
                board_after = chess.Board(fen_before)
                board_after.push(board_after.parse_san(move_san))

                trap_opps = detect_trap_opportunities(board_after, chess.WHITE if user_color == "white" else chess.BLACK)
                if trap_opps:
                    # Pick the best trap (highest value * urgency)
                    best_trap = trap_opps[0]
                    trap_msg = generate_trap_coaching_message(best_trap)

                    coaching_dict["trap_opportunity"] = {
                        "target_square": best_trap.target_square,
                        "target_piece": best_trap.target_piece,
                        "escape_count": best_trap.escape_count,
                        "escape_squares": best_trap.escape_squares,
                        "blocked_squares": best_trap.blocked_squares,
                        "reduction_moves": [
                            {"move_san": r["move_san"], "move_uci": r["move_uci"],
                             "from": r["from"], "to": r["to"],
                             "blocks": r["blocks_squares"], "new_escapes": r["new_escape_count"]}
                            for r in best_trap.reduction_moves[:2]
                        ],
                        "trap_level": best_trap.trap_level,
                        "message": trap_msg,
                        "is_attacked": best_trap.is_attacked,
                        "is_trappable_in_2": best_trap.is_trappable_in_2,
                        "trap_sequence": best_trap.trap_sequence,
                    }

                    # Track the trap opportunity for conversion rate
                    await track_trap_opportunity(db, user.user_id, session_id, best_trap)
            except Exception as trap_err:
                logger.debug(f"Trap detection failed (non-fatal): {trap_err}")

            # === POSITION EVAL LABEL ===
            # "Are you winning, losing, or equal?"
            try:
                from services.position_eval_label import get_eval_label
                # eval_after is from white's perspective in centipawns
                eval_cp_for_label = int(eval_after * 100) if isinstance(eval_after, float) else int(eval_after)
                coaching_dict["eval_label"] = get_eval_label(eval_cp_for_label, user_color)
            except Exception:
                pass

            # === POSITION INTELLIGENCE ===
            # Use deterministic reading for every move (no LLM cost)
            # LLM board reading was being called on EVERY move — 30+ calls per game
            try:
                from services.position_intelligence import read_board_like_a_coach

                board_after_user = chess.Board(fen_before)
                board_after_user.push(board_after_user.parse_san(move_san))

                board_read = read_board_like_a_coach(
                    board_after_user.fen(),
                    user_color=user_color,
                    user_rating=1200
                )

                if board_read.get("plan_id") != "neutral":
                    coaching_dict["position_read"] = {
                        "summary": board_read.get("summary", ""),
                        "plan": board_read.get("plan", ""),
                        "focus": board_read.get("focus", ""),
                        "phase": board_read.get("phase", ""),
                        "material": board_read.get("material", ""),
                        "priority": board_read.get("priority", ""),
                        "observations": board_read.get("observations", [])[:2],
                    }
            except Exception as pi_err:
                logger.debug(f"Position intelligence failed (non-fatal): {pi_err}")

            # === THEORY APPLIED TRACKING ===
            # Check if this move matches an opening theory the user was taught
            if len(move_history) <= 24 and coaching.severity in ("good", "excellent", "book"):
                try:
                    from services.opening_mastery import detect_opening_from_moves, get_user_opening_progress, update_user_opening_progress
                    from services.opening_theory_json_service import get_opening_theory
                    
                    moves_san = [m.get("move", "") for m in move_history if m.get("move")]
                    opening_info = detect_opening_from_moves(moves_san)
                    
                    if opening_info:
                        opening_key = opening_info["opening_key"]
                        theory = get_opening_theory(opening_key)
                        
                        if theory:
                            opening_name = theory.get("name", opening_key)
                            progress = await get_user_opening_progress(db, user.user_id, opening_name)
                            
                            # Only if user was previously taught this opening
                            if progress and progress.times_practiced > 0:
                                main_line = theory.get("main_line", [])
                                move_idx = len(moves_san) - 1
                                
                                # Check if current move matches theory
                                if move_idx < len(main_line) and move_san == main_line[move_idx]:
                                    progress.times_applied_in_games += 1
                                    progress.correct_applications += 1
                                    await update_user_opening_progress(db, progress)
                                    
                                    coaching_dict["theory_applied"] = f"You played the book move in the {opening_name}. The theory is sticking."
                except Exception as ta_err:
                    logger.warning(f"Theory applied tracking failed (non-critical): {ta_err}")

            # ── TRAINING-FOCUS PERSONALIZATION on the LIVE v5 path (2026-07-14) ──
            # The session stores the user's active training prescription gap
            # (active_training_cognitive_gap, set at /start). Previously only the
            # legacy /move-feedback path personalized on it — and that endpoint is
            # unreachable from the live UI, so users never saw it. Here: when the
            # user makes a real mistake (cp_loss>=100) that BOARD-VERIFIABLY
            # matches the trained gap (same check the mission focus coach uses,
            # not a label guess), the coach names the training connection.
            try:
                _train_gap = session_doc.get("active_training_cognitive_gap")
                if _train_gap and cp_loss >= 100 and coaching_dict.get("narrative"):
                    from services.focus_move_coaching import should_fire_focus_coach
                    _t_uci = last_user_move.get("uci") or ""
                    _t_match = await should_fire_focus_coach(
                        _train_gap, fen_before, _t_uci, user_color,
                        bool(last_user_move.get("is_critical")),
                        last_user_move.get("time_spent"), cp_loss,
                    )
                    if _t_match:
                        coaching_dict["narrative"] = (
                            f"{coaching_dict['narrative']} This is exactly the "
                            f"pattern you're training right now."
                        )
                        coaching_dict["training_focus_hit"] = _train_gap
                        logger.info(f"[training-focus] fired for {session_id} gap={_train_gap} cp={cp_loss}")
            except Exception as _tf_err:
                logger.warning(f"training-focus personalization failed (non-fatal): {_tf_err}")

            result["user_move_coaching"] = coaching_dict
            result["best_move_uci"] = coaching_dict.get("best_move_uci", "")

            # Reuse the exact evaluated facts when the coach-phase response
            # checks for a learned geometry moment. This keeps geometry and the
            # main caption on one engine verdict and avoids a second analysis.
            geometry_evidence["evaluation"] = coaching.severity
            session_doc["geometry_last_user_evidence"] = geometry_evidence
            try:
                await db.coach_sessions.update_one(
                    {"session_id": session_id},
                    {"$set": {"geometry_last_user_evidence": geometry_evidence}},
                )
            except Exception as _geometry_store_error:
                logger.warning(
                    f"geometry evidence persistence failed (non-fatal): "
                    f"{_geometry_store_error}"
                )

            # === ACTIVE RECALL ENRICHMENT (Pedagogical Q&A) ===
            # Add ranking + concept MCQ to coaching response if verification passes.
            # Gracefully skips if verification fails (active_recall = None).
            try:
                if phase in (None, "user_move") and coaching.severity in ("mistake", "blunder"):
                    cognitive_gap = coaching.concept_id or coaching.severity
                    user_rating = session_doc.get("user_rating", 1200)

                    enriched = await enrich_coaching_with_active_recall(
                        db=db,
                        coaching_response=result["user_move_coaching"],
                        fen_before=fen_before,
                        user_move_san=move_san,
                        best_move_san=best_move,
                        cognitive_gap=cognitive_gap,
                        user_rating=user_rating,
                        cp_loss=cp_loss,
                        user_id=user.user_id
                    )
                    result["user_move_coaching"] = enriched
                    logger.info(f"[AR] Enriched coaching for {move_san} (gap={cognitive_gap})")
            except Exception as ar_err:
                logger.warning(f"[AR] Enrichment failed (non-critical): {ar_err}")
                # Continue with unenriched coaching if active recall fails

            # === MOVE SNAPSHOT: Capture everything for testing/review ===
            # === MOVE SNAPSHOT: Dump EVERYTHING for review ===
            try:
                snapshot = {
                    "ts": datetime.now(timezone.utc).isoformat(),
                    "move_number": board.fullmove_number,
                    "move": move_san,
                    "by": "player",
                    "fen_before": fen_before,
                    # The entire coaching dict — everything the frontend receives
                    "coaching": coaching_dict,
                    # Coach's teaching intent for the PREVIOUS coach move
                    "coach_intent": _coach_intent,
                }
                await db.coach_sessions.update_one(
                    {"session_id": session_id},
                    {"$push": {"move_snapshots": snapshot}}
                )
                logger.info(f"[SNAPSHOT] User {move_san}: severity={coaching.severity} "
                           f"fundamental={coaching_dict.get('fundamental_violated')} "
                           f"cp_loss={cp_loss} coach_intent={_coach_intent}")
            except Exception as snap_err:
                logger.warning(f"Move snapshot failed: {snap_err}")

            # === BEHAVIORAL COACHING (Smart Coach) ===
            try:
                behavior_events = session_doc.get("behavior_events", [])
                player_profile = await get_player_profile(db, user.user_id)
                
                behavioral = generate_behavioral_coaching(
                    move_san=move_san,
                    time_spent=last_user_move.get("time_spent", 0),
                    move_quality=coaching.severity,
                    game_phase=phase_str,
                    behavior_events=behavior_events,
                    move_history=move_history,
                    player_profile=player_profile
                )
                
                if behavioral:
                    result["behavioral_coaching"] = behavioral
            except Exception as e:
                logger.warning(f"Behavioral coaching failed (non-critical): {e}")
            
        except Exception as e:
            logger.error(f"Error generating V5 user move coaching: {e}")
    
    # === COACH MOVE COACHING (phase="coach_move" or both) ===
    if phase in (None, "coach_move") and last_coach_move and last_coach_move.get("fen_before"):
        try:
            board = chess.Board(last_coach_move["fen_before"])
            move = board.parse_san(last_coach_move["move"])

            # Try LLM-powered smart coaching first
            v2_ctx = None
            if last_coach_move.get("v2"):
                v2_ctx = {
                    "v2": True,
                    "teaching_goal": last_coach_move.get("teaching_intent"),
                    "why_instructive": last_coach_move.get("why_instructive"),
                    "v2_breakdown": last_coach_move.get("v2_breakdown", {}),
                    # Carried from the search run when the move was played.
                    "student_best_reply_uci": last_coach_move.get("student_best_reply_uci"),
                }

            # ─── Coach-move narration via central layer (PR-5, 2026-05-26) ───
            # Single source of truth per Mohit ("can't afford 2 sources" —
            # memory/feedback_one_source_of_truth). build_move_teaching_
            # decision is the only path; smart_coaching.generate_smart_coach_
            # explanation and shared_coaching_v5.generate_coach_move_
            # explanation have been deleted.
            coach_explanation = None
            try:
                from services.live_v5_teaching import coach_move_narration_for_live_move
                _mhist_san_central = [m.get("move", "") for m in move_history if m.get("move")]
                coach_explanation = coach_move_narration_for_live_move(
                    fen_before=last_coach_move["fen_before"],
                    played_san=last_coach_move["move"],
                    user_color=user_color,
                    move_history_san=_mhist_san_central,
                    full_move_number=board.fullmove_number,
                    v2_context=v2_ctx,
                    better_reply=bool(last_coach_move.get("better_reply")),
                    user_doc=None,
                    session_doc=session_doc,
                )
                if coach_explanation:
                    logger.info(
                        f"[COACH-EXPLAIN] Central layer produced output for "
                        f"{last_coach_move.get('move')}: "
                        f"intent={coach_explanation.get('v2_intent')!r}, "
                        f"variant={coach_explanation.get('explanation', '')[:60]!r}"
                    )
            except Exception as central_err:
                logger.error(
                    f"[COACH-EXPLAIN] Central-layer call failed: {central_err}",
                    exc_info=True,
                )

            # Minimal SAN-only safety net: if the central layer crashed
            # somehow, surface bare move SAN so the UI doesn't go blank.
            # This is NOT a parallel teaching path — it's a one-line
            # emergency response only. Should never fire in practice.
            if not coach_explanation:
                coach_explanation = {
                    "move_san": last_coach_move.get("move", ""),
                    "explanation": f"I play {last_coach_move.get('move', '')}.",
                    "plan": "",
                    "threats": [],
                    "teaching_point": "",
                    "hint_for_user": "",
                }
                logger.warning(
                    "[COACH-EXPLAIN] Central layer returned None; using minimal "
                    "SAN-only fallback. Investigate the pipeline."
                )

            # Name the SPECIFIC opening, once at entry — reliable exact-prefix match
            # (services/opening_namer) against opening_theory_tree; never mislabels (unknown/
            # transposed lines stay unnamed). Once per opening via session.last_named_opening.
            try:
                if coach_explanation and coach_explanation.get("explanation"):
                    from services.opening_namer import name_opening
                    _named = name_opening([m.get("move", "") for m in move_history if m.get("move")])
                    if _named and session_doc.get("last_named_opening") != _named[0]:
                        coach_explanation["explanation"] = (
                            f"In the {_named[0]}: {coach_explanation['explanation']}"
                        )
                        await db.coach_sessions.update_one(
                            {"session_id": session_id},
                            {"$set": {"last_named_opening": _named[0]}},
                        )
            except Exception as _open_err:
                logger.debug(f"[opening-name] augmentation skipped (non-fatal): {_open_err}")

            # Add intent badge data for frontend.
            # "Creating Threats" must only show when the move ACTUALLY created
            # a threat — otherwise it fires for every quiet move (bug observed
            # in prod logs: d6, c5, e6 all getting "Creating Threats" label).
            intent_labels = {
                "fork_opportunity": "Double Attack",
                "hanging_piece_punishment": "Piece Safety",
                "threat_awareness": "Creating Threats",
            }
            move_count = len(move_history)
            in_opening = move_count <= 20  # ~10 moves per side
            if last_coach_move.get("v2"):
                v2_intent = last_coach_move.get("teaching_intent", "")

                # Verify the intent actually materialized on the board.
                # For threat_awareness: check facts.new_threats is non-empty.
                # For fork_opportunity: check facts.forks_by_us.
                # For hanging_piece_punishment: check the move captured or attacks an undefended piece.
                intent_materialized = True
                try:
                    from services.position_facts import extract_facts
                    _mhist_san = [m.get("move", "") for m in move_history if m.get("move")]
                    _facts = extract_facts(
                        board, move, last_coach_move["move"],
                        move_history_san=_mhist_san,
                    )
                    if v2_intent == "threat_awareness":
                        intent_materialized = len(_facts.new_threats) > 0
                    elif v2_intent == "fork_opportunity":
                        intent_materialized = len(_facts.forks_by_us) > 0
                    elif v2_intent == "hanging_piece_punishment":
                        # A REAL punishment won material for free — the move
                        # captured an UNDEFENDED piece, or threatens one. A
                        # capture of a DEFENDED piece is just a trade (e.g.
                        # Qxd8+ Kxd8) and must NOT be labelled "Piece Safety".
                        # Bare is_capture over-fired on every trade. 2026-06-25.
                        _won_free = False
                        if _facts.is_capture:
                            _student_color = chess.WHITE if user_color == "white" else chess.BLACK
                            _won_free = not board.attackers(_student_color, move.to_square)
                        intent_materialized = (
                            _won_free
                            or len(_facts.hanging_theirs) > 0
                            or _facts.forcing_moves_us.get("attacks_on_undefended", 0) > 0
                        )
                except Exception:
                    # If fact extraction fails, err on the side of NOT showing a
                    # potentially-misleading badge.
                    intent_materialized = False

                if intent_materialized and (not in_opening or v2_intent in ("fork_opportunity", "hanging_piece_punishment")):
                    coach_explanation["v2_intent"] = v2_intent
                    coach_explanation["v2_label"] = intent_labels.get(v2_intent, "")
                else:
                    coach_explanation["v2_label"] = ""

            # Trap detection — check if we're near a known opening trap
            try:
                from services.verified_opening_traps import get_applicable_traps_for_moves
                from services.coaching_library import get_coach_move_text

                detected_opening = session_doc.get("detected_opening") or session_doc.get("opening_to_teach") or ""
                all_moves_san = [m.get("move", "") for m in move_history if m.get("move")]

                if detected_opening and len(all_moves_san) >= 3:
                    applicable = get_applicable_traps_for_moves(detected_opening, all_moves_san)
                    if applicable:
                        trap = applicable[0]
                        trap_id = getattr(trap, 'trap_id', trap.name.lower().replace(' ', '_'))

                        # Skip if user already dismissed this trap or already learned it
                        user_knows_trap = False
                        try:
                            from services.coach_memory import get_or_create_memory
                            memory = await get_or_create_memory(db, session_doc.get("user_id"))
                            if trap_id in memory.learning.traps_learned:
                                user_knows_trap = True
                        except Exception:
                            pass

                        if user_knows_trap:
                            logger.info(f"[TRAP] Skipping {trap.name} — user already knows it")
                            applicable = []

                        # Check if student is about to play the trap move
                        trap_setup_len = len(trap.setup_moves) if applicable else 0
                        moves_played = len(all_moves_san)

                        if applicable and moves_played < trap_setup_len:
                            # We're approaching the trap — hint
                            trap_text = get_coach_move_text(
                                "trap_hint",
                                trap_name=trap.name,
                                opening=trap.opening_name,
                                trap_move=trap.trap_move,
                                trap_explanation=trap.explanation,
                                move=last_coach_move.get("move", ""),
                                piece="", square="", target="", target_square="", defenders="",
                            )
                            if trap_text:
                                coach_explanation["trap_warning"] = {
                                    "name": trap.name,
                                    "hint": trap_text.get("explanation", ""),
                                    "question": "Do you want to learn it?",
                                    "offers_teaching": True,
                                    "trap_id": getattr(trap, 'trap_id', trap.name.lower().replace(' ', '_')),
                                    "actions": [
                                        {"label": "Teach me", "action": "learn_trap", "trap_id": getattr(trap, 'trap_id', trap.name.lower().replace(' ', '_'))},
                                        {"label": "I understand", "action": "dismiss_trap", "trap_id": getattr(trap, 'trap_id', trap.name.lower().replace(' ', '_'))},
                                    ],
                                }
                                logger.info(f"[TRAP] Approaching: {trap.name}")
                        elif moves_played == trap_setup_len:
                            # Student's next move is the trap decision point
                            coach_explanation["trap_warning"] = {
                                "name": trap.name,
                                "is_decision_point": True,
                                "hint": f"This is the critical moment. The {trap.name} happens right here.",
                                "trap_move": trap.trap_move,
                            }
                            # Store trap state so we can check if they fell for it
                            await db.coach_sessions.update_one(
                                {"session_id": session_id},
                                {"$set": {
                                    "active_trap": {
                                        "trap_id": trap.trap_id,
                                        "name": trap.name,
                                        "trap_move": trap.trap_move,
                                        "explanation": trap.explanation,
                                        "refutation": trap.refutation,
                                        "opening": trap.opening_name,
                                    }
                                }}
                            )
                            logger.info(f"[TRAP] Decision point: {trap.name}, trap move={trap.trap_move}")
            except Exception as trap_err:
                logger.debug(f"Trap detection failed: {trap_err}")

            result["coach_move_coaching"] = coach_explanation
        except Exception as e:
            logger.warning(f"Error generating coach move explanation: {e}")

    # Check if student fell for or avoided an active trap
    if phase in (None, "user_move") and last_user_move:
        try:
            active_trap = session_doc.get("active_trap")
            if active_trap:
                played = last_user_move.get("move", "")
                trap_move = active_trap.get("trap_move", "")
                trap_name = active_trap.get("name", "")

                # Normalize for comparison
                played_clean = played.replace("+", "").replace("#", "").lower()
                trap_clean = trap_move.replace("+", "").replace("#", "").lower()

                from services.coaching_library import get_coach_move_text

                if played_clean == trap_clean:
                    # Student FELL for the trap
                    trap_text = get_coach_move_text(
                        "trap_fell_for",
                        trap_name=trap_name,
                        opening=active_trap.get("opening", ""),
                        trap_move=trap_move,
                        trap_explanation=active_trap.get("explanation", ""),
                        move=played, piece="", square="", target="", target_square="", defenders="",
                    )
                    if trap_text:
                        result["trap_result"] = {
                            "fell_for": True,
                            "name": trap_name,
                            "explanation": trap_text.get("explanation", ""),
                            "question": trap_text.get("question", ""),
                        }
                    logger.info(f"[TRAP] Student FELL for {trap_name}")
                else:
                    # Student AVOIDED the trap
                    trap_text = get_coach_move_text(
                        "trap_avoided",
                        trap_name=trap_name,
                        opening=active_trap.get("opening", ""),
                        trap_move=trap_move,
                        trap_explanation="",
                        move=played, piece="", square="", target="", target_square="", defenders="",
                    )
                    if trap_text:
                        result["trap_result"] = {
                            "fell_for": False,
                            "name": trap_name,
                            "explanation": trap_text.get("explanation", ""),
                        }
                    logger.info(f"[TRAP] Student AVOIDED {trap_name}")

                # Clear the active trap
                await db.coach_sessions.update_one(
                    {"session_id": session_id},
                    {"$unset": {"active_trap": ""}}
                )
        except Exception as trap_check_err:
            logger.debug(f"Trap result check failed: {trap_check_err}")

    # === PRE-MOVE TRAP PROMPT ===
    # After coach plays, check if the CURRENT position has a trap opportunity
    # for the user. Show it BEFORE they make their next move.
    if phase in (None, "coach_move"):
        try:
            from services.trap_detection_service import detect_trap_opportunities, generate_trap_coaching_message

            # Get current FEN (after coach's move)
            current_fen = session_doc.get("current_fen", "")
            if current_fen:
                current_board = chess.Board(current_fen)
                uc = chess.WHITE if user_color == "white" else chess.BLACK

                pre_traps = detect_trap_opportunities(current_board, uc)
                if pre_traps:
                    best = pre_traps[0]
                    if best.escape_count <= 2:  # Only prompt for serious traps
                        result["pre_move_trap"] = {
                            "target_square": best.target_square,
                            "target_piece": best.target_piece,
                            "escape_count": best.escape_count,
                            "escape_squares": best.escape_squares,
                            "message": f"Before you move — their {best.target_piece} on {best.target_square} has only {best.escape_count} escape square{'s' if best.escape_count != 1 else ''}. Can you restrict it?",
                            "trap_level": best.trap_level,
                            "is_trappable_in_2": best.is_trappable_in_2,
                            "trap_sequence": best.trap_sequence,
                            "reduction_moves": [
                                {"move_san": r["move_san"], "from": r["from"], "to": r["to"]}
                                for r in best.reduction_moves[:2]
                            ],
                        }
        except Exception as pre_trap_err:
            logger.debug(f"Pre-move trap detection failed (non-fatal): {pre_trap_err}")

    # A completed geometry payload replaces the routine coach-move card for this
    # response, so text and board marks arrive together and only one lesson speaks.
    if phase in (None, "coach_move"):
        try:
            from services.board_geometry_service import build_pwc_moment
            geometry_moment = await build_pwc_moment(
                db,
                session_doc,
                allow_surface=(
                    not result.get("pre_move_trap")
                    and not session_doc.get("active_puzzle")
                ),
            )
            if geometry_moment:
                result["geometry_moment"] = geometry_moment
                result["coach_move_coaching"] = None
        except Exception as _geometry_error:
            logger.warning(f"geometry moment failed (non-fatal): {_geometry_error}")

    # === SNAPSHOT: Save the complete interactive-feedback response ===
    # This is the FULL payload the frontend receives — everything shown in the sidebar
    try:
        feedback_snapshot = {
            "ts": datetime.now(timezone.utc).isoformat(),
            "by": "feedback_response",
            "phase": phase,
            "full_response": {
                k: v for k, v in result.items()
                if k not in ("_id",)  # exclude mongo internals
            },
        }
        await db.coach_sessions.update_one(
            {"session_id": session_id},
            {"$push": {"move_snapshots": feedback_snapshot}}
        )
    except Exception:
        pass

    return result


def _transform_to_fun_language(feedback: Dict, severity: str, move_san: str) -> str:
    """Transform feedback to fun V5 language."""
    piece = feedback.get("piece_moved", "")
    
    if severity in ["good", "best", "great"]:
        return feedback.get("coaching_message") or f"Nice! {move_san} is a solid choice!"
    
    if "knight" in piece.lower() or (move_san and move_san[0] == "N"):
        if severity in ["blunder", "mistake"]:
            return f"{move_san} gets your knight in trouble!"
        return f"Hmm, {move_san} — is that the best square for your knight?"

    if "bishop" in piece.lower() or (move_san and move_san[0] == "B"):
        return f"Your bishop looks passive after {move_san}."

    if "pawn" in piece.lower():
        return f"Careful with {move_san} — pawns can't go backwards!"
    
    if severity == "blunder":
        return f"Oops! {move_san} is a blunder - let's see why."
    if severity == "mistake":
        return f"{move_san} is a mistake - there was something better."
    if severity == "inaccuracy":
        return f"{move_san} is okay, but there's a stronger idea."
    
    return feedback.get("coaching_message") or f"Let's look at {move_san}."



@router.get("/v5/session/{session_id}/moves")
async def get_v5_session_moves_coaching(
    session_id: str,
    user: User = Depends(get_current_user)
):
    """
    Get V5 coaching for all moves in a session.
    
    This allows the frontend to display a full game review with V5 coaching
    after a Play with Coach session ends.
    
    Returns:
    - moves: List of moves with V5 coaching for each
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    
    # Verify session belongs to user
    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")
    
    # Check if V5 analysis already exists
    v5_data = session_doc.get("v5_coaching_data")
    if v5_data:
        return {"moves": v5_data, "cached": True}
    
    # If not, generate it now (for completed sessions)
    if session_doc.get("status") == "ended":
        from services.shared_coaching_v5 import generate_move_coaching, CoachingContext
        
        moves_data = []
        pgn = session_doc.get("pgn", "")
        user_color = session_doc.get("user_color", "white")
        is_user_white = user_color.lower() == "white"
        
        # Parse PGN and generate coaching for each move
        try:
            import chess.pgn
            import io
            
            game = chess.pgn.read_game(io.StringIO(pgn))
            if game:
                board = game.board()
                move_number = 0
                replay_history_san: list = []

                # Compute strong openings + style ONCE per replay (cached in service too)
                _strong_replay = set()
                _style_replay = {}
                try:
                    from services.player_performance import get_strong_openings, get_player_style
                    _uid_r = session_doc.get("user_id")
                    _strong_replay = await get_strong_openings(db, _uid_r)
                    _style_replay = await get_player_style(db, _uid_r)
                except Exception:
                    pass

                for move in game.mainline_moves():
                    move_number += 1
                    is_user_move = (board.turn == chess.WHITE) == is_user_white
                    fen_before = board.fen()
                    move_san = board.san(move)
                    
                    # Determine phase
                    fullmove = board.fullmove_number
                    if fullmove <= 10:
                        phase = "opening"
                    elif fullmove <= 30:
                        phase = "middlegame"
                    else:
                        phase = "endgame"
                    
                    # Get evaluation data if available
                    move_evals = session_doc.get("move_evaluations", [])
                    eval_data = next((e for e in move_evals if e.get("move_number") == move_number), {})
                    
                    context = CoachingContext.LIVE_AFTER_USER if is_user_move else CoachingContext.LIVE_AFTER_COACH
                    
                    replay_history_san.append(move_san)
                    coaching = await generate_move_coaching(
                        board_before=board,
                        move=move,
                        best_move_san=eval_data.get("best_move"),
                        pv_after_played=eval_data.get("pv_after_played", []),
                        pv_after_best=eval_data.get("pv_after_best", []),
                        cp_loss=eval_data.get("cp_loss", 0),
                        phase=phase,
                        is_user_move=is_user_move,
                        context=context,
                        user_color=user_color,
                        user_rating=coaching_rating_of(session_doc),
                        move_history_san=list(replay_history_san),
                        strong_openings=_strong_replay,
                        player_style=_style_replay,
                        # Single-source narrative inputs (evals are white-POV
                        # pawns in session move_evaluations → ×100 to cp).
                        eval_before_cp=int(round((eval_data.get("eval_before") or 0) * 100)),
                        eval_after_cp=int(round((eval_data.get("eval_after") or 0) * 100)),
                        move_evaluations=move_evals or None,
                    )

                    board.push(move)
                    
                    moves_data.append({
                        "move_number": move_number,
                        "move_san": move_san,
                        "fen_before": fen_before,
                        "fen_after": board.fen(),
                        "is_user_move": is_user_move,
                        **coaching.to_dict()
                    })
                
                # Cache the V5 data
                await db.coach_sessions.update_one(
                    {"session_id": session_id},
                    {"$set": {"v5_coaching_data": moves_data}}
                )
                
                return {"moves": moves_data, "cached": False}
        except Exception as e:
            logger.error(f"Error generating V5 session coaching: {e}")
            raise HTTPException(status_code=500, detail=str(e))
    
    return {"moves": [], "message": "Session still in progress"}


@router.post("/candidates")
async def get_candidate_moves(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """
    Get 3 best candidate moves for the current position with simple explanations.
    
    This is the CORE of smart coaching — shows the player what to think about
    BEFORE they move. Each candidate has a plain-English explanation of its idea.
    
    Body:
    - session_id: Current game session
    
    Returns:
    - candidates: [{move, idea, move_type, is_best}]
    - position_hint: A simple hint about what to look for in this position
    """
    global db
    import chess
    from services.shared_coaching_v5 import get_stockfish_candidates

    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")

    session_id = request.get("session_id")
    if not session_id:
        raise HTTPException(status_code=400, detail="session_id is required")

    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")

    current_fen = session_doc.get("current_fen")
    if not current_fen:
        raise HTTPException(status_code=400, detail="No position available")

    try:
        board = chess.Board(current_fen)
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid position")

    # Get top 3 moves from Stockfish with ideas
    candidates = await get_stockfish_candidates(board, num_moves=3, depth=10)

    result = []
    for c in candidates:
        result.append({
            "move": c.move,
            "idea": c.idea,
            "move_type": c.move_type,
            "is_best": c.is_best,
        })

    # Generate a simple position hint
    hint = _generate_position_hint(board)

    return {
        "candidates": result,
        "position_hint": hint,
        "fen": current_fen,
    }


def _generate_position_hint(board: chess.Board) -> str:
    """Simple hint about what to focus on in this position."""
    import chess

    move_count = board.fullmove_number

    # Opening
    if move_count <= 5:
        undeveloped = 0
        back_rank = 0 if board.turn == chess.WHITE else 7
        for sq in chess.SQUARES:
            piece = board.piece_at(sq)
            if piece and piece.color == board.turn and piece.piece_type in [chess.KNIGHT, chess.BISHOP]:
                if chess.square_rank(sq) == back_rank:
                    undeveloped += 1

        if undeveloped >= 2:
            return "Get your pieces out! Develop knights and bishops toward the center."
        if not board.has_castling_rights(board.turn):
            return "Good — you've castled. Now think about what your pieces are aiming at."
        if board.has_castling_rights(board.turn):
            return "Think about castling soon. Get your king safe."
        return "Control the center. Develop your pieces."

    # Check if in check
    if board.is_check():
        return "You're in check. Deal with it first."

    # Middlegame
    if move_count <= 25:
        # Check for hanging pieces
        for sq in chess.SQUARES:
            piece = board.piece_at(sq)
            if piece and piece.color != board.turn and piece.piece_type != chess.KING:
                if board.is_attacked_by(board.turn, sq) and not board.is_attacked_by(not board.turn, sq):
                    return "Look carefully — your opponent has an undefended piece. Can you take it?"

        return "Look for captures, checks, and threats. What's the most active move?"

    # Endgame
    return "Endgame time. Push your passed pawns and activate your king."


@router.post("/opening-guide")
async def get_opening_guide(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """
    Get curriculum-based opening guidance for the current game position.
    
    Reads from the opening curriculum tree and tells the player:
    - What to play next (and why)
    - The plan going forward
    - Any trap warnings
    - A golden rule to remember
    
    Body:
    - session_id: Current game session
    - opening_key: Which opening curriculum to use (default: auto-detect)
    """
    global db
    from services.opening_curriculum_engine import get_opening_guidance

    session_id = request.get("session_id")
    opening_key = request.get("opening_key") or session_doc.get("teaching_opening") if session_id else None

    if not session_id:
        raise HTTPException(status_code=400, detail="session_id is required")

    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")

    user_color = session_doc.get("user_color", "white")

    # Get move history as SAN list
    move_history = session_doc.get("move_history", [])
    moves_san = []
    for m in move_history:
        if isinstance(m, dict):
            moves_san.append(m.get("san", m.get("move", "")))
        elif isinstance(m, str):
            moves_san.append(m)

    # Auto-detect opening from moves (after 3+ moves)
    if not opening_key and len(moves_san) >= 3:
        opening_key, _od = _detect_opening_from_moves(moves_san, user_color)
        if opening_key and _od >= 3:
            await db.coach_sessions.update_one(
                {"session_id": session_id},
                {"$set": {"teaching_opening": opening_key}}
            )
    
    # Still no opening detected — too early or unknown
    if not opening_key:
        opening_key = session_doc.get("teaching_opening")

    # Get user's assessment of this opening (cached per session)
    assessment = session_doc.get("opening_assessment")
    if not assessment:
        from services.opening_assessment_service import assess_opening_knowledge
        assessment = await assess_opening_knowledge(db, user.user_id, opening_key)
        # Cache it on the session so we don't re-compute every move
        await db.coach_sessions.update_one(
            {"session_id": session_id},
            {"$set": {"opening_assessment": assessment}}
        )

    guidance = get_opening_guidance(opening_key, moves_san, user_color, assessment=assessment)

    # Detect opening + user's performance after 2+ moves
    opening_info = None
    if len(moves_san) >= 3 and opening_key:
        from services.opening_curriculum_engine import _load_curriculum
        curriculum = _load_curriculum()
        opening_data = curriculum.get(opening_key, {})
        opening_name = opening_data.get("name", "")
        
        # Get user's stats for this opening from their games
        games_played = assessment.get("games_played", 0) if assessment else 0
        score = assessment.get("overall_score", 0) if assessment else 0
        
        if games_played == 0:
            status = "new"
            message = f"New opening! Let's learn the {opening_name} together."
        elif score >= 80:
            status = "strong"
            message = f"You know this well — {score}% accuracy from {games_played} games. Let's sharpen it."
        elif score >= 50:
            status = "learning"
            message = f"Getting there — {score}% accuracy from {games_played} games. Let's improve."
        else:
            status = "weak"
            message = f"Needs work — {score}% accuracy from {games_played} games. Focus time."
        
        opening_info = {
            "name": opening_name,
            "games_played": games_played,
            "score": score,
            "status": status,
            "message": message,
        }

    # ALWAYS include commentary about the coach's last move
    coach_move_commentary = None
    # Track the last coach move SAN for frontend display
    last_opponent_move_san = None
    if move_history:
        last_move = move_history[-1]
        if isinstance(last_move, dict) and last_move.get("by") == "coach":
            last_san = last_move.get("san", last_move.get("move", ""))
            last_fen = last_move.get("fen_before", "")
            last_opponent_move_san = last_san
            
            # Use curriculum commentary if available
            if guidance and guidance.get("opponent_commentary"):
                coach_move_commentary = guidance["opponent_commentary"]
            elif last_san and last_fen:
                try:
                    from services.move_intent_analyzer import analyze_move_intent
                    intent = analyze_move_intent(last_fen, last_san)
                    # Fix perspective — analyzer says "You" but this is the opponent
                    desc = intent.description.replace("You ", "Opponent ").replace("Your ", "Their ")
                    coach_move_commentary = desc
                except Exception:
                    coach_move_commentary = f"Opponent played {last_san}."
            elif last_san:
                coach_move_commentary = f"Opponent played {last_san}."

    if not guidance:
        result = {
            "has_guidance": coach_move_commentary is not None,
            "message": "Past the opening — play your best.",
            "opponent_commentary": coach_move_commentary,
            "last_opponent_move": last_opponent_move_san,
            "mode": "free",
        }
        if opening_info:
            result["opening_info"] = opening_info
        return result

    if coach_move_commentary:
        guidance["opponent_commentary"] = coach_move_commentary
    guidance["last_opponent_move"] = last_opponent_move_san

    result = {"has_guidance": True, **guidance}
    if opening_info:
        result["opening_info"] = opening_info
    return result


@router.get("/curriculum/openings")
async def get_curriculum_openings(user: User = Depends(get_current_user)):
    """Get available opening curriculums."""
    from services.opening_curriculum_engine import get_available_openings, get_opening_summary

    openings = get_available_openings()
    result = []
    for o in openings:
        summary = get_opening_summary(o["key"])
        result.append({**o, **(summary or {})})

    return {"openings": result}


@router.post("/smart-feedback")
async def get_smart_move_feedback(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """
    Smart coaching feedback — analyzes WHAT the player was trying to do,
    acknowledges their intent, then explains if there's something better.
    
    Rating-filtered: doesn't comment on minor inaccuracies for low-rated players.
    
    Body:
    - session_id: Current game session
    - move_san: The move the player just made
    - fen_before: Position before the move
    """
    global db
    import chess
    from services.smart_coach_feedback import generate_smart_feedback
    from stockfish_service import StockfishEngine

    session_id = request.get("session_id")
    move_san = request.get("move_san")
    fen_before = request.get("fen_before")

    if not all([session_id, move_san, fen_before]):
        raise HTTPException(status_code=400, detail="session_id, move_san, and fen_before required")

    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")

    # Get user rating
    user_rating = session_doc.get("user_rating", 1200)

    # Get Stockfish evaluation
    best_move_san = ""
    cp_loss = 0
    eval_before = 0
    eval_after = 0
    is_best = False
    is_candidate = False

    try:
        engine = StockfishEngine()
        engine.start()
        try:
            board = chess.Board(fen_before)
            eval_before_cp, _ = engine.evaluate_position(board, depth=14)
            eval_before = eval_before_cp / 100.0

            # Get best move
            best_info = engine.get_best_move(board, depth=14)
            if best_info:
                best_move_obj = best_info.get("move")
                if best_move_obj:
                    best_move_san = board.san(best_move_obj)

            # Check top 3 for candidate
            result = engine.analyze_multipv(board, depth=12, num_moves=3)
            top_moves = [board.san(r["move"]) for r in (result or []) if "move" in r]
            is_best = move_san == best_move_san
            is_candidate = move_san in top_moves

            # Eval after
            user_move = board.parse_san(move_san)
            board.push(user_move)
            eval_after_cp, _ = engine.evaluate_position(board, depth=14)
            eval_after = eval_after_cp / 100.0

            # Calculate cp_loss from user's perspective
            user_color = session_doc.get("user_color", "white")
            if user_color == "white":
                cp_loss = max(0, int(eval_before_cp - eval_after_cp))
            else:
                cp_loss = max(0, int(eval_after_cp - eval_before_cp))

        finally:
            engine.stop()
    except Exception as e:
        logger.warning(f"Stockfish eval failed: {e}")

    feedback = generate_smart_feedback(
        fen=fen_before,
        move_san=move_san,
        best_move_san=best_move_san,
        cp_loss=cp_loss,
        user_rating=user_rating,
        eval_before=eval_before,
        eval_after=eval_after,
        is_best=is_best,
        is_candidate=is_candidate,
    )

    if feedback is None:
        return {"has_feedback": False, "message": ""}

    return {"has_feedback": True, **feedback}


@router.get("/opening-assessment")
async def get_opening_assessment(
    opening: str = "london_system",
    user: User = Depends(get_current_user)
):
    """
    Assess user's knowledge of a specific opening from their game history.
    
    Returns what they know, what they don't, and what to train next.
    """
    global db
    from services.opening_assessment_service import assess_opening_knowledge

    result = await assess_opening_knowledge(db, user.user_id, opening)
    return result


@router.get("/pregame-intro")
async def get_pregame_intro_endpoint(
    opening: str = "london_system",
    user: User = Depends(get_current_user)
):
    """
    Get the pre-game introduction for structured training.
    
    Shows before "Start Game":
    - What opening we're learning
    - What the user already knows
    - What we'll focus on today
    """
    global db
    from services.opening_assessment_service import get_pregame_intro

    return await get_pregame_intro(db, user.user_id, opening)


@router.get("/geometry")
async def get_geometry_plans_endpoint(
    fen: str,
    user_color: str = "white",
    user: User = Depends(get_current_user),
):
    """Living plan overlay (Phase 1) — verified geometric plans for BOTH sides
    (pins / forks / loose targets / open files / latent lines) as arrows + zones
    for the PWC board. Distilled to the top ~2 per side. Behind
    PWC_GEOMETRY_ARROWS (default off). docs/coach_geometry_arrows_scope.md."""
    import os as _os
    if _os.environ.get("PWC_GEOMETRY_ARROWS", "false").lower() != "true":
        return {"plans": []}
    try:
        from services.geometry_plans import find_plans
        return {"plans": find_plans(fen, user_color, per_side=2)}
    except Exception as _e:
        logger.warning(f"[geometry] plan detection failed: {_e}")
        return {"plans": []}


@router.post("/geometry-moment/respond")
async def respond_to_geometry_moment(
    request: Dict = Body(...),
    user: User = Depends(get_current_user),
):
    """Reveal or skip the single learner-controlled geometry moment."""
    global db
    from services.board_geometry_service import respond_to_pwc_moment
    result = await respond_to_pwc_moment(
        db,
        user.user_id,
        str(request.get("session_id") or ""),
        str(request.get("event_id") or ""),
        str(request.get("action") or "skip"),
    )
    if result.get("error"):
        raise HTTPException(status_code=404, detail=result["error"])
    return result


@router.post("/position/read")
async def read_position_general(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """Read a position — what's happening on the board? General endpoint (no session needed)."""
    fen = request.get("fen", "")
    user_color = request.get("user_color", "white")

    if not fen:
        raise HTTPException(status_code=400, detail="fen required")

    try:
        from services.position_intelligence import read_board_deep
        result = await read_board_deep(fen, user_color=user_color, user_rating=1200)
        return result
    except Exception as e:
        # Fallback to deterministic
        from services.position_intelligence import read_board_like_a_coach
        result = read_board_like_a_coach(fen, user_color=user_color, user_rating=1200)
        return result


@router.post("/position/explore-lines")
async def explore_lines(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """
    Explore branching lines from a position.

    Given a FEN + best move, returns:
    1. Main line (best play for both sides)
    2. "But what if...?" branches (opponent's alternatives + why they fail)

    This teaches WHY a move is good, not just THAT it's good.
    """
    fen = request.get("fen", "")
    best_move_san = request.get("best_move", "")

    if not fen or not best_move_san:
        raise HTTPException(status_code=400, detail="fen and best_move required")

    try:
        import chess as chess_mod
        import chess.engine

        board = chess_mod.Board(fen)
        best_move = board.parse_san(best_move_san)

        from config import STOCKFISH_PATH as _configured_sf
        transport, engine = await chess.engine.popen_uci(
            _configured_sf or "/usr/games/stockfish")

        try:
            PIECE_NAMES = {chess_mod.PAWN: "pawn", chess_mod.KNIGHT: "knight", chess_mod.BISHOP: "bishop",
                           chess_mod.ROOK: "rook", chess_mod.QUEEN: "queen", chess_mod.KING: "king"}

            # 1. Play the best move
            board_after = board.copy()
            board_after.push(best_move)

            # 2. Get opponent's top 3 responses (MultiPV)
            opp_responses = await engine.analyse(
                board_after,
                chess.engine.Limit(depth=14),
                multipv=3
            )

            branches = []
            for i, info in enumerate(opp_responses):
                if "pv" not in info or not info["pv"]:
                    continue

                opp_move = info["pv"][0]
                opp_san = board_after.san(opp_move)

                # Get eval after opponent's response
                score = info.get("score")
                if score:
                    opp_eval = score.relative.score(mate_score=10000) if not score.is_mate() else (10000 if score.relative.mate() > 0 else -10000)
                else:
                    opp_eval = 0

                # Play opponent's move
                board_after_opp = board_after.copy()
                board_after_opp.push(opp_move)

                # Get user's best reply to this opponent response
                user_reply_info = await engine.analyse(
                    board_after_opp,
                    chess.engine.Limit(depth=12),
                    multipv=1
                )

                user_reply_san = ""
                user_reply_fen = board_after_opp.fen()
                final_eval = opp_eval
                continuation = []

                if user_reply_info and user_reply_info[0].get("pv"):
                    # Play the FULL Stockfish PV — let the engine decide when position is quiet
                    # Don't try to detect "exchange settled" ourselves — Stockfish already did
                    full_pv = user_reply_info[0]["pv"]

                    temp = board_after.copy()
                    continuation.append({"move": opp_san, "by": "opponent"})
                    temp.push(opp_move)

                    user_turn = True
                    PIECE_VALUES = {chess_mod.PAWN: 1, chess_mod.KNIGHT: 3, chess_mod.BISHOP: 3,
                                    chess_mod.ROOK: 5, chess_mod.QUEEN: 9, chess_mod.KING: 0}

                    # Material BEFORE the line starts
                    w_mat_before = sum(PIECE_VALUES.get(p.piece_type, 0) for p in temp.piece_map().values() if p.color == chess_mod.WHITE)
                    b_mat_before = sum(PIECE_VALUES.get(p.piece_type, 0) for p in temp.piece_map().values() if p.color == chess_mod.BLACK)

                    for pv_idx, pv_move in enumerate(full_pv[:10]):
                        try:
                            pv_san = temp.san(pv_move)
                            is_cap = temp.is_capture(pv_move)
                            gives_check = temp.gives_check(pv_move)
                            who = "you" if user_turn else "opponent"

                            # Describe what this move does
                            move_desc = None
                            if gives_check:
                                temp.push(pv_move)
                                if temp.is_checkmate():
                                    move_desc = "Checkmate"
                                else:
                                    move_desc = "Check"
                                temp.pop()
                            if is_cap:
                                captured = temp.piece_at(pv_move.to_square)
                                if captured:
                                    cap_name = PIECE_NAMES.get(captured.piece_type, "piece")
                                    move_desc = f"Takes {cap_name}" if not move_desc else f"{move_desc} and takes {cap_name}"

                            continuation.append({
                                "move": pv_san,
                                "by": who,
                                "is_impact": False,
                                "impact": move_desc,
                            })

                            temp.push(pv_move)
                            user_turn = not user_turn

                            if move_desc == "Checkmate":
                                continuation[-1]["is_impact"] = True
                                break

                        except Exception:
                            break

                    # Evaluate the FINAL position after the full line
                    final_score = user_reply_info[0].get("score")
                    if final_score:
                        final_eval = final_score.relative.score(mate_score=10000) if not final_score.is_mate() else 10000

                    # Material at the end
                    user_is_white = board.turn == chess_mod.WHITE
                    w_mat_after = sum(PIECE_VALUES.get(p.piece_type, 0) for p in temp.piece_map().values() if p.color == chess_mod.WHITE)
                    b_mat_after = sum(PIECE_VALUES.get(p.piece_type, 0) for p in temp.piece_map().values() if p.color == chess_mod.BLACK)

                    # Net material change from user's perspective
                    user_mat_change = (w_mat_after - b_mat_after) - (w_mat_before - b_mat_before)
                    if not user_is_white:
                        user_mat_change = -user_mat_change

                    # Add final outcome
                    outcome = ""
                    if user_mat_change >= 8:
                        outcome = "You win the queen"
                    elif user_mat_change >= 4:
                        outcome = "You win major material"
                    elif user_mat_change >= 2:
                        outcome = "You win a piece"
                    elif user_mat_change >= 1:
                        outcome = "You win a pawn"
                    elif user_mat_change <= -4:
                        outcome = "You lose material"
                    elif user_mat_change <= -1:
                        outcome = "You lose a pawn"
                    elif final_eval and final_eval > 200:
                        outcome = "You have a winning position"
                    elif final_eval and final_eval < -200:
                        outcome = "You're in trouble"
                    else:
                        outcome = "Position is roughly equal"

                    # Mark outcome on last move
                    if continuation:
                        continuation.append({
                            "move": "",
                            "by": "result",
                            "is_impact": True,
                            "impact": outcome,
                        })

                    if final_eval is None and final_score:
                        final_eval = final_score.relative.score(mate_score=10000) if not final_score.is_mate() else 10000

                    _ = final_eval  # Suppress unused warning
                    if False:  # Dead code guard — was "if not impact_found"
                        # Describe outcome based on eval
                        if abs(final_eval) >= 300:
                            continuation.append({
                                "move": "",
                                "by": "result",
                                "is_impact": True,
                                "impact": "Winning position" if final_eval > 0 else "Lost position",
                            })

                # Describe what opponent's move does
                opp_piece = board_after.piece_at(opp_move.from_square)
                opp_piece_name = PIECE_NAMES.get(opp_piece.piece_type, "piece") if opp_piece else "piece"
                is_capture = board_after.is_capture(opp_move)

                if is_capture:
                    captured = board_after.piece_at(opp_move.to_square)
                    cap_name = PIECE_NAMES.get(captured.piece_type, "piece") if captured else "piece"
                    opp_desc = f"Takes your {cap_name}"
                elif board_after.gives_check(opp_move):
                    opp_desc = "Gives check"
                else:
                    to_sq = chess_mod.square_name(opp_move.to_square)
                    opp_desc = f"Moves {opp_piece_name} to {to_sq}"

                # Is this the main line or an alternative?
                is_main = i == 0

                branches.append({
                    "opponent_move": opp_san,
                    "opponent_description": opp_desc,
                    "your_reply": user_reply_san,
                    "continuation": continuation,
                    "is_main_line": is_main,
                    "label": "What actually happens" if is_main else f"What if {opp_desc.lower()}?",
                    "outcome_eval": final_eval,
                    "fen_after_opponent": board_after_opp.fen(),
                })

            return {
                "fen": fen,
                "best_move": best_move_san,
                "fen_after_best": board_after.fen(),
                "branches": branches,
            }

        finally:
            await engine.quit()

    except Exception as e:
        logger.error(f"Explore lines failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/read-position")
async def read_position_endpoint(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """
    Read a position — what should the player NOTICE?
    Returns top 2-3 features adapted to rating.
    """
    global db
    from services.position_reader import read_position

    session_id = request.get("session_id")
    if not session_id:
        raise HTTPException(status_code=400, detail="session_id required")

    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")

    fen = session_doc.get("current_fen")
    user_color = session_doc.get("user_color", "white")
    user_rating = session_doc.get("user_rating", 1200)

    return read_position(fen, user_color, user_rating)


# ─── EVALUATE PENDING MOVE (Fast Path) ────────────────────────────

@router.post("/evaluate-pending")
async def evaluate_pending_move(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """
    Ultra-fast pending move evaluation.
    Target: P95 < 400ms.

    Returns shouldAutoCommit + optional coachingMoment.
    No LLM. No deep search. Warm Stockfish only.
    """
    import time as _time
    start = _time.monotonic()

    session_id = request.get("sessionId")
    fen_before = request.get("fenBefore")
    uci = request.get("uci")
    move_index_preview = request.get("moveIndexPreview", 0)
    user_rating = request.get("userRating", 1200)

    if not session_id or not fen_before or not uci:
        return {"shouldAutoCommit": True, "coachingMoment": None, "coachingDecision": {"layer": "silent"}, "checklist": {}, "weaknesses": [], "playerProfile": None, "commentary": None}

    try:
        from services.fast_eval_service import fast_eval, detect_signals_fast
        from services.message_decision_engine import (
            ENABLE_DECISION_ENGINE, SessionMemory, MoveSignals,
            generate_candidates, score_candidates, select_winner, THRESHOLDS,
        )

        # Get session for cached eval and user patterns
        session_doc = await db.coach_sessions.find_one(
            {"session_id": session_id},
            {"_id": 0, "evaluations": 1, "user_color": 1, "user_id": 1, "move_history": 1,
             "coaching_decisions": 1, "last_coaching_move_index": 1,
             "opening_to_teach": 1, "opening_key": 1, "opening_teaching_active": 1,
             "opening_teaching_moves": 1, "opening_teaching_index": 1,
             "behavior_summary": 1, "experience_version": 1, "game_mode": 1,
             "coaching_context": 1, "user_rating": 1, "current_fen": 1,
             "pwc_v2_shadow_enabled": 1, "remaining_interventions": 1,
             "v5_fired_principles": 1, "v5_fired_state_keys": 1,
             "pwc2": 1}
        )
        if not session_doc:
            return {"shouldAutoCommit": True, "coachingMoment": None, "coachingDecision": {"layer": "silent"}, "checklist": {}, "weaknesses": [], "playerProfile": None, "commentary": None}
        if session_doc.get("user_id") != user.user_id:
            raise HTTPException(status_code=403, detail="Not your session")

        # Unified V1 owns one controller and one verified narration path. It
        # exits before any legacy focus reader, template picker, gap filler,
        # opening enforcer, or behavioral message generator can compete.
        from services.pwc_experience import UNIFIED_V1_EXPERIENCE
        if session_doc.get("experience_version") == UNIFIED_V1_EXPERIENCE:
            evaluate_unified_pending = _unified_coaching(session_doc).evaluate_unified_pending

            unified_response = await evaluate_unified_pending(
                session_doc=session_doc,
                fen_before=fen_before,
                uci=uci,
                user_rating=coaching_rating_of(session_doc),
            )
            engine_evidence = unified_response.pop("_engineEvidence", {})
            unified_decision = unified_response.get("coachingDecision") or {}
            move_key = f"{move_index_preview}:{uci}"
            decision_created_at = datetime.now(timezone.utc).isoformat()
            visible_layer = unified_decision.get("layer") in {
                "advisory", "critical_interrupt"
            }
            v2_shadow_packet = None
            if session_doc.get("pwc_v2_shadow_enabled"):
                try:
                    from coach_play.v2.shadow_conductor import (
                        build_bounded_shadow_packet_from_unified_response,
                    )

                    v2_shadow_packet = await build_bounded_shadow_packet_from_unified_response(
                        turn_id=move_key,
                        live_response=unified_response,
                        engine_evidence=engine_evidence,
                        fen_before=fen_before,
                        uci=uci,
                        coaching_context=session_doc.get("coaching_context"),
                        created_at=decision_created_at,
                    )
                except Exception as shadow_exc:
                    # Shadow evidence is observational. It must never change a
                    # live move, delay a response, or suppress verified V1.
                    logger.warning(
                        "[pwc-v2-shadow] comparison failed for %s: %s",
                        move_key,
                        shadow_exc,
                    )
            await db.coach_sessions.update_one(
                {
                    "session_id": session_id,
                    "user_id": user.user_id,
                    "coaching_decisions.move_key": {"$ne": move_key},
                },
                {"$push": {"coaching_decisions": {
                    "move_index": move_index_preview,
                    "move_key": move_key,
                    "source": unified_decision.get("source"),
                    "layer": unified_decision.get("layer", "silent"),
                    "category": unified_decision.get("category"),
                    "concept_key": unified_decision.get("conceptKey"),
                    "text": unified_decision.get("text"),
                    "move_quality": engine_evidence.get("move_quality"),
                    "cp_loss": engine_evidence.get("cp_loss"),
                    "best_move": engine_evidence.get("best_move"),
                    "eval_before": engine_evidence.get("eval_before"),
                    "eval_after": engine_evidence.get("eval_after"),
                    "eval_valid": bool(engine_evidence.get("eval_valid")),
                    **_stored_proof(unified_decision.get("proof")),
                    "experience_version": UNIFIED_V1_EXPERIENCE,
                    "proposed_at": decision_created_at,
                    "delivered_at": decision_created_at if visible_layer else None,
                    "outcome": (
                        "awaiting_choice"
                        if unified_decision.get("layer") == "critical_interrupt"
                        else "delivered" if visible_layer else "silent"
                    ),
                    **(
                        {"pwc_v2_shadow": v2_shadow_packet}
                        if v2_shadow_packet is not None
                        else {}
                    ),
                }}},
            )
            return unified_response

        user_color = session_doc.get("user_color", "white")
        user_id = session_doc.get("user_id", "")

        # Load player weaknesses, strengths, and focus concept
        top_weaknesses = []
        player_profile_data = None
        focus_concept = None
        try:
            from services.player_behavior_tracker import (
                compute_top_weaknesses, get_focus_concept,
                get_weakness_score_boost, get_escalation_level,
                get_escalated_message, get_adaptive_hold_boost,
                SessionBehaviorTracker,
            )
            top_weaknesses = await compute_top_weaknesses(db, user_id, recent_games=10)
            focus_concept = await get_focus_concept(db, user_id)
        except Exception as e:
            logger.warning(f"[FAST-EVAL] Behavior tracker load failed: {e}")

        # Load player strength profile (domains, strongest, weakest)
        try:
            strength_doc = await db.player_strength_profiles.find_one(
                {"user_id": user_id},
                {"_id": 0, "domains": 1, "strongest": 1, "weakest": 1, "overall_score": 1, "overall_label": 1}
            )
            if strength_doc:
                domains = strength_doc.get("domains", {})
                player_profile_data = {
                    "strongest": strength_doc.get("strongest"),
                    "weakest": strength_doc.get("weakest"),
                    "overall_label": strength_doc.get("overall_label"),
                    "overall_score": strength_doc.get("overall_score"),
                    "domains": {
                        k: {"score": v.get("score", 0) if isinstance(v, dict) else 0,
                            "label": v.get("label", "") if isinstance(v, dict) else ""}
                        for k, v in domains.items()
                    } if domains else {},
                }
            if player_profile_data:
                logger.info(f"[FAST-EVAL] Profile loaded: strongest={player_profile_data.get('strongest')}")
            else:
                logger.warning(f"[FAST-EVAL] No strength profile found for user {user_id}")
        except Exception as e:
            logger.error(f"[FAST-EVAL] Strength profile load failed: {e}", exc_info=True)

        # Compute root behavioral problem (collapsed clusters)
        root_problem = None
        try:
            from services.root_behavior_engine import get_root_problem_for_session
            # Get recent thinking scores and active problems
            _thinking = await db.thinking_scores.find(
                {"user_id": user_id}, {"_id": 0, "habit_scores": 1}
            ).sort("calculated_at", -1).limit(5).to_list(5)
            _problems = await db.problem_lifecycle.find(
                {"user_id": user_id}, {"_id": 0, "category": 1, "count": 1}
            ).to_list(10)

            # Get current session behavior counts
            _session_behavior = session_doc.get("behavior_summary", {})
            root_problem = get_root_problem_for_session(_session_behavior, _thinking, _problems)
        except Exception as e:
            logger.warning(f"[FAST-EVAL] Root problem detection failed: {e}")

        # Load user's persistent focus
        user_focus = None
        try:
            from services.focus_engine import get_user_focus, get_enforcement_message
            user_focus = await get_user_focus(db, user_id)
        except Exception as e:
            logger.warning(f"[FAST-EVAL] Focus load failed: {e}")

        # Get or create session behavior tracker (cached on function)
        _behavior_cache = getattr(evaluate_pending_move, '_behavior_cache', {})
        if session_id not in _behavior_cache:
            _behavior_cache[session_id] = SessionBehaviorTracker()
            evaluate_pending_move._behavior_cache = _behavior_cache
        session_tracker = _behavior_cache[session_id]

        # ─── OPENING GUIDANCE + TRAP (compute BEFORE eval — instant, <1ms) ─────
        opening_guidance_data = None
        trap_warning_data = None
        _guidance_debug = {}
        try:
            teaching_opening = session_doc.get("opening_to_teach") or session_doc.get("opening_key")
            _ota = session_doc.get("opening_teaching_active")
            _guidance_debug = {"teaching_opening": teaching_opening, "active": _ota}
            logger.info(f"[FAST-EVAL] Opening check: teaching_opening={teaching_opening}, active={_ota}")
            if teaching_opening and _ota:
                from services.opening_mastery_tracker import (
                    get_opening_mastery, get_move_guidance, get_trap_warning, get_phase_label
                )
                _mh = session_doc.get("move_history", [])
                mastery = await get_opening_mastery(db, user_id, teaching_opening)
                raw_phase = mastery.get("phase", "introduction")
                # Always use introduction phase during active teaching — guidance should always show
                phase = "introduction" if _ota else raw_phase
                # _mh does NOT include the pending move yet (it's not committed)
                # So the pending user move is at ply len(_mh)
                pending_ply = len(_mh)  # index of the move the user just played

                # Guidance for the move the user JUST played (was it correct?)
                current_guidance = get_move_guidance(teaching_opening, pending_ply, phase)
                # Coach's upcoming move idea (the response to user's move)
                coach_move_guidance = get_move_guidance(teaching_opening, pending_ply + 1, phase)
                # Guidance for the NEXT user move (after coach responds)
                next_guidance = get_move_guidance(teaching_opening, pending_ply + 2, phase)
                _guidance_debug.update({"ply": pending_ply, "raw_phase": raw_phase, "phase": phase, "mh_len": len(_mh), "has_current": current_guidance is not None, "has_coach": coach_move_guidance is not None, "has_next": next_guidance is not None, "next_arrow": next_guidance.get("arrow") if next_guidance else None})
                logger.info(f"[FAST-EVAL] Guidance: {_guidance_debug}")

                if next_guidance or coach_move_guidance:
                    opening_guidance_data = {
                        "opening_key": teaching_opening,
                        "phase": phase,
                        "phase_label": get_phase_label(phase),
                        "games_played": mastery.get("games_played", 0),
                    }
                    # Next user move guidance (with arrow)
                    if next_guidance:
                        opening_guidance_data["move_idea"] = next_guidance.get("idea")
                        opening_guidance_data["expected_move"] = next_guidance.get("move")
                        opening_guidance_data["arrow"] = next_guidance.get("arrow")
                    # Coach's move explanation (no arrow, just idea)
                    if coach_move_guidance:
                        opening_guidance_data["coach_move_idea"] = coach_move_guidance.get("idea")
                        opening_guidance_data["coach_move"] = coach_move_guidance.get("move")

                    # Check if user played the WRONG move for the opening
                    if current_guidance:
                        expected = current_guidance.get("move", "")
                        played_san = ""
                        try:
                            board_check = chess.Board(fen_before)
                            played_san = board_check.san(chess.Move.from_uci(uci))
                        except Exception:
                            pass
                        if expected and played_san and played_san.replace("+", "").replace("#", "").lower() != expected.replace("+", "").replace("#", "").lower():
                            # User deviated — tell them
                            opening_guidance_data["deviation"] = {
                                "played": played_san,
                                "expected": expected,
                                "idea": current_guidance.get("idea", ""),
                            }

                # Trap warning
                moves_played = [m.get("move", "") for m in _mh if isinstance(m, dict)]
                trap_warn = get_trap_warning(teaching_opening, moves_played)
                if trap_warn:
                    trap_warning_data = trap_warn
        except Exception as e:
            logger.warning(f"[FAST-EVAL] Pre-eval guidance failed: {e}")

        # Cache eval_before from last evaluation
        cached_eval = None
        evals = session_doc.get("evaluations", [])
        if evals:
            last_eval = evals[-1]
            # Stored from the student's side; the engine answers from White's.
            from services.coach_game_scores import white_side

            cached_eval = white_side(
                last_eval.get("eval_after") or last_eval.get("score"),
                session_doc.get("user_color"),
            )

        # ─── FAST STOCKFISH EVAL ─────
        # Run in a thread so the (synchronous) Stockfish call doesn't block the async
        # event loop and stall the /state + /messages polls. 2026-06-24.
        import asyncio as _asyncio
        eval_result = await _asyncio.get_event_loop().run_in_executor(
            None, fast_eval, fen_before, uci, cached_eval,
            # The same rating the unified path resolves at :6295. fast_eval
            # grades the move now, so it needs the student's band: its own
            # 300/120/60 ladder graded an 800 and an 1900 alike.
            coaching_rating_of(session_doc))

        # If fast_eval failed (all zeros), log it
        if eval_result.get("depth", 0) == 0 and eval_result.get("elapsed_ms", 0) > 500:
            logger.warning(f"[FAST-EVAL] Engine returned empty result, depth=0")

        # If fast_eval returned no useful data (cp_loss=0, no best_move),
        # we still proceed — the heuristic signals will decide.
        # But we should NOT trigger critical based on cp_loss alone if eval is broken.
        eval_is_valid = eval_result.get("depth", 0) > 0

        elapsed_eval = (_time.monotonic() - start) * 1000

        # Hard timeout check — still return checklist/commentary even on timeout.
        #
        # 2000, not 1000. Profiled per stage: the DB prelude is 65-272ms and
        # the engine is 907-1410ms, so a 1000ms budget was shorter than the
        # engine's real cost and we bailed to the degraded path on most
        # blunders. The browser races this against EVAL_TIMEOUT_MS = 3000
        # (useCoachFlow.js) -- we were giving up a full second before the
        # client would have.
        if elapsed_eval > 2000:
            logger.warning(f"[FAST-EVAL] Hard timeout at {elapsed_eval:.0f}ms")
            # Board reading even on timeout
            _timeout_commentary = None
            if not _timeout_commentary:
                try:
                    from services.position_intelligence import read_board_like_a_coach
                    _timeout_commentary = read_board_like_a_coach(fen_before, user_color, user_rating)
                except Exception:
                    pass

            # The EVALUATION already finished -- eval_result carries the quality
            # and the cp loss. What this branch used to discard was the cheap
            # half: choosing a sentence. And because harder positions take
            # longer to search, the budget was being blown precisely on the
            # moves that most needed saying something.
            #
            # Measured on the live server, each in a fresh session so nothing
            # was suppressed as a repeat:
            #
            #     159cp  mistake  advisory  "Stop. Your bishop on e6 is undefended."
            #     581cp  blunder  silent    -- nothing --
            #     479cp  blunder  silent    -- nothing --
            #
            # A player who hangs a queen got silence while a player who drifted
            # 1.5 pawns got coached. So on timeout we now still say the one
            # thing that matters. The skipped work is the expensive optional
            # enrichment below (escalation history, focus enforcement,
            # fundamentals); picking a template is microseconds.
            _to_decision = {
                "layer": "silent",
                "gamePhase": "opening" if move_index_preview < 24 else "middlegame",
            }
            _to_quality = eval_result.get("move_quality", "good")
            _to_cp = int(eval_result.get("cp_loss", 0) or 0)
            if eval_result.get("depth", 0) > 0 and _to_quality in ("mistake", "blunder"):
                try:
                    from services.coaching_templates import pick_template
                    _to_concept = "blunder" if _to_quality == "blunder" else "mistake"
                    # board_before/board_after are not bound this early in the
                    # function, so rebuild them from what the request gave us.
                    _to_bb = chess.Board(fen_before)
                    _to_ba = _to_bb.copy()
                    try:
                        _to_ba.push(chess.Move.from_uci(uci))
                    except Exception:
                        _to_ba = None
                    _to_detail = _get_move_detail(
                        _to_bb, _to_ba, user_color, _to_cp) if _to_ba else ""
                    _to_tmpl = pick_template(
                        "critical_interrupt", _to_concept,
                        {"detail": _to_detail}, session_id) or {}
                    _to_text = (_to_tmpl.get("text") or "").replace("{detail}", "").strip()
                    if _to_text:
                        _to_decision = {
                            # advisory, not critical_interrupt: the hold path is
                            # disabled (requires_hold is hard-coded False), and
                            # the client only renders a strip for ambient and
                            # advisory when it auto-commits. A critical layer
                            # here would be correct-looking and invisible.
                            "layer": "advisory",
                            "category": "critical_tactic",
                            "severity": "high" if _to_quality == "blunder" else "medium",
                            "text": _to_text,
                            "question": ({"prompt": _to_tmpl["question"]}
                                         if _to_tmpl.get("question") else None),
                            "conceptKey": _to_concept,
                            "requiresHold": False,
                            "minHoldMs": 0,
                            "showInTimeline": True,
                            "showInActiveStrip": True,
                            "gamePhase": _to_decision["gamePhase"],
                        }
                        logger.info(
                            f"[FAST-EVAL] timeout but spoke anyway: {_to_quality} "
                            f"{_to_cp}cp -> {_to_text[:60]!r}")
                except Exception as _to_exc:
                    logger.warning(f"[FAST-EVAL] timeout coaching failed: {_to_exc}")

            return {
                "shouldAutoCommit": True,
                "coachingDecision": _to_decision,
                "checklist": {},
                "weaknesses": [{"signal": w["signal"], "label": w["label"], "severity": w["severity"]} for w in top_weaknesses[:3]],
                "playerProfile": player_profile_data,
                "rootProblem": root_problem,
                "focusEnforcement": None,
                "userFocus": user_focus,
                "commentary": _timeout_commentary,
                "openingGuidance": opening_guidance_data,
                "trapWarning": trap_warning_data,
                "coachingMoment": None,
                "moveEvaluation": {
                    "moveQuality": eval_result.get("move_quality", "good"),
                    "cpLoss": eval_result.get("cp_loss", 0),
                    "bestMove": eval_result.get("best_move"),
                },
                "debug": {"elapsedMs": round(elapsed_eval), "depth": 0, "nodes": 0, "guidance": _guidance_debug},
            }

        # ─── SIGNAL DETECTION (< 5ms) ─────
        board_before = chess.Board(fen_before)
        move = chess.Move.from_uci(uci)
        board_after = board_before.copy()
        board_after.push(move)
        color = chess.WHITE if user_color == "white" else chess.BLACK

        fast_signals = detect_signals_fast(
            board_before, board_after, color, eval_result, evals
        )

        # Record signals in session behavior tracker
        try:
            session_tracker.record_signals(move_index_preview, fast_signals)
        except Exception:
            pass

        # ─── 4-LAYER COACHING DECISION ─────
        # Layer: silent / ambient / advisory / critical_interrupt
        # Critical = hold. Everything else = auto-commit with coaching strip.
        move_quality = eval_result.get("move_quality", "good")
        cp_loss_val = eval_result.get("cp_loss", 0)

        # What the engine ACTUALLY said, kept separate from the working value
        # below. fast_eval now reports "unknown" when the search did not
        # happen, and that is what the client is told -- CoachPlay paints
        # moveQuality straight onto the board as an instant label, so calling
        # an unevaluated move "good" put a tick on a hung queen.
        reported_quality = eval_result.get("move_quality", "good")

        # If eval is invalid (engine failed), DON'T trust move_quality for critical decisions.
        # Only trigger critical from heuristics if a real non-pawn piece is hanging.
        if not eval_is_valid:
            # Override: don't classify as mistake/blunder without real eval.
            # "unknown" is normalised here too, so every branch below keeps the
            # exact behaviour it had -- the heuristic fallbacks (hung_piece,
            # missed_threat) are what speak when the engine could not.
            if move_quality in ("mistake", "blunder", "unknown"):
                if move_quality != "unknown":
                    logger.info(f"[FAST-EVAL] Downgraded {eval_result.get('move_quality')} to good (eval invalid)")
                move_quality = "good"  # internal only — see reported_quality

        # ─── A MISSED MATE IN ONE IS NEVER "GOOD" ─────
        # The tester was shown Qe6+ badged "Good" on a card that named Qh5#
        # as the best move (report_2026-12-14, item 1). Mate scores make
        # cp_loss unreliable in exactly these positions, so the badge is
        # decided on the board instead: if a mate in one was there and the
        # move played did not mate, it is not a good move, whatever the
        # number said. check_mate_in_1 is the same is_checkmate() walk the
        # verification layer already uses.
        try:
            from chess_verification_layer import quality_after_missed_mate
            _was_called = (move_quality, reported_quality)
            move_quality = quality_after_missed_mate(board_before, board_after, move_quality)
            reported_quality = quality_after_missed_mate(
                board_before, board_after, reported_quality)
            if (move_quality, reported_quality) != _was_called:
                logger.info(
                    f"[FAST-EVAL] mate was on the board and the move played did "
                    f"not mate; {_was_called} -> {(move_quality, reported_quality)}"
                )
        except Exception as _e:
            logger.debug(f"[FAST-EVAL] missed-mate check skipped: {_e}")

        move_history = session_doc.get("move_history", [])
        move_number = len(move_history) // 2 + 1
        move_idx = len(move_history) - 1

        # Track last message move for "no silent gap" rule
        last_msg_move = session_doc.get("last_coaching_move_index", -10)
        moves_since_last_msg = move_idx - last_msg_move

        layer = "silent"
        category = None
        text = None
        question = None
        severity = None
        concept_key = None

        from services.coaching_templates import pick_template

        # ─── MISTAKE/BLUNDER HANDLING ─────
        # With the v2 Socratic coaching system, mistakes are teaching moments
        # that happen AFTER the move. Only hold for catastrophic blunders (4+ pawns).
        # Everything else auto-commits so the Socratic question can fire after.
        if move_quality in ("mistake", "blunder"):
            # Severity picks the LAYER. It must not decide whether there are
            # any words at all. The >=400cp case used to set layer and
            # severity and then fall straight past the template block below,
            # so the single worst class of move -- a hung queen, a lost rook --
            # was the one class that produced no text. Everything gentler got
            # coached.
            if move_quality == "blunder" and cp_loss_val >= 400:
                layer = "critical_interrupt"
                severity = "high"
            else:
                layer = "advisory"
                severity = "medium"

            if fast_signals.get("hung_piece"):
                hp = fast_signals["hung_piece"]
                concept_key = "hung_piece"
                category = "critical_tactic"
                tmpl = pick_template("critical_interrupt", "hung_piece",
                    {"piece": hp["piece"], "square": hp["square"]}, session_id)
            elif fast_signals.get("missed_threat"):
                mt = fast_signals["missed_threat"]
                concept_key = "ignored_threat"
                category = "critical_tactic"
                tmpl = pick_template("critical_interrupt", "ignored_threat",
                    {"piece": mt["piece"]}, session_id)
            elif fast_signals.get("ignored_capture"):
                ic = fast_signals["ignored_capture"]
                concept_key = "ignored_capture"
                category = "critical_tactic"
                tmpl = pick_template("critical_interrupt", "ignored_capture",
                    {"piece": ic["piece"], "square": ic["square"]}, session_id)
            elif fast_signals.get("lost_winning_position"):
                concept_key = "conversion_failure"
                category = "critical_tactic"
                tmpl = pick_template("critical_interrupt", "conversion_failure", {}, session_id)
            else:
                concept_key = "blunder" if move_quality == "blunder" else "mistake"
                category = "critical_tactic"
                # Generate position-specific detail
                detail = _get_move_detail(board_before, board_after, user_color, cp_loss_val)
                tmpl = pick_template("critical_interrupt", concept_key, {"detail": detail}, session_id)

            text = tmpl.get("text") or "This move needs another look."
            # Clean up empty {detail} placeholders
            if text and "{detail}" in text:
                text = text.replace("{detail}", "").strip()
            question = tmpl.get("question")

        # ─── ADVISORY (drift detection — BEFORE blunders happen) ─────
        # Advisory = "you should adjust". Identifies live issues.
        # Also catches heuristic issues when eval is invalid.
        elif move_quality == "inaccuracy" or (
            move_quality == "good" and (
                fast_signals.get("premature_attack") or
                fast_signals.get("loose_pieces_present") or
                (fast_signals.get("king_unsafe") and fast_signals.get("development_incomplete")) or
                (not eval_is_valid and fast_signals.get("hung_piece")) or
                (not eval_is_valid and fast_signals.get("missed_threat"))
            )
        ):
            # Priority order: heuristic warnings > drift > fundamentals > generic
            if not eval_is_valid and fast_signals.get("hung_piece"):
                hp = fast_signals["hung_piece"]
                layer = "advisory"
                concept_key = "hung_pieces"
                category = "fundamental_warning"
                severity = "medium"
                text = f"Check — your {hp['piece']} on {hp['square']} might be vulnerable."
            elif not eval_is_valid and fast_signals.get("missed_threat"):
                mt = fast_signals["missed_threat"]
                layer = "advisory"
                concept_key = "ignored_threat"
                category = "fundamental_warning"
                severity = "medium"
                text = f"Your {mt['piece']} might be under pressure. Check your opponent's threats."
            elif fast_signals.get("premature_attack"):
                layer = "advisory"
                concept_key = "premature_attack"
                category = "drift_warning"
                severity = "medium"
                tmpl = pick_template("advisory", "premature_attack", {}, session_id)
                text = tmpl["text"]
            elif fast_signals.get("loose_pieces_present"):
                layer = "advisory"
                concept_key = "loose_pieces"
                category = "fundamental_warning"
                severity = "medium"
                tmpl = pick_template("advisory", "loose_pieces", {}, session_id)
                text = tmpl["text"]
            elif fast_signals.get("king_unsafe") and move_number >= 8:
                layer = "advisory"
                concept_key = "king_safety"
                category = "fundamental_warning"
                severity = "medium"
                tmpl = pick_template("advisory", "king_safety", {}, session_id)
                text = tmpl["text"]
            elif fast_signals.get("development_incomplete") and fast_signals.get("is_opening_phase"):
                layer = "advisory"
                concept_key = "development"
                category = "opening_orientation"
                severity = "medium"
                tmpl = pick_template("advisory", "development", {}, session_id)
                text = tmpl["text"]
            elif move_quality == "inaccuracy":
                layer = "advisory"
                concept_key = "inaccuracy"
                category = "plan_guidance"
                severity = "low"
                tmpl = pick_template("advisory", "inaccuracy", {}, session_id)
                text = tmpl["text"]
            # else: fall through to ambient

        # ─── AMBIENT (orientation — describe what's happening) ─────
        # Don't show ambient when position is already lost — not useful
        # Ambient = "this is happening". Objective, position-specific.
        # NOT praise. NOT generic. Must be tied to actual board state.
        position_reasonable = _position_is_reasonable(eval_result, user_color)
        # Founder feedback 2026-06-09: ambient orientation fired far too often (≈1 per other
        # move → relentless). Gate it to a minimum 6-ply quiet gap so it can't pile up; combined
        # with dropping the generic orientation priorities below, the coach speaks about your
        # position only when something real happens, not on a loop.
        if (layer == "silent" and move_quality in ("good", "inaccuracy")
                and position_reasonable and moves_since_last_msg >= 6):
            opp_threat = fast_signals.get("opponent_created_threat")

            # PRIORITY 1: Opponent idea (most important ambient signal)
            if opp_threat:
                layer = "ambient"
                concept_key = "opponent_threat"
                category = "opponent_idea"
                severity = "low"
                tmpl = pick_template("ambient", "opponent_threat", {
                    "attacker": opp_threat["attacker"],
                    "target": opp_threat["target"],
                    "square": opp_threat["target_square"],
                }, session_id)
                text = tmpl["text"]

            # PRIORITY 2: Opponent improved activity
            elif fast_signals.get("opponent_improved_activity"):
                layer = "ambient"
                concept_key = "opponent_activity"
                category = "opponent_idea"
                severity = "low"
                tmpl = pick_template("ambient", "opponent_activity", {}, session_id)
                text = tmpl["text"]

            # PRIORITY 3: Center tension
            elif fast_signals.get("center_under_pressure"):
                layer = "ambient"
                concept_key = "center_pressure"
                category = "opponent_idea"
                severity = "low"
                tmpl = pick_template("ambient", "opponent_center_pressure", {}, session_id)
                text = tmpl["text"]

            # PRIORITY 4: King still uncommitted
            # DISABLED 2026-06-09 (founder feedback): generic "king uncommitted" orientation
            # platitude, not position-specific teaching. Ambient now only fires on a concrete
            # opponent threat/activity (priorities 1-3).
            elif False and fast_signals.get("king_unsafe") and move_number >= 10:
                layer = "ambient"
                concept_key = "king_safety_ambient"
                category = "opening_orientation"
                severity = "low"
                tmpl = pick_template("ambient", "king_uncommitted", {}, session_id)
                text = tmpl["text"]

            # PRIORITY 5: Opening phase orientation
            # DISABLED 2026-06-09 (founder feedback): this produced the "this is a development
            # position" platitude. Not teaching; removed.
            elif False and fast_signals.get("development_incomplete") and fast_signals.get("is_opening_phase") and move_number >= 5:
                layer = "ambient"
                concept_key = "opening_phase"
                category = "opening_orientation"
                severity = "low"
                tmpl = pick_template("ambient", "development_phase", {}, session_id)
                text = tmpl["text"]

            # PRIORITY 6: Reinforcement (ONLY non-obvious strong moves WITH valid eval)
            # NEVER praise when position is already bad (losing by 1.5+ pawns)
            elif (fast_signals.get("is_strong_move") and fast_signals.get("is_non_obvious")
                  and eval_is_valid and cp_loss_val <= 30
                  and _position_is_reasonable(eval_result, user_color)):
                layer = "ambient"
                concept_key = "reinforcement"
                category = "reinforcement"
                severity = "low"
                tmpl = pick_template("ambient", "strong_move", {}, session_id)
                text = tmpl["text"]

            # else: stay silent — nothing position-specific to say

        # ─── ANTI-SILENCE RULES ─────
        # Rule 1: Force ambient in opening if nothing else triggered
        if layer == "silent" and fast_signals.get("is_opening_phase") and move_number >= 3:
            if move_number <= 6:
                layer = "ambient"
                concept_key = "opening_phase"
                category = "opening_orientation"
                severity = "low"
                tmpl = pick_template("ambient", "development_phase", {}, session_id)
                text = tmpl["text"]
            elif fast_signals.get("king_unsafe"):
                layer = "ambient"
                concept_key = "king_safety_ambient"
                category = "opening_orientation"
                severity = "low"
                tmpl = pick_template("ambient", "king_uncommitted", {}, session_id)
                text = tmpl["text"]

        # Rule 2: No silent gap > 2 moves — force ambient if coach has been quiet
        if layer == "silent" and moves_since_last_msg >= 3:
            # Generate a position-awareness message
            board_for_ambient = board_after if board_after else chess.Board(fen_before)
            _ambient = _generate_gap_filler(board_for_ambient, user_color, move_number, fast_signals, session_id)
            if _ambient:
                layer = _ambient["layer"]
                text = _ambient["text"]
                concept_key = _ambient["concept_key"]
                category = _ambient["category"]
                severity = _ambient["severity"]

        # ─── DUPLICATE SUPPRESSION ─────
        # Same concept within last 8 moves → downgrade to silent (except critical)
        if layer in ("ambient", "advisory") and concept_key:
            recent_decisions = session_doc.get("coaching_decisions", [])
            recent_concepts = [
                d.get("concept_key") for d in recent_decisions[-8:]
                if d.get("concept_key") and d.get("layer") != "silent"
            ]
            if concept_key in recent_concepts:
                # Same concept recently shown — suppress
                layer = "silent"
                text = None
                concept_key = None

        # Also suppress if same TEXT was used recently
        if layer in ("ambient", "advisory") and text:
            recent_decisions = session_doc.get("coaching_decisions", [])
            recent_texts = [d.get("text", "") for d in recent_decisions[-6:] if d.get("text")]
            if text in recent_texts:
                layer = "silent"
                text = None

        # ─── FOCUS ENFORCEMENT ─────
        # If user has a focus and this move violates it, add enforcement
        focus_enforcement = None
        if user_focus and layer in ("critical_interrupt", "advisory"):
            try:
                from services.root_behavior_engine import ROOT_CLUSTERS
                focus_cluster = user_focus.get("cluster")
                focus_signals = ROOT_CLUSTERS.get(focus_cluster, {}).get("signals", [])
                # Check if this concept maps to the focus cluster
                is_focus_violation = concept_key in focus_signals
                if is_focus_violation:
                    # Count violations this game
                    past_decisions = session_doc.get("coaching_decisions", [])
                    focus_violations = sum(
                        1 for d in past_decisions
                        if d.get("concept_key") in focus_signals and d.get("layer") in ("critical_interrupt", "advisory")
                    )
                    focus_enforcement = get_enforcement_message(user_focus, focus_violations + 1)
            except Exception as e:
                logger.warning(f"[FAST-EVAL] Focus enforcement failed: {e}")

        # ─── PATTERN ESCALATION + ADAPTIVE FRICTION ─────
        # Apply player weakness bias, escalate tone, adjust hold time
        extra_hold_ms = 0
        if layer != "silent" and concept_key and text:
            try:
                # Escalation: first → repeated → pattern
                count_this_game = session_tracker.get_concept_count_this_game(concept_key)
                escalation = get_escalation_level(concept_key, count_this_game, top_weaknesses)

                # Modify text tone based on escalation
                if escalation in ("repeated", "pattern"):
                    text = get_escalated_message(concept_key, escalation, text)

                # Upgrade layer if pattern is severe
                if escalation == "pattern" and layer == "advisory":
                    layer = "critical_interrupt"
                    severity = "high"

                # Adaptive friction: more hold time for known weaknesses
                if layer == "critical_interrupt":
                    extra_hold_ms = get_adaptive_hold_boost(concept_key, count_this_game, top_weaknesses)

            except Exception as e:
                logger.warning(f"[FAST-EVAL] Escalation failed: {e}")

        # (Opening guidance + trap warning already computed before eval)

        # ─── BUILD RESPONSE ─────
        elapsed_total = (_time.monotonic() - start) * 1000

        # Track last coaching move index for gap detection
        if layer != "silent":
            try:
                await db.coach_sessions.update_one(
                    {"session_id": session_id},
                    {"$set": {"last_coaching_move_index": move_idx}}
                )
            except Exception:
                pass

        # Save behavior summary periodically (every 10 moves)
        if move_index_preview > 0 and move_index_preview % 10 == 0:
            try:
                from services.player_behavior_tracker import save_session_behavior
                await save_session_behavior(db, session_id, session_tracker)
            except Exception:
                pass

        # ─── FUNDAMENTALS (cheap, pure python-chess, < 5ms) ─────
        # Must run BEFORE commentary (which is expensive)
        game_phase = "opening" if move_number <= 12 else ("middlegame" if move_number <= 30 else "endgame")
        try:
            from services.fundamentals_evaluator import evaluate_fundamentals as _eval_fund
            _fund_board = chess.Board(board_after.fen()) if board_after else chess.Board(fen_before)
            fundamentals_data = _eval_fund(_fund_board, move_history, user_color,
                                           {"cp_loss": cp_loss_val, "move_quality": move_quality})
            logger.info(f"[FAST-EVAL] Fundamentals: phase={fundamentals_data.get('phase')}, count={len(fundamentals_data.get('fundamentals', []))}")
        except Exception as _fe:
            logger.error(f"[FAST-EVAL] Fundamentals eval failed: {_fe}", exc_info=True)
            fundamentals_data = {"phase": game_phase, "fundamentals": []}

        # ─── POSITION COMMENTARY ─────
        # Don't override commentary when opening guidance is active —
        # the CommentaryPanel shows the guidance card separately.
        # Always use real position reading so the board analysis is genuine.
        commentary = None

        if not commentary:
            try:
                from services.position_intelligence import read_board_like_a_coach
                fen_after = board_after.fen() if board_after else fen_before
                commentary = read_board_like_a_coach(fen_after, user_color, user_rating)
                if commentary:
                    logger.info(f"[FAST-EVAL] Commentary generated: {commentary.get('summary', '')[:50]}")
            except Exception as e:
                logger.warning(f"[FAST-EVAL] Board reading failed: {e}")

        # Store decision in session for export/debugging
        try:
            decision_log = {
                "move_index": move_index_preview,
                "move_quality": move_quality,
                "cp_loss": cp_loss_val,
                "layer": layer,
                "category": category,
                "concept_key": concept_key,
                "text": text[:80] if text else None,
                "eval_valid": eval_is_valid,
                "elapsed_ms": round(elapsed_total),
            }
            await db.coach_sessions.update_one(
                {"session_id": session_id},
                {"$push": {"coaching_decisions": decision_log}}
            )
        except Exception:
            pass

        # Silent — no coaching text, but still return fundamentals
        if layer == "silent":
            logger.info(f"[FAST-EVAL] {move_quality}, silent, {elapsed_total:.0f}ms")
            return {
                "shouldAutoCommit": True,
                "coachingDecision": {"layer": "silent", "gamePhase": game_phase},
                "checklist": fundamentals_data,
                "weaknesses": [{"signal": w["signal"], "label": w["label"], "severity": w["severity"]} for w in top_weaknesses[:3]],
                "playerProfile": player_profile_data,
                "rootProblem": root_problem,
                "focusEnforcement": focus_enforcement,
                "userFocus": user_focus,
                "commentary": commentary,
                "openingGuidance": opening_guidance_data,
                "trapWarning": trap_warning_data,
                "moveEvaluation": {
                    "moveQuality": reported_quality,
                    "cpLoss": cp_loss_val,
                    "bestMove": eval_result.get("best_move"),
                },
                "debug": {
                    "elapsedMs": round(elapsed_total),
                    "depth": eval_result.get("depth", 0),
                    "nodes": eval_result.get("nodes", 0),
                    "guidance": _guidance_debug,
                },
            }

        # Snapshot: evaluate-pending decision
        try:
            ep_snapshot = {
                "ts": datetime.now(timezone.utc).isoformat(),
                "by": "evaluate_pending",
                "move": uci,
                "move_quality": move_quality,
                "cp_loss": cp_loss_val,
                "layer": layer,
                "category": category,
                "severity": severity,
                "text": text,
                "concept_key": concept_key,
                "commentary": commentary.get("text") if isinstance(commentary, dict) else str(commentary)[:100] if commentary else None,
            }
            await db.coach_sessions.update_one(
                {"session_id": session_id},
                {"$push": {"move_snapshots": ep_snapshot}}
            )
        except Exception:
            pass

        # Compute hold time (only for critical)
        #
        # HOLD DISABLED 2026-09-04. A critical_interrupt hold stops the move
        # from being committed until the player releases it -- and the only
        # control that can release it, ActiveCoachingCard's clock tap, is
        # imported but never rendered (`<ActiveCoachingCard` appears zero
        # times in frontend/src). The move was therefore never sent, the
        # board showed the opponent's legal moves under a green "Your turn"
        # badge, and the game was permanently stuck. Production logs show 66
        # evaluate-pending calls against 51 committed moves.
        #
        # Do NOT restore this until BOTH are true:
        #   1. ActiveCoachingCard (or another commit affordance) is rendered;
        #   2. CoachPlay.jsx's revision branch rebuilds from the pre-move FEN
        #      instead of the preview FEN, so a retry can actually be made.
        # The classification below is untouched, so coaching still fires.
        requires_hold = False
        min_hold_ms = (_get_hold_ms(layer, severity or "low") + extra_hold_ms) if requires_hold else 0
        should_auto_commit = not requires_hold

        logger.info(
            f"[FAST-EVAL] {move_quality}, layer={layer}, cat={category}, "
            f"hold={requires_hold}, {elapsed_total:.0f}ms"
        )

        # Fundamentals already computed above (fundamentals_data)

        return {
            "shouldAutoCommit": should_auto_commit,
            "coachingDecision": {
                "layer": layer,
                "category": category,
                "severity": severity,
                "text": text,
                "question": {"prompt": question} if question else None,
                "conceptKey": concept_key,
                "requiresHold": requires_hold,
                "minHoldMs": min_hold_ms,
                "showInTimeline": layer in ("critical_interrupt", "advisory"),
                "showInActiveStrip": layer in ("ambient", "advisory"),
                "gamePhase": game_phase,
            },
            "checklist": fundamentals_data,
            "weaknesses": [{"signal": w["signal"], "label": w["label"], "severity": w["severity"]} for w in top_weaknesses[:3]],
            "playerProfile": player_profile_data,
            "commentary": commentary,
            "moveEvaluation": {
                "moveQuality": reported_quality,
                "cpLoss": eval_result.get("cp_loss", 0),
                "bestMove": eval_result.get("best_move"),
                "evalValid": eval_is_valid,
            },
            "coachingMoment": {
                "messageType": layer,
                "severity": severity,
                "text": text,
                "question": {"prompt": question} if question else None,
                "conceptKey": concept_key,
                "minHoldMs": min_hold_ms,
            } if requires_hold else None,
            "debug": {
                "elapsedMs": round(elapsed_total),
                "depth": eval_result.get("depth", 0),
                "nodes": eval_result.get("nodes", 0),
                "guidance": _guidance_debug,
            },
        }

    except HTTPException:
        raise
    except Exception as e:
        elapsed_total = (_time.monotonic() - start) * 1000
        logger.error(f"[FAST-EVAL] Error after {elapsed_total:.0f}ms: {e}")
        try:
            _og = opening_guidance_data
        except NameError:
            _og = None
        try:
            _tw = trap_warning_data
        except NameError:
            _tw = None
        return {"shouldAutoCommit": True, "coachingMoment": None, "coachingDecision": {"layer": "silent"}, "checklist": {}, "weaknesses": [], "playerProfile": None, "commentary": None, "openingGuidance": _og, "trapWarning": _tw}


@router.post("/help")
async def request_unified_coach_help(
    request: Dict = Body(...),
    user: User = Depends(get_current_user),
):
    """Answer one bounded, non-blocking help request in the unified panel."""
    session_id = str(request.get("session_id") or "").strip()
    action = str(request.get("action") or "").strip()
    if not session_id or not action:
        raise HTTPException(status_code=400, detail="session_id and action are required")

    session_doc = await db.coach_sessions.find_one(
        {"session_id": session_id, "user_id": user.user_id}, {"_id": 0}
    )
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if (
        session_doc.get("experience_version") != "unified_v1"
        or session_doc.get("game_mode") != "coach"
    ):
        raise HTTPException(
            status_code=409,
            detail="Contextual help is not active for this session.",
        )
    if session_doc.get("status") == "completed":
        raise HTTPException(status_code=409, detail="This game is already complete.")

    answer_unified_help = _unified_coaching(session_doc).answer_unified_help

    try:
        result = await answer_unified_help(
            session_doc=session_doc,
            action=action,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    await db.coach_sessions.update_one(
        {"session_id": session_id, "user_id": user.user_id},
        {"$push": {"coaching_help_events": {
            "action": action,
            "source": result.get("source"),
            "caption_verified": bool(
                (result.get("proof") or {}).get("caption_verified")
            ),
            "abstained": bool((result.get("proof") or {}).get("abstained")),
            "created_at": datetime.now(timezone.utc).isoformat(),
        }}},
    )
    return result


@router.post("/take-back")
async def take_back_last_move(
    request: Dict = Body(...),
    user: User = Depends(get_current_user),
):
    """Put the game back before the move that lost a piece. Page 2, once a game."""
    from services.pwc2_take_back import take_back_change, take_back_offer

    session_id = str(request.get("session_id") or "").strip()
    session_doc = await db.coach_sessions.find_one(
        {"session_id": session_id, "user_id": user.user_id}) if session_id else None
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    offer = take_back_offer(session_doc)
    if not offer or offer["fen"] != request.get("fen"):
        raise HTTPException(status_code=409, detail="That move can't be taken back now.")
    condition, change = take_back_change(session_doc)
    result = await db.coach_sessions.update_one(condition, {"$set": change})
    if not result.modified_count:
        raise HTTPException(status_code=409, detail="That move can't be taken back now.")
    return {"success": True, "current_fen": change["current_fen"]}


@router.post("/intervention/revise")
async def record_unified_intervention_revision(
    request: Dict = Body(...),
    user: User = Depends(get_current_user),
):
    """Resolve a verified warning when the player chooses another move."""
    session_id = str(request.get("session_id") or "").strip()
    uci = str(request.get("uci") or "").strip().lower()
    try:
        move_index = max(0, int(request.get("move_index") or 0))
        duration_ms = max(
            0, min(1_800_000, int(request.get("interruption_duration_ms") or 0))
        )
    except (TypeError, ValueError):
        raise HTTPException(status_code=400, detail="Invalid intervention evidence.")
    if not session_id or not uci:
        raise HTTPException(status_code=400, detail="session_id and uci are required")

    move_key = f"{move_index}:{uci}"
    result = await db.coach_sessions.update_one(
        {
            "session_id": session_id,
            "user_id": user.user_id,
            "experience_version": "unified_v1",
            "game_mode": "coach",
            "status": "active",
            "coaching_decisions": {"$elemMatch": {
                "move_key": move_key,
                "source": "pwc_unified_v1",
                "layer": "critical_interrupt",
            }},
        },
        {"$set": {
            "coaching_decisions.$.resolved_at": datetime.now(
                timezone.utc
            ).isoformat(),
            "coaching_decisions.$.outcome": "revised",
            "coaching_decisions.$.interruption_duration_ms": duration_ms,
        }},
    )
    if not result.matched_count:
        raise HTTPException(
            status_code=409,
            detail="That coaching moment is no longer active.",
        )
    return {"success": True, "outcome": "revised"}


@router.post("/journey-event")
async def record_unified_journey_event(
    request: Dict = Body(...),
    user: User = Depends(get_current_user),
):
    """Persist bounded UI actions that cannot be inferred from game state."""
    session_id = str(request.get("session_id") or "").strip()
    event = str(request.get("event") or "").strip()
    action_kind = str(request.get("action_kind") or "").strip()
    event_fields = {
        "resumed": "resume_events",
        "postgame_action": "postgame_action_events",
    }
    if not session_id or event not in event_fields:
        raise HTTPException(status_code=400, detail="Unknown journey event.")
    if event == "postgame_action" and action_kind not in {
        "recommended_next_action", "new_game",
    }:
        raise HTTPException(status_code=400, detail="Unknown postgame action.")

    evidence = {"created_at": datetime.now(timezone.utc).isoformat()}
    if action_kind:
        evidence["action_kind"] = action_kind
    result = await db.coach_sessions.update_one(
        {
            "session_id": session_id,
            "user_id": user.user_id,
            "experience_version": "unified_v1",
        },
        {"$push": {f"unified_journey.{event_fields[event]}": evidence}},
    )
    if not result.matched_count:
        raise HTTPException(status_code=404, detail="Session not found")
    return {"success": True}


def _generate_gap_filler(board: chess.Board, user_color: str, move_number: int, signals: dict, session_id: str) -> Optional[Dict]:
    """Generate a position-aware ambient message when coach has been quiet too long."""
    from services.coaching_templates import pick_template

    color = chess.WHITE if user_color == "white" else chess.BLACK
    opponent = not color

    # Priority 1: Describe opponent's activity/pressure
    if signals.get("opponent_created_threat"):
        opp = signals["opponent_created_threat"]
        tmpl = pick_template("ambient", "opponent_threat", {
            "attacker": opp["attacker"], "target": opp["target"], "square": opp["target_square"]
        }, session_id)
        return {"layer": "ambient", "text": tmpl["text"], "concept_key": "opponent_idea",
                "category": "opponent_idea", "severity": "low"}

    if signals.get("opponent_improved_activity"):
        tmpl = pick_template("ambient", "opponent_activity", {}, session_id)
        return {"layer": "ambient", "text": tmpl["text"], "concept_key": "opponent_activity",
                "category": "opponent_idea", "severity": "low"}

    # Priority 2: Describe game phase
    if move_number <= 12:
        # Opening: what's the current state?
        king_sq = board.king(color)
        castled = king_sq in ((chess.G1, chess.C1) if color == chess.WHITE else (chess.G8, chess.C8)) if king_sq else False

        if castled and move_number >= 6:
            return {"layer": "ambient", "text": "King safety is handled. Now focus shifts to piece coordination.",
                    "concept_key": "phase_shift", "category": "opening_orientation", "severity": "low"}

        if not castled and move_number >= 8:
            tmpl = pick_template("ambient", "king_uncommitted", {}, session_id)
            return {"layer": "ambient", "text": tmpl["text"], "concept_key": "king_safety_ambient",
                    "category": "opening_orientation", "severity": "low"}

        tmpl = pick_template("ambient", "development_phase", {}, session_id)
        return {"layer": "ambient", "text": tmpl["text"], "concept_key": "opening_phase",
                "category": "opening_orientation", "severity": "low"}

    elif move_number <= 25:
        # Middlegame: describe tension
        center_sqs = [chess.E4, chess.D4, chess.E5, chess.D5]
        our_center = sum(1 for sq in center_sqs if board.attackers(color, sq))
        opp_center = sum(1 for sq in center_sqs if board.attackers(opponent, sq))

        if opp_center > our_center + 1:
            tmpl = pick_template("ambient", "opponent_center_pressure", {}, session_id)
            return {"layer": "ambient", "text": tmpl["text"], "concept_key": "center_pressure",
                    "category": "opponent_idea", "severity": "low"}

        # Count material for phase awareness
        our_pieces = sum(1 for sq in chess.SQUARES
                         if board.piece_at(sq) and board.piece_at(sq).color == color
                         and board.piece_at(sq).piece_type not in (chess.PAWN, chess.KING))
        opp_pieces = sum(1 for sq in chess.SQUARES
                          if board.piece_at(sq) and board.piece_at(sq).color == opponent
                          and board.piece_at(sq).piece_type not in (chess.PAWN, chess.KING))

        if our_pieces > opp_pieces:
            return {"layer": "ambient", "text": "You have more active pieces. Use the advantage.",
                    "concept_key": "activity_advantage", "category": "plan_guidance", "severity": "low"}

        return {"layer": "ambient", "text": "The middlegame is about coordination and targets.",
                "concept_key": "middlegame_phase", "category": "opening_orientation", "severity": "low"}

    else:
        # Endgame
        return {"layer": "ambient", "text": "In the endgame, king activity and passed pawns matter most.",
                "concept_key": "endgame_phase", "category": "opening_orientation", "severity": "low"}


def _get_move_detail(board_before, board_after, user_color: str, cp_loss: int) -> str:
    """Generate a short position-specific detail for why a move is bad."""
    if not board_before or not board_after:
        return ""
    try:
        color = chess.WHITE if user_color == "white" else chess.BLACK
        opponent = not color

        # NOT "your king is now in check". `is_check()` asks whether the SIDE
        # TO MOVE is in check, and after the player's own move that is the
        # opponent -- so this fired precisely when the player had just GIVEN
        # check, and told them the opposite. It can never mean their own king,
        # because moving into check is illegal.
        #
        # Giving check is also not a reason a move is bad, which is the only
        # thing this function exists to explain. Observed on Qxe5+ (a 596cp
        # blunder): "This move costs you significantly. Your king is now in
        # check." Both halves of that were addressed to the wrong king. Fall
        # through to the real reason instead.

        # Check for newly hanging pieces
        for sq in chess.SQUARES:
            p = board_after.piece_at(sq)
            if p and p.color == color and p.piece_type not in (chess.KING, chess.PAWN):
                atts = board_after.attackers(opponent, sq)
                defs = board_after.attackers(color, sq)
                real_atts = [a for a in atts if not board_after.is_pinned(opponent, a)]
                if real_atts and not defs:
                    pn = {2: "knight", 3: "bishop", 4: "rook", 5: "queen"}.get(p.piece_type, "piece")
                    return f"Your {pn} on {chess.square_name(sq)} is now undefended."

        # Check for opponent fork opportunity
        for sq in chess.SQUARES:
            p = board_after.piece_at(sq)
            if p and p.color == opponent and p.piece_type == chess.KNIGHT:
                targets = []
                for t_sq in board_after.attacks(sq):
                    t = board_after.piece_at(t_sq)
                    if t and t.color == color and t.piece_type in (chess.ROOK, chess.QUEEN, chess.KING):
                        targets.append(t)
                if len(targets) >= 2:
                    return "Your opponent has a fork opportunity."

        if cp_loss >= 300:
            return "You lost significant material."
        elif cp_loss >= 150:
            return "Your position weakened considerably."
        return ""
    except Exception:
        return ""


def _position_is_reasonable(eval_result: dict, user_color: str) -> bool:
    """Is the position not already lost? Don't praise or orient when losing badly."""
    eval_after = eval_result.get("eval_after", 0)
    if user_color == "white":
        return eval_after > -1.5  # Not losing by more than 1.5 pawns
    else:
        return eval_after < 1.5  # Not losing by more than 1.5 pawns (as black, positive = losing)


def _build_checklist(signals: dict, move_quality: str, eval_valid: bool, phase: str) -> dict:
    """
    Build pass/fail checklist from fast_eval signals.
    Returns: {"opponent_threats": "passed"|"failed"|"neutral", ...}
    """
    cl = {}

    # 1. Opponent threats: failed if missed_threat or ignored capture
    if signals.get("missed_threat") or signals.get("ignored_capture"):
        cl["opponent_threats"] = "failed"
    elif signals.get("opponent_created_threat"):
        # There was a threat and we didn't miss it
        cl["opponent_threats"] = "passed"
    else:
        cl["opponent_threats"] = "neutral"

    # 2. Piece safety: failed if hung piece
    if signals.get("hung_piece"):
        cl["piece_safety"] = "failed"
    elif move_quality in ("good",) and eval_valid:
        cl["piece_safety"] = "passed"
    else:
        cl["piece_safety"] = "neutral"

    # 3. King safety
    if signals.get("king_unsafe"):
        cl["king_safety"] = "failed"
    else:
        cl["king_safety"] = "passed" if phase != "endgame" else "neutral"

    # 4. Development
    if signals.get("development_incomplete") and phase == "opening":
        cl["development"] = "failed"
    elif phase == "opening":
        cl["development"] = "passed"
    else:
        cl["development"] = "neutral"

    # 5. Center control
    if signals.get("center_under_pressure"):
        cl["center_control"] = "failed"
    else:
        cl["center_control"] = "neutral"

    # 6. Has plan (move purpose)
    if move_quality == "blunder":
        cl["has_plan"] = "failed"
    elif move_quality == "good" and eval_valid:
        cl["has_plan"] = "passed"
    elif signals.get("premature_attack"):
        cl["has_plan"] = "failed"
    else:
        cl["has_plan"] = "neutral"

    # Also add weakness signal mappings for the weakness section
    if signals.get("missed_threat") or signals.get("ignored_capture"):
        cl["ignored_threat"] = "failed"
    elif signals.get("opponent_created_threat"):
        cl["ignored_threat"] = "passed"

    if signals.get("hung_piece"):
        cl["hung_pieces"] = "failed"
    elif move_quality == "good" and eval_valid:
        cl["hung_pieces"] = "passed"

    if signals.get("premature_attack"):
        cl["premature_attack"] = "failed"
    elif move_quality == "good":
        cl["premature_attack"] = "passed"

    if signals.get("king_unsafe"):
        cl["king_safety_weakness"] = "failed"
    else:
        cl["king_safety_weakness"] = "passed" if phase != "endgame" else "neutral"

    if signals.get("development_incomplete") and phase == "opening":
        cl["weak_development"] = "failed"
    elif phase == "opening":
        cl["weak_development"] = "passed"

    return cl


def _get_hold_ms(message_type: str, severity: str) -> int:
    """Compute adaptive hold duration."""
    if message_type == "critical_interrupt":
        return 4000
    if message_type == "pattern_repeat":
        return 5000
    if severity == "medium":
        return 2500
    if message_type == "opening_principle":
        return 2000
    if message_type == "reinforcement":
        return 1500
    return 2000


# ─── TRAINING LOCK ────────────────────────────────────────────────

@router.get("/training-lock")
async def get_training_lock_status(user: User = Depends(get_current_user)):
    """Check if user is training-locked (must complete puzzles before playing)."""
    global db
    try:
        from services.focus_engine import get_user_focus, FOCUS_RULES
        focus = await get_user_focus(db, user.user_id)

        if not focus:
            return {"locked": False, "focus": None}

        locked = focus.get("training_locked", False)
        puzzles_done = focus.get("puzzles_completed", 0)
        puzzles_needed = focus.get("puzzles_required", 5)

        return {
            "locked": locked,
            "focus": {
                "name": focus.get("name"),
                "rule": focus.get("rule"),
                "short_rule": focus.get("short_rule"),
                "cluster": focus.get("cluster"),
                "enforcement_level": focus.get("enforcement_level"),
                "puzzles_completed": puzzles_done,
                "puzzles_required": puzzles_needed,
            },
        }
    except Exception as e:
        logger.warning(f"Training lock check failed: {e}")
        return {"locked": False, "focus": None}


@router.get("/training-lock/puzzles")
async def get_focus_puzzles(user: User = Depends(get_current_user)):
    """Get puzzles matched to the user's focus area."""
    global db
    try:
        from services.focus_engine import get_user_focus, FOCUS_RULES

        focus = await get_user_focus(db, user.user_id)
        if not focus:
            return {"puzzles": [], "focus": None}

        cluster = focus.get("cluster")
        rule_config = FOCUS_RULES.get(cluster, {})
        puzzle_query = rule_config.get("puzzle_query", {})

        # Get puzzles matching the focus pattern types
        query = {
            "source_user_id": user.user_id,
            **puzzle_query,
        }

        puzzles = await db.community_training_positions.find(
            query,
            {"_id": 0, "position_id": 1, "fen": 1, "best_move_san": 1, "best_move_uci": 1,
             "user_move_san": 1, "cp_loss": 1, "pattern_type": 1, "difficulty": 1,
             "move_number": 1, "opening_name": 1, "approved": 1,
             "verified_admission": 1}
        ).sort("cp_loss", -1).limit(20).to_list(20)

        # If not enough user puzzles, get community ones
        if len(puzzles) < 10:
            community_query = {**puzzle_query}
            community_query.pop("source_user_id", None)
            extra = await db.community_training_positions.find(
                community_query,
                {"_id": 0, "position_id": 1, "fen": 1, "best_move_san": 1, "best_move_uci": 1,
                 "cp_loss": 1, "pattern_type": 1, "difficulty": 1,
                 "approved": 1, "verified_admission": 1}
            ).sort("cp_loss", -1).limit(20 - len(puzzles)).to_list(20 - len(puzzles))
            puzzles.extend(extra)

        from services.puzzle_extraction_service import verdict_serves_pattern
        puzzles = [
            puzzle for puzzle in puzzles
            if puzzle.get("approved") is not False
            and verdict_serves_pattern(
                puzzle, puzzle.get("pattern_type") or "calculation_depth"
            )
        ]
        from services.verified_puzzle_runtime import public_puzzle_payload
        puzzles = [public_puzzle_payload(puzzle) for puzzle in puzzles]

        puzzles_needed = focus.get("puzzles_required", 5)
        puzzles_done = focus.get("puzzles_completed", 0)

        return {
            "puzzles": puzzles,
            "focus": {
                "name": focus.get("name"),
                "rule": focus.get("rule"),
                "cluster": cluster,
                "puzzles_completed": puzzles_done,
                "puzzles_required": puzzles_needed,
            },
        }
    except Exception as e:
        logger.warning(f"Focus puzzles failed: {e}")
        return {"puzzles": [], "focus": None}


@router.post("/training-lock/complete-puzzle")
async def complete_focus_puzzle(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """Record that user completed a focus puzzle."""
    global db
    try:
        puzzle_id = str(request.get("puzzle_id") or "").strip()
        played_uci = str(request.get("played_uci") or "").strip()
        if not puzzle_id or not played_uci:
            raise HTTPException(
                status_code=400,
                detail="puzzle_id and played_uci are required",
            )
        from services.verified_puzzle_runtime import resolve_verified_puzzle
        from services.verified_puzzle_attempt_service import record_verified_puzzle_attempt
        puzzle = await resolve_verified_puzzle(db, puzzle_id, user_id=user.user_id)
        if not puzzle:
            raise HTTPException(status_code=404, detail="verified puzzle not found")
        grade = await record_verified_puzzle_attempt(
            db,
            user_id=user.user_id,
            puzzle_id=puzzle_id,
            puzzle=puzzle,
            played_uci=played_uci,
            attempt_context="coach_play_focus",
            submission_id=request.get("submission_id"),
        )
        if not grade.get("correct"):
            return {"correct": False, "training_locked": True, "feedback": grade.get("feedback")}
        from services.focus_engine import record_puzzle_completion
        result = await record_puzzle_completion(db, user.user_id, puzzle_id)
        return {**(result or {}), "correct": True, "feedback": grade.get("feedback")}
    except HTTPException:
        raise
    except Exception as e:
        logger.warning(f"Puzzle completion failed: {e}")
        return {"puzzles_completed": 0, "puzzles_required": 5, "training_locked": True}


@router.post("/opening-line-complete")
async def opening_line_complete(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """Track when a user completes an opening teaching line."""
    session_id = request.get("session_id")
    opening_key = request.get("opening_key")
    branch_key = request.get("branch_key")
    guided_mode = request.get("guided_mode", True)
    moves_total = request.get("moves_total", 0)
    played_perfectly = request.get("played_perfectly", False)

    if not opening_key:
        return {"ok": True}

    try:
        # Store exposure telemetry only. Client completion fields are not proof
        # of recall or application and therefore cannot update mastery.
        await db.opening_play_history.insert_one({
            "user_id": user.user_id,
            "session_id": session_id,
            "opening_key": opening_key,
            "branch_key": branch_key,
            "guided_mode": guided_mode,
            "played_perfectly": played_perfectly,
            "moves_total": moves_total,
            "evidence_status": "seen_only",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        })

        logger.info(f"[OPENING] Line viewed: {opening_key}/{branch_key} guided={guided_mode}")
        return {
            "ok": True,
            "evidence_status": "seen_only",
            "verification_required": True,
        }
    except Exception as e:
        logger.warning(f"[OPENING] Line complete tracking failed: {e}")
        return {"ok": True}


def _get_initial_opening_guidance(update_fields: dict, log=None) -> Optional[Dict]:
    """Get opening guidance for the FIRST move + ALL move ideas for client-side guidance."""
    teaching_key = update_fields.get("opening_to_teach") or update_fields.get("opening_key")
    if log:
        log.info(f"[COACH-GUIDANCE] update_fields keys: {list(update_fields.keys())}, teaching_key: {teaching_key}")
    if not teaching_key:
        return None
    try:
        from services.opening_mastery_tracker import (
            get_teaching_line, get_phase_label, INTRODUCTION, OPENING_BRANCH_DATA,
        )
        branch_key = update_fields.get("opening_branch")
        guided_mode = update_fields.get("opening_guided_mode", True)

        # Get the full teaching line for this branch
        all_ideas, branch_info = get_teaching_line(teaching_key, branch_key)
        if log:
            log.info(f"[COACH-GUIDANCE] {teaching_key}: {len(all_ideas)} ideas, branch={branch_info}")

        if all_ideas:
            first = all_ideas[0]
            result = {
                "opening_key": teaching_key,
                "phase": INTRODUCTION,
                "phase_label": get_phase_label(INTRODUCTION),
                "move_idea": first.get("idea"),
                "expected_move": first.get("move"),
                "arrow": first.get("arrow") if guided_mode else None,
                "games_played": 0,
                "all_ideas": all_ideas if guided_mode else [],
                "guided_mode": guided_mode,
            }
            # Include branch info so frontend knows about the variation
            if branch_info:
                result["branch"] = branch_info
            # Include all available branches for this opening
            if teaching_key in OPENING_BRANCH_DATA:
                bd = OPENING_BRANCH_DATA[teaching_key]
                result["has_branches"] = True
                result["branch_point"] = bd["branch_point"]
                # Send all branches so frontend can detect variation switches
                result["all_branches"] = {
                    k: {
                        "name": v["name"],
                        "branch_move": v["branch_move"],
                        "ideas": v.get("ideas", []),
                        "intro": v.get("intro", ""),
                    }
                    for k, v in bd["branches"].items()
                }

            # Include relevant traps for this opening (for client-side awareness)
            try:
                from services.verified_opening_traps import get_all_for_opening
                traps = get_all_for_opening(teaching_key)
                if traps:
                    result["traps"] = [{
                        "trap_id": t.trap_id,
                        "name": t.name,
                        "trap_move": t.trap_move,
                        "setup_moves": t.setup_moves,
                        "explanation": t.explanation,
                        "refutation": t.refutation,
                        "victim_color": t.victim_color,
                        "difficulty": t.difficulty,
                    } for t in traps]
            except Exception:
                pass

            return result
    except Exception as e:
        if log:
            log.error(f"[COACH-GUIDANCE] Failed: {e}")
    return None


# ============================================================================
# ACTIVE RECALL RESPONSE RECORDING
# ============================================================================

@router.post("/active-recall-response")
async def record_active_recall_response(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """
    Record user's active recall responses (ranking + concept) for learning analytics.

    Called from frontend after user submits their answers to active recall questions.

    Request:
    {
      "session_id": "...",
      "move_index": 5,
      "cognitive_gap": "centralization",
      "ranking_response": { "selected_index": 2, "correct_index": 0 },
      "concept_response": { "selected_index": 1, "correct_index": 0 }
    }

    Response:
    {
      "recorded": true,
      "score": "mastered" | "partial" | "not_learned"
    }
    """
    global db
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")

    try:
        from services.active_recall_integration import record_active_recall_response as record_ar

        session_id = request.get("session_id")
        move_index = request.get("move_index")
        cognitive_gap = request.get("cognitive_gap")
        ranking_response = request.get("ranking_response") or {}
        concept_response = request.get("concept_response") or {}

        if not session_id or cognitive_gap is None:
            raise HTTPException(status_code=400, detail="session_id and cognitive_gap required")

        # Verify session ownership
        session_doc = await db.coach_sessions.find_one({"session_id": session_id})
        if not session_doc:
            raise HTTPException(status_code=404, detail="Session not found")
        if session_doc.get("user_id") != user.user_id:
            raise HTTPException(status_code=403, detail="Not your session")

        checkpoint = await record_ar(
            db=db,
            user_id=user.user_id,
            session_id=session_id,
            move_index=move_index,
            cognitive_gap=cognitive_gap,
            ranking_response=ranking_response,
            concept_response=concept_response,
        )

        if checkpoint:
            logger.info(f"[AR-Response] Recorded: session={session_id[:8]} gap={cognitive_gap} score={checkpoint.get('combined_score')}")
            return {
                "recorded": True,
                "score": checkpoint.get("combined_score")
            }
        else:
            logger.warning(f"[AR-Response] Failed to record: session={session_id[:8]} gap={cognitive_gap}")
            return {
                "recorded": False,
                "score": None
            }

    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"[AR-Response] Error recording response: {e}")
        raise HTTPException(status_code=500, detail=f"Error recording response: {str(e)}")


def _build_full_opening_line(opening_key: str) -> List[str]:
    """
    Build the full teaching line for an opening by combining:
    main_line + first variation's continuation + sub-variation if exists.

    e.g., Italian Game:
    main_line: e4 e5 Nf3 Nc6 Bc4
    + Giuoco Piano: Bc5 c3 Nf6 d4 exd4 cxd4 Bb4+ Bd2 Bxd2+ Nbxd2
    = 15 moves total
    """
    try:
        from services.opening_theory_tree_service import load_theory_tree
        tree = load_theory_tree()
        opening = tree.get(opening_key, {})

        main_line = list(opening.get("main_line", []))
        if not main_line:
            return []

        # Walk into the first/main variation
        variations = opening.get("variations", {})
        if variations:
            # Pick the first variation (usually the main one)
            first_var_key = list(variations.keys())[0]
            first_var = variations[first_var_key]

            # Add the branching move
            moves_from_parent = first_var.get("moves_from_parent", [])
            if moves_from_parent:
                main_line.extend(moves_from_parent)

            # Add the continuation
            continuation = first_var.get("continuation", [])
            if continuation:
                main_line.extend(continuation)

            # Check for sub-variations
            sub_vars = first_var.get("subvariations", first_var.get("sub_variations", {}))
            if sub_vars and isinstance(sub_vars, dict):
                first_sub_key = list(sub_vars.keys())[0]
                first_sub = sub_vars[first_sub_key]
                sub_moves = first_sub.get("moves", first_sub.get("continuation", []))
                # Don't add sub-variation by default — it's a branch, not the main line

        return main_line
    except Exception:
        return []


def _get_opening_family(name: str) -> str:
    """
    Extract the main opening family from a full opening name.
    'Queens Pawn Opening Chigorin Variation 2...c6' → "Queen's Pawn"
    'Sicilian Defense Old Sicilian Variation 3.Bc4' → "Sicilian Defense"
    'Kings Indian Defense Normal Variation' → "King's Indian"
    """
    if not name or name == "Unknown":
        return "Unknown"

    # Normalize common patterns
    n = name.strip()

    # Known opening families — check longest match first
    FAMILIES = [
        "Queen's Gambit Declined", "Queen's Gambit Accepted", "Queen's Gambit",
        "King's Indian Defense", "King's Indian Attack",
        "Queen's Indian Defense",
        "Nimzo-Indian Defense", "Nimzo-Indian",
        "Grunfeld Defense",
        "Sicilian Defense", "Sicilian Najdorf", "Sicilian Dragon",
        "French Defense",
        "Caro-Kann Defense", "Caro-Kann",
        "Italian Game",
        "Ruy Lopez", "Spanish Opening",
        "Scotch Game",
        "Petrov Defense", "Petrov's Defense",
        "Philidor Defense",
        "Vienna Game",
        "London System",
        "English Opening",
        "Catalan Opening",
        "Dutch Defense",
        "Benoni Defense",
        "Scandinavian Defense",
        "Pirc Defense",
        "Modern Defense",
        "Alekhine Defense",
        "Budapest Gambit",
        "Slav Defense",
        "Reti Opening",
    ]

    # Normalize for matching (remove apostrophes, lowercase)
    n_lower = n.lower().replace("'", "").replace("\u2019", "")

    for family in FAMILIES:
        f_lower = family.lower().replace("'", "").replace("\u2019", "")
        if n_lower.startswith(f_lower):
            return family

    # Fallback: use first 2 words, but clean up
    parts = n.split()
    if len(parts) >= 2:
        # Skip if it's just "Undefined" or numbers
        short = " ".join(parts[:2])
        # Add "Defense/Opening/Game" if the 3rd word is one of those
        if len(parts) >= 3 and parts[2].lower() in ("defense", "opening", "game", "gambit", "system", "attack"):
            short = " ".join(parts[:3])
        return short

    return n


@router.get("/opening-suggestions")
async def get_opening_suggestions(user: User = Depends(get_current_user)):
    """
    Get personalized opening suggestions for Play with Coach.
    Shows what the user plays, how well, and what to learn next.
    """
    global db
    from services.opening_curriculum_engine import get_available_openings

    # Get user's actual opening stats from their games
    white_openings = []
    black_openings = []

    # Query using `opening` field (the one that actually exists on game documents)
    games = await db.games.find(
        {"user_id": user.user_id, "$or": [
            {"opening": {"$exists": True, "$nin": [None, ""]}},
            {"opening_name": {"$exists": True, "$nin": [None, ""]}},
        ]},
        {"_id": 0, "game_id": 1, "opening_name": 1, "opening": 1, "result": 1, "user_color": 1}
    ).sort("imported_at", -1).limit(100).to_list(100)
    from services.standard_chess import without_variants
    games = without_variants(games)

    # Group by color and opening
    for color_label, color_list in [("white", white_openings), ("black", black_openings)]:
        color_games = [g for g in games if g.get("user_color") == color_label]
        opening_map = {}

        for g in color_games:
            name = g.get("opening") or g.get("opening_name") or "Unknown"
            short = _get_opening_family(name)
            if not short or short == "Unknown":
                continue
            if short not in opening_map:
                opening_map[short] = {"name": short, "games": 0, "wins": 0, "losses": 0, "draws": 0}

            opening_map[short]["games"] += 1
            result = g.get("result", "")
            user_won = (result == "1-0" and color_label == "white") or (result == "0-1" and color_label == "black")
            user_lost = (result == "0-1" and color_label == "white") or (result == "1-0" and color_label == "black")
            if user_won:
                opening_map[short]["wins"] += 1
            elif user_lost:
                opening_map[short]["losses"] += 1
            else:
                opening_map[short]["draws"] += 1

        sorted_openings = sorted(opening_map.values(), key=lambda x: x["games"], reverse=True)

        for o in sorted_openings[:5]:
            total = o["games"]
            win_rate = round(o["wins"] / total * 100) if total > 0 else 0
            
            # Determine status
            if total >= 5 and win_rate >= 60:
                status = "strong"
                status_label = "You play this well"
            elif total >= 3 and win_rate >= 40:
                status = "learning"
                status_label = "Getting there"
            elif total >= 3 and win_rate < 40:
                status = "weak"
                status_label = "Needs work"
            else:
                status = "new"
                status_label = "Just started"

            color_list.append({
                "name": o["name"],
                "games": total,
                "wins": o["wins"],
                "losses": o["losses"],
                "win_rate": win_rate,
                "status": status,
                "status_label": status_label,
            })

    # Available curriculums
    available = get_available_openings()

    # Suggest what to learn
    suggestion = None
    if not white_openings:
        suggestion = {"message": "You haven't played many games yet. Start with the London System — it's solid and easy to learn.", "opening_key": "london_system"}
    else:
        weak = [o for o in white_openings if o["status"] == "weak"]
        if weak:
            suggestion = {"message": f"Your {weak[0]['name']} needs work ({weak[0]['win_rate']}% win rate). Let's fix that.", "opening_key": None}
        elif len(white_openings) <= 2:
            suggestion = {"message": "You only play 1-2 openings. Adding the London System gives you a backup.", "opening_key": "london_system"}

    return {
        "white": white_openings,
        "black": black_openings,
        "available_curriculums": [{"key": a["key"], "name": a["name"], "color": a["color"]} for a in available],
        "suggestion": suggestion,
        "total_games": len(games),
    }


@router.post("/opening-practice/card")
async def opening_practice_card(
    request: Dict = Body(...),
    user: User = Depends(get_current_user),
):
    """The coach's words beside an opening practice (T1 section 7).

    `card` is null for every game that is not one. `hint: true` asks for the
    nudge, which is remembered: a move found after it was found with help.
    """
    if db is None:
        raise HTTPException(status_code=500, detail="Database not initialized")
    session_doc = await db.coach_sessions.find_one(
        {"session_id": str(request.get("session_id") or ""), "user_id": user.user_id},
        {"_id": 0, "session_id": 1, "user_id": 1, "opening_practice": 1,
         "pwc2": 1, "move_history": 1, "coaching_decisions.layer": 1,
         "coaching_decisions.move_index": 1},
    )
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    from services.opening_practice_play import card
    return {"card": await card(db, session_doc, want_hint=bool(request.get("hint")))}


# ══════════════════════════════════════════════════════════════════════
# MIGRATED FROM server.py — Start, Move, and Process Move
# ══════════════════════════════════════════════════════════════════════

async def _coach_plays_first(session) -> bool:
    """Make the coach's opening move in a new unified game, and keep it.

    It goes through ``_unified_coach_turn``, so the move is stored before the
    student sees it and comes from the same opponent as every later one.
    Returns whether it is now the student's turn; when the move could not be
    made the page asks for it again, as it does for any interrupted turn.
    """
    if chess.Board(session.current_fen).is_game_over():
        return False
    await _unified_coach_turn(
        session_id=session.session_id,
        user_move="",
        fen_after_user=session.current_fen,
        user_rating=int(session.user_rating or 1200),
        move_number=0,
        game_over=False,
        expected_action_revision=int(session.action_revision or 0),
    )
    stored = await db.coach_sessions.find_one(
        {"session_id": session.session_id},
        {"_id": 0, "current_fen": 1, "move_history": 1, "fen_history": 1,
         "last_coach_move": 1, "action_revision": 1},
    ) or {}
    if not stored.get("move_history"):
        return False
    session.current_fen = stored["current_fen"]
    session.move_history = stored["move_history"]
    session.fen_history = stored.get("fen_history") or session.fen_history
    session.last_coach_move = stored.get("last_coach_move")
    session.action_revision = int(stored.get("action_revision") or 0)
    turn = "white" if chess.Board(session.current_fen).turn == chess.WHITE else "black"
    return turn == session.user_color


@router.post("/start")
@_trace_pwc_endpoint("POST /coach/play/start", _pwc_get_db)
async def start_play_with_coach(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """Start a new Play With Coach session.
    
    Body:
    - user_color: "white" or "black" (default: "white")
    - time_control: Time format like "15+10" (default: "15+10" rapid)
    - starting_fen: Custom starting position (optional, for practice mode)
    - practice_mode: Whether this is practice mode (optional)
    - source_game_id: Game ID this practice is from (optional)
    
    Returns:
    - session_id: Unique session ID
    - session: Full session state
    - current_fen: Current board position
    - is_player_turn: Whether it's the player's turn
    - evaluation: Position evaluation for eval bar
    """
    from coach_play import start_coach_session
    from coach_play.coach_opponent import CoachOpponent
    global db, call_llm
    
    user_color = request.get("user_color", "white")
    time_control = request.get("time_control", "15+10")
    game_mode = request.get("game_mode", "coach")  # "coach" (with captions) | "play" (pure chess)
    evidence_mode = request.get("evidence_mode")
    requested_experience_version = request.get("experience_version")
    entry_source = str(request.get("entry_source") or "direct")
    logger.info(f"[/coach/play/start] RECEIVED game_mode={game_mode} from client for user {user.user_id[:8]}")
    starting_fen = request.get("starting_fen", None)
    practice_mode = request.get("practice_mode", False)
    source_game_id = request.get("source_game_id", None)
    opening_key = request.get("opening_key", None)  # Curriculum opening to teach
    opening_name = request.get("opening_name", None)  # Opening name from user's repertoire
    guided_mode = request.get("guided_mode", True)  # True = arrows+ideas, False = test mode
    teaching_focus = request.get("teaching_focus", None)  # e.g. "tactics", "king_safety", "endgame_technique"
    training_focus_cognitive_gap = request.get("training_focus_cognitive_gap", None)  # Active training plan's cognitive gap
    geometry_focus_requested = request.get("geometry_focus", None)
    # Opened from Home 2's "Play a game": the key of the lesson it just taught.
    # Checked against Home 2's own list; the words never come from the browser.
    from services.home_two_student import lesson_for
    home_lesson = lesson_for(request.get("home_lesson"))

    # Validate user_color
    if user_color not in ["white", "black"]:
        raise HTTPException(status_code=400, detail="user_color must be 'white' or 'black'")
    if game_mode not in {"coach", "play"}:
        raise HTTPException(status_code=400, detail="game_mode must be 'coach' or 'play'")
    if evidence_mode is not None:
        from services.analysis_completion_evidence import PWC_EVIDENCE_MODES

        if str(evidence_mode) not in PWC_EVIDENCE_MODES:
            raise HTTPException(status_code=400, detail="unknown evidence_mode")

    from services.pwc_experience import (
        UNIFIED_V1_EXPERIENCE,
        pwc_v2_shadow_eligible,
        resolve_requested_experience_version,
    )

    rollout_user = await db.users.find_one(
        {"user_id": user.user_id},
        {"_id": 0, "role": 1, "feature_flags": 1},
    )
    try:
        experience_version = resolve_requested_experience_version(
            requested_experience_version,
            rollout_user,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc

    # A game from the second page, for the accounts that may open it.
    pwc2 = bool(request.get("pwc2")) and experience_version == UNIFIED_V1_EXPERIENCE
    if pwc2:
        from routes.page_two import require_play_two

        await require_play_two(user)

    # V2 shadow is pinned at session start and is deliberately narrower than
    # experience eligibility: the first adapter compares only Unified V1's
    # already-verified decision. It cannot alter the response or admit V2 UI.
    pwc_v2_shadow_enabled = bool(
        experience_version == UNIFIED_V1_EXPERIENCE
        and pwc_v2_shadow_eligible(rollout_user)
    )

    # The unified UI exposes only Coach and Play. Evidence purpose remains an
    # internal learning-state decision rather than a third setup choice.
    if experience_version == UNIFIED_V1_EXPERIENCE:
        evidence_mode = None

    # Premium gate — Coach Mode only (1 session/day free tier); Play Mode = unlimited.
    # Play Mode is pure chess with no coaching overhead, so no rate limit.
    # Coach Mode needs server resources (Stockfish, coaching), so limited to free users.
    # DEV_MODE bypasses the gate via get_effective_plan inside the helper.
    # Returns 402 (Payment Required) with the upsell payload so the
    # frontend can render an upgrade modal cleanly instead of a generic
    # error toast.
    if game_mode == "coach":
        from subscription_service import can_start_pwc_session
        gate = await can_start_pwc_session(db, user.user_id)
        if not gate.get("allowed"):
            raise HTTPException(
                status_code=402,
                detail={
                    "error": "daily_pwc_limit_reached",
                    "message": gate.get("message"),
                    "limit": gate.get("limit"),
                    "used_today": gate.get("used_today"),
                    "upgrade_url": gate.get("upgrade_url"),
                    "price_inr": gate.get("price_inr"),
                },
            )

    # DEBUG: Log that we received game_mode parameter
    logger.info(f"[start_play_with_coach] START - received game_mode={game_mode}")

    try:
        # If no explicit teaching_focus provided, check for active training plans
        if not teaching_focus:
            active_prescriptions = await db.user_coaching_prescriptions.find({
                "user_id": user.user_id,
                "status": "active"
            }).to_list(1)  # Get primary active prescription

            if active_prescriptions:
                pres = active_prescriptions[0]
                plan = await db.training_plans.find_one({"plan_id": pres.get("plan_id")})
                if plan:
                    # Use the primary cognitive gap from the training plan as focus
                    teaching_focus = plan.get("cognitive_gap")
                    logger.info(f"[COACH-START] Auto-set teaching_focus from active training: {teaching_focus}")

        session = await start_coach_session(
            db=db,
            user_id=user.user_id,
            user_color=user_color,
            time_control=time_control,
            starting_fen=starting_fen,
            practice_mode=practice_mode,
            source_game_id=source_game_id,
            game_mode=game_mode,
            evidence_mode=evidence_mode,
            experience_version=experience_version,
            pwc_v2_shadow_enabled=pwc_v2_shadow_enabled,
            pwc2=pwc2,
            # A lesson is coaching: a pure game says nothing (Play Mode).
            home_lesson=home_lesson if game_mode == "coach" else None,
        )

        # Practising an opening from one position (T1 section 7).
        from services.opening_practice_play import session_fields
        opening_practice = session_fields(
            request.get("opening_practice"), starting_fen, user_color)
        if opening_practice:
            await db.coach_sessions.update_one(
                {"session_id": session.session_id},
                {"$set": {"opening_practice": opening_practice}},
            )

        # Started from today's Apply row (HOME_AND_MY_COACH scope, piece 6):
        # the day plan ticks that row when this game ends, not when the row
        # was opened (daily_plan.applied_games_ended). Checked against the
        # student's own day plan; anything else is ignored.
        from services.daily_plan import day_task_of
        day_task = await day_task_of(db, user.user_id, request.get("day_task"))
        if day_task:
            session.day_task = day_task
            await db.coach_sessions.update_one(
                {"session_id": session.session_id},
                {"$set": {"day_task": day_task}},
            )

        if experience_version == UNIFIED_V1_EXPERIENCE:
            allowed_entry_sources = {
                "direct", "opening", "focus", "trap", "geometry", "practice",
            }
            if entry_source not in allowed_entry_sources:
                entry_source = "direct"
            journey_started_at = datetime.now(timezone.utc).isoformat()
            unified_journey = {
                "schema_version": "pwc_unified_journey.v1",
                "started_at": journey_started_at,
                "entry_source": entry_source,
                "setup_choice": game_mode,
                "selected_color": user_color,
                "time_control": time_control,
                "has_selected_opening": bool(opening_key or opening_name),
            }
            session.unified_journey = unified_journey
            await db.coach_sessions.update_one(
                {"session_id": session.session_id},
                {"$set": {"unified_journey": unified_journey}},
            )

        # The canonical snapshot is the only focus authority for eligible
        # flag-on sessions. Replace any earlier legacy prescription choice
        # before focus_update can persist it.
        canonical_session_context = session.coaching_context
        if canonical_session_context is not None:
            canonical_primary = canonical_session_context.get("primary_focus")
            teaching_focus = (
                canonical_primary.get("topic_key") if canonical_primary else None
            )

        # A geometry focus is explicit: it comes from the completed lesson's
        # "Practice in Play with Coach" action. Validate the independent lesson
        # gate, then place its plain instruction in the one existing goal slot.
        geometry_focus_module = None
        if (
            geometry_focus_requested
            and os.environ.get("PWC_BOARD_GEOMETRY", "false").lower() == "true"
        ):
            try:
                from services.board_geometry_service import (
                    eligible_modules,
                    focus_instruction,
                )
                learned_geometry = await eligible_modules(db, user.user_id)
                if geometry_focus_requested in learned_geometry:
                    geometry_focus_module = geometry_focus_requested
                    geometry_goal = {
                        "text": focus_instruction(geometry_focus_module),
                        "focus_area": geometry_focus_module,
                        "source": "completed_geometry_lesson",
                        "confidence": "independent_check_passed",
                    }
                    session.session_goal = geometry_goal
                    await db.coach_sessions.update_one(
                        {"session_id": session.session_id},
                        {"$set": {
                            "geometry_focus_module": geometry_focus_module,
                            "geometry_focus_verified": True,
                            "session_goal": geometry_goal,
                        }},
                    )
            except Exception as _geometry_focus_error:
                logger.warning(
                    f"geometry focus setup failed (non-fatal): {_geometry_focus_error}"
                )

        # Store opening preference and activate opening teaching if selected
        logger.info(f"[COACH-START] opening_key={opening_key}, opening_name={opening_name}")
        if opening_key or opening_name:
            # Try to match opening_name to an opening_key for the teaching system
            matched_key = opening_key
            if not matched_key and opening_name:
                try:
                    from services.opening_theory_tree_service import load_theory_tree
                    tree = load_theory_tree()
                    # Match opening name — prefer longest/most specific match
                    best_match = None
                    best_match_len = 0
                    for key, data in tree.items():
                        if key == "_meta":
                            continue
                        name = data.get("name", "")
                        if opening_name.lower() in name.lower() or name.lower() in opening_name.lower():
                            match_len = len(name)
                            if match_len > best_match_len:
                                best_match = key
                                best_match_len = match_len
                    matched_key = best_match
                    logger.info(f"[COACH-START] Matched '{opening_name}' -> {matched_key}")
                except Exception as e:
                    logger.warning(f"[COACH-START] Opening match failed: {e}")

            update_fields = {
                "opening_key": matched_key or opening_key,
                "opening_name": opening_name,
            }

            # If we matched to a curriculum opening, activate teaching
            if matched_key:
                try:
                    from services.opening_mastery_tracker import (
                        get_teaching_line, select_branch_for_game, get_opening_mastery,
                        OPENING_BRANCH_DATA,
                    )
                    # Pick which branch to teach based on what user has seen
                    selected_branch = None
                    mastery_doc = await get_opening_mastery(db, user.user_id, matched_key)
                    branches_seen = mastery_doc.get("branches_seen", [])
                    if matched_key in OPENING_BRANCH_DATA:
                        selected_branch = select_branch_for_game(matched_key, branches_seen)
                        logger.info(f"[COACH] Branch selected: {selected_branch} (seen: {branches_seen})")

                    # Build teaching line for the selected branch
                    teaching_ideas, branch_info = get_teaching_line(matched_key, selected_branch)
                    full_line = [idea["move"] for idea in teaching_ideas]

                    if full_line:
                        update_fields.update({
                            "opening_to_teach": matched_key,
                            "opening_teaching_moves": full_line,
                            "opening_teaching_index": 0,
                            "opening_teaching_active": True,
                            "opening_guided_mode": guided_mode,
                            "opening_branch": selected_branch,
                        })
                        logger.info(f"[COACH] Opening teaching activated: {matched_key}, branch={selected_branch}, guided={guided_mode}, {len(full_line)} moves")
                except Exception as e:
                    logger.warning(f"Opening teaching setup failed: {e}")
                    # Fallback to old method
                    try:
                        full_line = _build_full_opening_line(matched_key)
                        if full_line:
                            update_fields.update({
                                "opening_to_teach": matched_key,
                                "opening_teaching_moves": full_line,
                                "opening_teaching_index": 0,
                                "opening_teaching_active": True,
                                "opening_guided_mode": guided_mode,
                            })
                    except Exception:
                        pass

            await db.coach_sessions.update_one(
                {"session_id": session.session_id},
                {"$set": update_fields}
            )

        # Store teaching focus and student weaknesses on session
        focus_update = {}
        if teaching_focus:
            # Map weakness categories to TeachingGoal values
            WEAKNESS_TO_FOCUS = {
                "piece_safety": "tactics",
                "tactical_miss": "tactics",
                "tactical_oversight": "tactics",
                "calculation_depth": "tactics",
                "ignore_threat": "prophylaxis",
                "threat_awareness": "prophylaxis",
                "king_safety": "king_safety",
                "threw_winning": "endgame_technique",
                "endgame_collapse": "endgame_technique",
                "opening_disaster": "development",
                "time_collapse": "natural_play",
                "positional": "piece_activity",
            }
            focus_update["teaching_focus"] = WEAKNESS_TO_FOCUS.get(teaching_focus, teaching_focus)
            logger.info(f"[COACH-START] Teaching focus: {teaching_focus} → {focus_update['teaching_focus']}")

        # Auto-detect student weaknesses from focus engine
        if canonical_session_context is None:
            try:
                from services.focus_engine import get_user_focus
                user_focus = await get_user_focus(db, user.user_id)
                if user_focus:
                    focus_update["student_weaknesses"] = [user_focus.get("cluster", "")]
                    if not teaching_focus:
                        focus_update["teaching_focus"] = WEAKNESS_TO_FOCUS.get(
                            user_focus.get("cluster", ""), "natural_play"
                        )
            except Exception:
                pass

        # === CURRICULUM BRAIN: Use coach's prescription as teaching focus ===
        # If the coach analyzed previous games and prescribed a focus,
        # that takes priority over generic focus engine detection.
        if not teaching_focus and canonical_session_context is None:
            try:
                from services.coach_memory import get_or_create_memory
                memory = await get_or_create_memory(db, user.user_id)
                if memory.learning.current_focus:
                    # Map prescription to teaching focus
                    prescription_to_focus = {
                        "hanging_piece": "tactics",
                        "missed_fork": "tactics",
                        "missed_pin": "tactics",
                        "missed_skewer": "tactics",
                        "king_safety": "king_safety",
                        "tactical_error": "tactics",
                    }
                    mapped = prescription_to_focus.get(
                        memory.learning.current_focus, "tactics"
                    )
                    focus_update["teaching_focus"] = mapped
                    focus_update["curriculum_focus"] = memory.learning.current_focus
                    logger.info(f"[COACH-START] Curriculum focus: {memory.learning.current_focus} -> teaching_focus={mapped}")
            except Exception:
                pass

        # Store active training prescription's cognitive gap for personalized coaching
        if training_focus_cognitive_gap:
            focus_update["active_training_cognitive_gap"] = training_focus_cognitive_gap
            logger.info(f"[COACH-START] Active training cognitive gap: {training_focus_cognitive_gap}")

        if focus_update:
            await db.coach_sessions.update_one(
                {"session_id": session.session_id},
                {"$set": focus_update}
            )

        # What this game is ABOUT. Read from the same understanding the
        # practice loop reads -- the student's active focus and his history
        # on it -- so the board and the practice positions cannot tell him
        # two different stories. Stored on the session because every later
        # decision in this game is judged against it.
        # Restricted pilot: for everybody else this is not reached at all, so
        # an ordinary game starts exactly as it did before -- no extra reads,
        # no new field on the session.
        try:
            if await _pilot_is_open_for(user.user_id):
                from coach_play.session_coaching import session_objective
                _objective = await session_objective(db, user.user_id)
                if home_lesson and _objective.get("has_objective"):
                    # The coach's first words are the Home 2 lesson, not a
                    # second one (tester, 14 Dec).
                    _objective = dict(
                        _objective, opening_line=home_lesson["instruction_text"])
                await db.coach_sessions.update_one(
                    {"session_id": session.session_id},
                    {"$set": {"session_objective": _objective}},
                )
        except Exception as _so_exc:
            logger.warning("session objective not set: %s", str(_so_exc)[:160])

        # Clear conversation thread for new game
        try:
            from services.game_conversation_thread import clear_thread
            clear_thread(session.session_id)
        except Exception:
            pass

        # Get initial evaluation
        opponent = CoachOpponent(user_rating=session.user_rating)
        eval_score, mate_in = await opponent.get_evaluation(session.current_fen)
        
        # Determine whose turn it is based on FEN
        fen_parts = session.current_fen.split(' ')
        to_move = fen_parts[1] if len(fen_parts) > 1 else 'w'
        is_player_turn = (to_move == 'w' and user_color == 'white') or (to_move == 'b' and user_color == 'black')
        
        message = f"Game started! You are playing {user_color}."
        if opening_practice:
            message = "Let's practise your opening. Play the move you think is best."
        elif practice_mode:
            message = f"Practice mode! Playing from a position in your game. You are {user_color}."

        # Add opening instruction if teaching is active
        if opening_name and update_fields.get("opening_teaching_moves"):
            first_move = update_fields["opening_teaching_moves"][0]
            tree_name = opening_name
            try:
                from services.opening_theory_tree_service import load_theory_tree
                tree = load_theory_tree()
                matched = update_fields.get("opening_key") or update_fields.get("opening_to_teach")
                if matched and matched in tree:
                    tree_name = tree[matched].get("name", opening_name)
                    plan = tree[matched].get("white_plan" if user_color == "white" else "black_plan", "")
                    message = f"Let's practice the {tree_name}. Play {first_move} to begin."
                    if plan:
                        message += f"\n\nYour plan: {plan}"
            except Exception:
                message = f"Let's practice the {tree_name}. Play {first_move} to begin."
        
        # Get memory-aware welcome message from Coach Memory + Human Coach
        welcome_message = message
        coaching_context = {}
        opening_guidance = None
        
        try:
            # Get coaching context from memory
            from services.coach_memory import get_coaching_context, get_personalized_greeting
            from services.opening_mastery import suggest_opening_for_session
            
            coaching_context = await get_coaching_context(db, user.user_id)
            try:
                personalized_greeting = await get_personalized_greeting(db, user.user_id)
            except Exception as greet_err:
                logger.warning(f"Coach memory greeting failed: {greet_err}")
                personalized_greeting = "Let's play!"
            
            # OPENING SELECTION: Use curriculum if specified, else old system
            if not practice_mode:
                if opening_key:
                    # Use our structured curriculum system
                    from services.opening_assessment_service import get_pregame_intro
                    pregame = await get_pregame_intro(db, user.user_id, opening_key)
                    
                    welcome_message = pregame.get("intro", personalized_greeting)
                    
                    # Update both MongoDB AND in-memory session
                    session.curriculum_active = True
                    session.teaching_opening = opening_key
                    session.opening_assessment = pregame.get("assessment")
                    
                    await db.coach_sessions.update_one(
                        {"session_id": session.session_id},
                        {"$set": {
                            "teaching_opening": opening_key,
                            "opening_assessment": pregame.get("assessment"),
                            "curriculum_active": True,
                            "opening_teaching_active": False,
                        }}
                    )
                elif (
                    not opening_name
                    and experience_version != UNIFIED_V1_EXPERIENCE
                ):
                    # Fallback: old system picks an opening ONLY if user didn't select one
                    opening_guidance = await suggest_opening_for_session(
                        db, user.user_id, user_color, session.user_rating
                    )
                    
                    if opening_guidance:
                        await db.coach_sessions.update_one(
                            {"session_id": session.session_id},
                            {"$set": {
                                "opening_to_teach": opening_guidance["opening_key"],
                                "opening_teaching_moves": opening_guidance["full_moves"],
                                "opening_teaching_index": 0,
                                "opening_teaching_active": True,
                                "suggested_trap": opening_guidance.get("suggested_trap"),
                                "available_traps": opening_guidance.get("traps", [])
                            }}
                        )
                        welcome_message = f"{personalized_greeting}\n\n{opening_guidance['teaching_message']}"
                        if is_player_turn:
                            first_move = opening_guidance["first_moves"][0] if opening_guidance["first_moves"] else None
                            if first_move:
                                welcome_message += f"\n\nYour first move: Play **{first_move}** to start."
                    else:
                        welcome_message = personalized_greeting
                        if coaching_context.get("focus_suggestion"):
                            welcome_message += f" {coaching_context['focus_suggestion']}."
            else:
                # Practice mode - use standard personalized greeting
                welcome_message = personalized_greeting
                
                # Add focus suggestion if available
                if coaching_context.get("focus_suggestion"):
                    welcome_message += f" {coaching_context['focus_suggestion']}."
            
            # Surface focus concept from behavior tracker (replaces old
            # watch_for). Unified sessions already own an immutable canonical
            # focus snapshot, so neither this reader nor its fallback may add a
            # second focus narrative.
            if experience_version != UNIFIED_V1_EXPERIENCE:
                try:
                    from services.player_behavior_tracker import get_focus_concept, get_session_focus_message
                    focus = await get_focus_concept(db, user.user_id)
                    if focus:
                        focus_msg = get_session_focus_message(focus)
                        if focus_msg:
                            welcome_message += f"\n\n{focus_msg}"
                        # Store focus concept in session for reference
                        await db.coach_sessions.update_one(
                            {"session_id": session.session_id},
                            {"$set": {"focus_concept": focus}}
                        )
                except Exception as e:
                    logger.warning(f"Focus concept injection failed: {e}")
                    # Fallback to old watch_for system
                    if coaching_context.get("watch_for"):
                        top_weakness = coaching_context["watch_for"][0] if coaching_context["watch_for"] else None
                        if top_weakness and top_weakness["count"] >= 3:
                            welcome_message += f"\n\nRemember: Watch out for {top_weakness['name']} - let's work on that today!"
            
            # Try Human Coach as fallback/enhancement — but NOT when curriculum is active
            if not opening_key and experience_version != UNIFIED_V1_EXPERIENCE:
                try:
                    from services.human_coach_service import create_human_coach
                    coach = await create_human_coach(db, user.user_id, session.user_rating)
                    human_welcome = await coach.get_welcome_message()
                    
                    # Use human coach message if it's more personal
                    if len(human_welcome) > len(welcome_message):
                        welcome_message = human_welcome
                        
                    if starting_fen:
                        memory_note = await coach.surface_relevant_memory(current_fen=starting_fen)
                        if memory_note:
                            welcome_message = f"{welcome_message}\n\n{memory_note}"
                except Exception as e:
                    logger.warning(f"Human coach welcome failed: {e}")
                
        except Exception as e:
            logger.warning(f"Coach memory greeting failed: {e}")
            welcome_message = message

        if experience_version == UNIFIED_V1_EXPERIENCE:
            # The unified surface speaks from canonical_session_context below.
            # Never let a legacy greeting or watch_for fallback become its
            # default when verified personal context is thin.
            welcome_message = message
            coaching_context = {}
        
        # Coach Mode may present the canonical instruction. Play Mode keeps the
        # immutable snapshot in Mongo for postgame analysis but shows no live
        # coaching context.
        from services.focus_bridge import coaching_context_visible_in_mode
        visible_coaching_context = coaching_context_visible_in_mode(
            canonical_session_context, game_mode
        )
        from coach_play.coach_game_session import show_home_lesson
        visible_coaching_context = show_home_lesson(
            visible_coaching_context, session.home_lesson)
        if visible_coaching_context is not None:
            canonical_primary = visible_coaching_context.get("primary_focus")
            if canonical_primary and canonical_primary.get("instruction_text"):
                welcome_message = canonical_primary["instruction_text"]
            elif visible_coaching_context.get("evidence", {}).get("message"):
                welcome_message = visible_coaching_context["evidence"]["message"]

        if experience_version == UNIFIED_V1_EXPERIENCE and not is_player_turn:
            is_player_turn = await _coach_plays_first(session)
            if is_player_turn:
                eval_score, mate_in = await opponent.get_evaluation(session.current_fen)

        session_dict = session.to_public_dict()
        from services.focus_bridge import coaching_session_payload_for_mode
        visible_session_dict = coaching_session_payload_for_mode(
            session_dict, game_mode
        )
        if game_mode == "play":
            welcome_message = message
        logger.info(f"[start_play_with_coach] session.to_dict() has game_mode: {'game_mode' in session_dict}")
        logger.info(f"[start_play_with_coach] session.game_mode attribute: {session.game_mode}")
        from services.coaching_relationship import pwc_started  # coach memory: practice started
        await pwc_started(db, user.user_id, request.get("home_lesson"), session.session_id)
        if request.get("clock_practice") and starting_fen:
            from services.clock_practice import record_start  # 9H: a clock try started
            await record_start(db, user.user_id, session.session_id)
        return {
            "success": True,
            "session_id": session.session_id,
            "session": visible_session_dict,
            "current_fen": session.current_fen,
            "is_player_turn": is_player_turn,
            "message": welcome_message,
            "session_goal": session.session_goal if game_mode == "coach" else None,
            "coaching_context": visible_coaching_context,
            "opening_key": opening_key,
            "evaluation": {
                "score": eval_score,
                "mate_in": mate_in
            },
            "practice_mode": practice_mode,
            "experience_version": experience_version,
            "openingGuidance": (
                _get_initial_opening_guidance(
                    update_fields if (opening_key or opening_name) else {}, logger
                )
                if (
                    game_mode == "coach"
                    and experience_version != UNIFIED_V1_EXPERIENCE
                )
                else None
            ),
        }
    except Exception as e:
        logger.error(f"Error starting coach session: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/move")
@_trace_pwc_endpoint("POST /coach/play/move", _pwc_get_db)
async def make_coach_play_move(
    request: Dict = Body(...),
    user: User = Depends(get_current_user)
):
    """
    Make a move in the Play With Coach session.
    
    Flow:
    1. User's move is validated and recorded (FAST)
    2. Returns immediately - coach will respond async
    3. Background: Analyze → Generate message → Make coach move
    4. Frontend polls for messages and coach move
    
    Body:
    - session_id: Session ID
    - move: Move in SAN notation (e.g., "e4", "Nf3", "O-O")
    - time_spent: Time spent on this move in seconds (optional)
    
    Returns:
    - success: bool
    global db
    - user_move_recorded: True if move was valid
    - current_fen: Position after user's move
    - awaiting_coach: True (coach will respond async)
    """
    import asyncio
    import chess
    from datetime import datetime, timezone
    
    session_id = request.get("session_id")
    move = request.get("move")
    time_spent = request.get("time_spent", 0.0)
    
    if not session_id:
        raise HTTPException(status_code=400, detail="session_id is required")
    if not move:
        raise HTTPException(status_code=400, detail="move is required")
    
    # Get session
    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        raise HTTPException(status_code=404, detail="Session not found")
    if session_doc.get("user_id") != user.user_id:
        raise HTTPException(status_code=403, detail="Not your session")
    coach_moving = await _coach_is_moving_answer(session_doc, move)
    if coach_moving is not None:
        return coach_moving

    # Store context - ensure FEN is never null
    fen_before = session_doc.get("current_fen")
    if not fen_before:
        fen_history = session_doc.get("fen_history", [])
        if fen_history:
            fen_before = fen_history[-1]
        else:
            fen_before = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
    user_rating = session_doc.get("user_rating", 1200)
    user_color = session_doc.get("user_color", "white")

    # Play Mode: no coaching feedback. Set to None upfront so response returns empty.
    is_play_mode = session_doc.get("game_mode") == "play"
    is_unified = session_doc.get("experience_version") == "unified_v1"
    logger.info(f"[/move] session {session_id[:8]} game_mode={session_doc.get('game_mode')} is_play_mode={is_play_mode}")

    # CURRICULUM ENFORCEMENT: Check if move matches the curriculum's expected move
    curriculum_active = (
        session_doc.get("curriculum_active", False)
        and not is_play_mode
        and not is_unified
    )
    curriculum_feedback = None
    if curriculum_active:
        teaching_opening = session_doc.get("teaching_opening")
        if teaching_opening:
            from services.opening_curriculum_engine import get_opening_guidance
            assessment = session_doc.get("opening_assessment")
            move_history_san = [m.get("move", "") for m in session_doc.get("move_history", [])]
            guidance = get_opening_guidance(teaching_opening, move_history_san, user_color, assessment=assessment)
            
            # Only compare to curriculum when we're IN the book
            if guidance and guidance.get("is_in_book") and guidance.get("mode") == "think" and guidance.get("expected_move"):
                expected = guidance["expected_move"]
                moves_match = False
                try:
                    check_board = chess.Board(fen_before)
                    user_uci = check_board.parse_san(move).uci()
                    expected_uci = check_board.parse_san(expected).uci()
                    moves_match = (user_uci == expected_uci)
                except Exception:
                    moves_match = (move == expected)
                
                if moves_match:
                    curriculum_feedback = guidance.get("right_feedback", "Good move.")
                else:
                    # First time off-book — explain what the curriculum wanted, then let it go
                    wrong_fb = guidance.get("wrong_feedback", "")
                    curriculum_feedback = f"{wrong_fb}" if wrong_fb else f"The curriculum move was {expected} here. But that's OK."
            
            # If already off-book, don't nag. Use move intent analyzer instead.
            elif guidance and not guidance.get("is_in_book"):
                try:
                    from services.move_intent_analyzer import analyze_move_intent
                    intent = analyze_move_intent(fen_before, move)
                    if intent.is_reasonable:
                        curriculum_feedback = intent.feedback
                    else:
                        curriculum_feedback = f"{intent.description} {intent.feedback}"
                except Exception:
                    pass  # No feedback is better than bad feedback
    
    # Validate and record user's move ONLY (fast)
    try:
        board = chess.Board(fen_before)
        chess_move = board.parse_san(move)

        # ── Active punishment puzzle? Evaluate the user's move against
        # the armed expected_sans. The user's move is ALWAYS played
        # (whether right or wrong); we just add a coaching feedback
        # layer. Clear the puzzle either way.
        puzzle_feedback = None
        active_puzzle = (
            session_doc.get("active_puzzle")
            if not is_play_mode and not is_unified
            else None
        )
        if active_puzzle:
            try:
                from coach_play.punishment_puzzle import evaluate_user_response
                evaluation = evaluate_user_response(
                    user_move_san=move, puzzle=active_puzzle,
                )
                puzzle_feedback = {
                    "outcome": evaluation.outcome,
                    "user_san": evaluation.user_san,
                    "feedback_text": evaluation.feedback_text,
                    "puzzle_id": active_puzzle.get("puzzle_id"),
                    "pattern_type": active_puzzle.get("pattern_type"),
                }
                # Persist outcome to puzzle_history; clear active puzzle.
                puzzle_history_entry = {
                    "puzzle_id": active_puzzle.get("puzzle_id"),
                    "pattern_type": active_puzzle.get("pattern_type"),
                    "outcome": evaluation.outcome,
                    "user_san": evaluation.user_san,
                    "expected_sans": evaluation.expected_sans,
                    "resolved_at": datetime.now(timezone.utc).isoformat(),
                }
                await db.coach_sessions.update_one(
                    {"session_id": session_id},
                    {
                        "$unset": {"active_puzzle": ""},
                        "$push": {"puzzle_history": puzzle_history_entry},
                    },
                )
            except Exception as puzzle_err:
                logger.warning(f"[PUZZLE] user-response eval failed: {puzzle_err}")
                puzzle_feedback = None

        # Record user's move
        board.push(chess_move)
        fen_after_user = board.fen()

        move_history = session_doc.get("move_history", [])
        move_number = len([m for m in move_history if m.get("by") == "player"]) + 1

        # Add user's move to history
        move_history.append({
            "move": move,
            "uci": chess_move.uci(),
            "by": "player",
            "fen_before": fen_before,
            "fen_after": fen_after_user,
            "time_spent": time_spent,
            "timestamp": datetime.now(timezone.utc).isoformat()
        })
        
        action_revision = session_doc.get("action_revision", 0) + 1

        # Check if game is over after user's move BEFORE persisting, so the
        # session update can carry the final result/status. Previously we
        # only set coach_move_pending=True and the local `result` was used
        # only for the websocket event — never written to session.result.
        # That made the frontend (which re-reads session.result on refresh)
        # fall back to "Draw" even after a user mate.
        game_over = board.is_game_over()
        # `board` is one FEN plus one push, so its move stack is one deep and
        # python-chess cannot see a repetition in it, whatever happened. Ask
        # the session's own moves (report_2026-12-14, item e).
        drawn_outright = None
        if not game_over:
            try:
                from services.coach_game_board import (
                    board_with_history, drawn_without_a_claim,
                )
                # move_history above is session_doc's own list and the move
                # just played is already appended to it, so nothing to add.
                drawn_outright = drawn_without_a_claim(
                    board_with_history(session_doc)
                )
            except Exception as exc:
                logger.debug("[COACH] repetition check skipped: %s", str(exc)[:120])
            if drawn_outright:
                game_over = True
        result = None
        if game_over:
            if board.is_checkmate():
                result = "win"  # User checkmated opponent
            elif (
                board.is_stalemate()
                or board.is_insufficient_material()
                or board.is_seventyfive_moves()
                or board.is_fivefold_repetition()
                or drawn_outright
            ):
                result = "draw"

        # current_fen and move_history are committed by the compare-and-swap
        # below, not set here -- writing the whole array back is what allowed a
        # concurrent coach move to be erased.
        update_fields = {
            # Coach only has a turn coming if the game continues.
            "coach_move_pending": not game_over,
            "action_revision": action_revision,
        }
        # The student's think ends here. Charge their clock for it and stamp
        # the instant, which is also when the coach's clock starts -- one
        # timestamp for both, so the coach thinking can never cost the
        # student. Nothing here can end the game: `clock_fields` writes only
        # a clock and a stamp, and a test reads its source to keep it that
        # way until the abandonment rule exists (services/coach_clock.py).
        from services.coach_clock import clock_fields

        update_fields.update(
            clock_fields(session_doc, "player", datetime.now(timezone.utc))
        )
        if is_unified and move_number == 1:
            update_fields["unified_journey.first_move_at"] = (
                datetime.now(timezone.utc).isoformat()
            )
        if game_over:
            update_fields["status"] = "completed"
            update_fields["ended_at"] = datetime.now(timezone.utc).isoformat()
            if result is not None:
                update_fields["result"] = result
            if is_unified:
                update_fields["unified_journey.completed_at"] = (
                    datetime.now(timezone.utc).isoformat()
                )
                update_fields["unified_journey.completion_result"] = result

            # 2026-07-24: persist a final mission_scoreboard snapshot so
            # mastery readers (which read it from storage) see the
            # real handled/missed counts instead of the session's initial
            # all-zero placeholder. The scoreboard was already being computed
            # correctly, live, every request — but only ever attached to the
            # outgoing response, never written back here. See
            # services/mission_scoreboard.py:rebuild_scoreboard_from_history.
            try:
                base_sb = session_doc.get("mission_scoreboard") if session_doc else None
                if base_sb and base_sb.get("focus_topic"):
                    from services.mission_scoreboard import rebuild_scoreboard_from_history
                    final_sb = rebuild_scoreboard_from_history(
                        base_sb, move_history, user_color,
                    )
                    if final_sb:
                        update_fields["mission_scoreboard"] = final_sb
            except Exception as _sb_err:
                logger.warning(f"final mission_scoreboard persist failed for {session_id}: {_sb_err}")

        # Commit the player's move as a compare-and-swap too. A double-submitted
        # move (or a retry) would otherwise append the same move twice -- the
        # 2026-09-10 session stored "dxe4" twice with byte-identical
        # fen_before/fen_after. Losing the swap means the move is already
        # recorded, which is success from the player's point of view.
        _player_entry = move_history[-1]
        _committed = await _append_move_atomically(
            db,
            session_id,
            entry=_player_entry,
            fen_before=fen_before,
            fen_after=fen_after_user,
            expected_history_length=len(move_history) - 1,
            extra_set={
                k: v for k, v in update_fields.items()
                if k not in {"current_fen", "move_history"}
            },
        )
        if _committed and move_number == 1:
            # Played on from the student's own position: the first move is the
            # answer, kept in the coach's memory as assisted practice
            # (Milestone 1 Step 3, part M). Never raises. In the background:
            # its grade may need one engine search, and the move must not wait.
            from services.answer_memory import position_answered

            asyncio.create_task(
                position_answered(db, user.user_id, session_doc, chess_move.uci())
            )
        if not _committed:
            logger.info(
                "[move-cas] player move %s already recorded for %s; not duplicating",
                move, session_id[:8],
            )
        elif is_unified:
            move_key = f"{len(move_history) - 1}:{chess_move.uci()}"
            await db.coach_sessions.update_one(
                {"session_id": session_id, "coaching_decisions.move_key": move_key},
                {"$set": {
                    "coaching_decisions.$.move_committed_at": datetime.now(
                        timezone.utc
                    ).isoformat(),
                    "coaching_decisions.$.outcome": "continued",
                }},
            )

        # If the user's own move ends the game, no coach turn — push now.
        if game_over:
            publish_session_event(session_id, {
                "type": "game_over",
                "result": result,
            })
            # The game is kept by a task below. Should the server restart
            # before that is done, a worker keeps it instead.
            await _leave_finished_game(db, session_id, user.user_id)

            # If this is a play-mode game, trigger profile aggregation (background)
            session = await db.coach_sessions.find_one({"session_id": session_id})
            if (
                session
                and session.get("game_mode") == "play"
                and session.get("experience_version") != "unified_v1"
            ):
                asyncio.create_task(_trigger_profile_aggregation(db, user_id=user.user_id))
                # Same gap as the coach-move-ends-game case: Play Mode never
                # runs _process_move_and_respond, which is where Coach Mode
                # promotes the finished game to games/game_analyses and runs
                # postgame_analysis. Close it here for the case where the
                # PLAYER's own move ends the game (checkmate/stalemate).
                asyncio.create_task(
                    _promote_and_analyze_completed_game(db, session_id, user.user_id)
                )

        # Fire background task: analyze → message → coach move
        # PLAY MODE: skip the coaching analysis/commentary pipeline — but the
        # engine opponent still has to reply. "Pure chess, no coaching" means
        # no commentary, not no opponent. This used to skip
        # _process_move_and_respond() entirely for Play Mode, which was also
        # the ONLY code path that ever made the coach's engine move — so
        # every Play Mode game froze forever after the player's first move
        # (coach_move_pending stayed True in the DB, but nothing was ever
        # queued to clear it, and awaiting_coach was hardcoded False so the
        # frontend didn't even poll for a reply).
        if is_unified:
            asyncio.create_task(
                _process_move_and_respond(
                    session_id=session_id,
                    user_move=move,
                    fen_before=fen_before,
                    fen_after_user=fen_after_user,
                    user_rating=user_rating,
                    user_color=user_color,
                    move_number=move_number,
                    game_over=game_over,
                    expected_action_revision=action_revision,
                )
            )
        elif not is_play_mode:
            asyncio.create_task(
                _process_move_and_respond(
                    session_id=session_id,
                    user_move=move,
                    fen_before=fen_before,
                    fen_after_user=fen_after_user,
                    user_rating=user_rating,
                    user_color=user_color,
                    move_number=move_number,
                    game_over=game_over,
                    expected_action_revision=action_revision
                )
            )
        elif not game_over:
            asyncio.create_task(
                _play_mode_coach_move(
                    session_id=session_id,
                    fen_after_user=fen_after_user,
                    user_rating=user_rating,
                )
            )

        return {
            "success": True,
            "user_move_recorded": True,
            "move": move,
            "current_fen": fen_after_user,
            "awaiting_coach": not game_over,
            "game_over": game_over,
            "result": result,
            "curriculum_feedback": curriculum_feedback,
            "puzzle_feedback": puzzle_feedback,
        }

    except chess.InvalidMoveError:
        raise HTTPException(status_code=400, detail="Invalid move")
    except chess.AmbiguousMoveError:
        raise HTTPException(status_code=400, detail="Ambiguous move - please be more specific")
    except Exception as e:
        logger.error(f"Error processing move: {e}")
        raise HTTPException(status_code=500, detail=str(e))


def _classify_move(eval_before: float, eval_after: float, user_color: str, user_rating: int = 1200) -> str:
    """
    Classify a move as blunder, mistake, inaccuracy, or good.
    Uses the SAME rating-aware thresholds as realtime_coaching_feedback._classify_move_quality
    so the quality doesn't change between the initial evaluation and the coaching message.
    """
    from services.realtime_coaching_feedback import _classify_move_quality
    return _classify_move_quality(eval_before, eval_after, user_color, user_rating)


def _build_enriched_coach_move_evaluations(move_history: list, user_color: str):
    """Build move_evaluations from a coach session's move_history and run the
    SAME cognitive-gap enrichment imported games get, so coach mistakes are
    visible to the Mirror / decay model / missions.

    Unlike the legacy builder this keeps BOTH sides' moves (schema-identical to
    chess.com games, gives the classifier real ply continuity), carries
    `move_uci` (the live session already has it as `uci`) and `is_user_move` so
    the gap classifier can fire, and scores accuracy with the canonical CAPS2
    formula instead of the crude linear one that collapsed to 0/1.

    Returns (move_evaluations, accuracy, blunders, mistakes). No Stockfish pass —
    reuses the depth-12 live evals. See docs/pwc_live_analysis_reuse_scope.md.
    """
    from analysis_interpreter import enrich_with_cognitive_gaps
    from services.coach_game_scores import student_loss, white_centipawns
    from stockfish_service import calculate_accuracy

    move_evaluations = []
    for i, m in enumerate(move_history):
        if not isinstance(m, dict):
            continue
        is_user = m.get("by") == "player"
        scores = white_centipawns(m, user_color) if is_user else None
        has_eval = scores is not None
        eb, ea = scores or (0, 0)
        move_evaluations.append({
            "move": m.get("move"),
            "move_uci": m.get("uci", ""),
            "move_number": i // 2 + 1,
            "fen_before": m.get("fen_before", ""),
            "fen_after": m.get("fen_after", ""),
            "is_user_move": is_user,
            "is_opponent_move": not is_user,
            # White's side and centipawns, like an imported game's rows.
            "eval_before": eb,
            "eval_after": ea,
            "has_eval": has_eval,
            "cp_loss": (student_loss(m) or 0) if has_eval else 0,
            "best_move": m.get("best_move"),
            "evaluation": m.get("evaluation"),
            "threat": m.get("threat"),
        })

    # The live session keeps no score for the coach's moves, and a made-up
    # level one between two real ones reads as the game swinging twice. It is
    # where the student's last move left it, and where their next one found it.
    for i, row in enumerate(move_evaluations):
        if row["has_eval"]:
            continue
        last, following = (
            move_evaluations[j] if 0 <= j < len(move_evaluations)
            and move_evaluations[j]["has_eval"] else None
            for j in (i - 1, i + 1)
        )
        if last or following:
            row["eval_before"] = (last["eval_after"] if last
                                  else following["eval_before"])
            row["eval_after"] = (following["eval_before"] if following
                                 else row["eval_before"])

    # Shared enrichment — tags cognitive_gap on every move in place.
    enrich_with_cognitive_gaps(move_evaluations, user_color)

    # Stats over user moves that actually carried a live eval.
    user_cp = [me["cp_loss"] for me in move_evaluations if me.get("has_eval")]
    blunders = sum(1 for cp in user_cp if cp >= 300)
    mistakes = sum(1 for cp in user_cp if 100 <= cp < 300)
    accuracy = calculate_accuracy(user_cp) if user_cp else 100.0

    return move_evaluations, accuracy, blunders, mistakes


def _as_iso_string(value) -> Optional[str]:
    """Normalize a stored timestamp to the ISO string the games schema uses."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.isoformat()
    return str(value)


async def _leave_finished_game(db, session_id: str, user_id: Optional[str]) -> None:
    """A safety net under a game that has just ended; never a reason to fail."""
    if not user_id:
        return
    try:
        from services.coach_game_queue import leave_for_worker

        await leave_for_worker(db, session_id, user_id, in_seconds=60)
    except Exception as exc:                                  # noqa: BLE001
        logger.warning("[COACH] no net under finished game %s: %s", session_id[:8], exc)


async def _promote_session_to_game(
    db, session_id: str, user_id: str, *, go_through: bool = False,
):
    """
    Convert a completed coach session into a games + game_analyses document
    so it appears in the Lab for review and decryption.

    Uses the move history (which already has evals from the live session)
    to build the analysis without needing another Stockfish pass.

    Going through the game move by move is seconds of thinking, so it is left
    for an analysis worker (services/coach_game_queue.py), which calls this
    again with ``go_through``.
    """
    import chess

    session = await db.coach_sessions.find_one({"session_id": session_id})
    if not session:
        return

    move_history = session.get("move_history", [])
    if len(move_history) < 4:
        return  # Too short to be useful

    user_color = session.get("user_color", "white")

    # Build PGN from move history
    board = chess.Board()
    pgn_moves = []
    for entry in move_history:
        move_san = entry.get("move") if isinstance(entry, dict) else str(entry)
        if not move_san:
            continue
        try:
            move = board.parse_san(move_san)
            pgn_moves.append(board.san(move))
            board.push(move)
        except Exception:
            break

    # Build PGN string
    result_map = {"win": "1-0" if user_color == "white" else "0-1",
                  "loss": "0-1" if user_color == "white" else "1-0",
                  "draw": "1/2-1/2"}
    game_result = result_map.get(session.get("result", ""), "*")

    pgn_parts = []
    for i, san in enumerate(pgn_moves):
        if i % 2 == 0:
            pgn_parts.append(f"{i // 2 + 1}.")
        pgn_parts.append(san)
    pgn_str = " ".join(pgn_parts) + f" {game_result}"

    # Create game document
    game_id = f"coach_{session_id[:12]}"
    opening_name = session.get("opening_name") or session.get("opening_to_teach", "")
    opening_key = (
        session.get("opening_key")
        or session.get("teaching_opening")
        or session.get("detected_opening")
    )

    # The games schema is deliberately split, so match it field by field.
    # imported_at / date_played are ISO STRINGS (journey_service writes
    # .isoformat()); analyzed_at and game_analyses.created_at are BSON DATES
    # (analysis_worker writes datetime objects and coach_advanced range-queries
    # them with `{"$gte": <datetime>}`). Getting either side wrong is silent:
    # BSON sorts Date above String, so a mistyped imported_at would pin coach
    # games to the top of all 43 `.sort("imported_at", -1)` lists forever, and
    # range queries are type-bracketed, so a mistyped analyzed_at would never
    # match `{"$gte": two_hours_ago}` at all.
    completed_at = datetime.now(timezone.utc)
    completed_at_iso = completed_at.isoformat()
    played_at = _as_iso_string(
        session.get("ended_at")
        or session.get("last_move_at")
        or session.get("created_at")
    ) or completed_at_iso
    from services.helped_games import coach_named_threats
    from services.opening_unified_source import (
        display_name as _opening_display_name,
    )

    game_doc = {
        "game_id": game_id,
        "user_id": user_id,
        "platform": "coach",
        "pgn": pgn_str,
        "user_color": user_color,
        "result": game_result,
        "date_played": played_at,
        "imported_at": completed_at_iso,
        "is_analyzed": True,  # We already have evals
        "analysis_status": "completed",
        "analyzed_at": completed_at,
        "coach_session_id": session_id,
        # The coach named its threats in this game, so what the student saw
        # here is not proof they see it alone. Kept off the progress counters
        # (services/helped_games.py). Only the second page's coach does that.
        **({"coach_helped": True} if coach_named_threats(session) else {}),
        "opponent_name": "Coach",
        "time_control": "untimed",
        # The curriculum's name first. `opening_name` falls back to
        # `opening_to_teach`, which is a KEY, so title-casing it wrote
        # "Italian Game Black" onto the game record (report_2026-12-14). A
        # real name is left exactly as the curriculum spells it.
        "opening": (
            _opening_display_name(opening_key)
            or _opening_display_name(opening_name)
            or opening_name
            or ""
        ),
        "opening_name": opening_name,
        "opening_key": opening_key,
        "white_player": "You" if user_color == "white" else "Coach",
        "black_player": "Coach" if user_color == "white" else "You",
    }

    # Build move evaluations from session data.
    from config import PWC_GAP_ENRICHMENT

    if PWC_GAP_ENRICHMENT:
        # New path: schema-identical to imported games, gap-enriched, CAPS2 accuracy.
        move_evaluations, accuracy, blunders, mistakes = _build_enriched_coach_move_evaluations(
            move_history, user_color
        )
    else:
        # ---- Legacy path (user moves only, no gap enrichment) ----
        move_evaluations = []
        user_moves_only = [m for m in move_history if isinstance(m, dict) and m.get("by") == "player"]

        blunders = 0
        mistakes = 0
        total_cp_loss = 0

        from services.coach_game_scores import student_loss, white_centipawns

        for m in user_moves_only:
            scores = white_centipawns(m, user_color)
            if scores is None:
                continue
            cp_loss = student_loss(m) or 0

            total_cp_loss += cp_loss
            if cp_loss >= 300:
                blunders += 1
            elif cp_loss >= 100:
                mistakes += 1

            move_evaluations.append({
                "move": m.get("move"),
                "move_number": move_history.index(m) // 2 + 1,
                "eval_before": scores[0],
                "eval_after": scores[1],
                "cp_loss": cp_loss,
                "best_move": m.get("best_move"),
                "fen_before": m.get("fen_before", ""),
                "cognitive_gap": m.get("cognitive_gap"),
                "threat": m.get("threat"),
            })

        total_user_moves = len(user_moves_only)
        accuracy = round((1 - total_cp_loss / max(total_user_moves * 100, 1)) * 100)
        accuracy = max(0, min(100, accuracy))

    analysis_doc = {
        "game_id": game_id,
        "user_id": user_id,
        "created_at": completed_at,
        "analyzed_at": completed_at,
        "stockfish_analysis": {
            "accuracy": accuracy,
            "blunders": blunders,
            "mistakes": mistakes,
            "move_evaluations": move_evaluations,
        },
    }

    # The unique coach_session_id index settles concurrent completion calls.
    # Upserts also repair the historic failure mode where the game row existed
    # but its analysis or downstream evidence never finished.
    game_insert_doc = {
        key: value
        for key, value in game_doc.items()
        if key not in {"is_analyzed", "analysis_status", "analyzed_at"}
    }
    await db.games.update_one(
        {"coach_session_id": session_id},
        {
            "$setOnInsert": game_insert_doc,
            "$set": {
                "is_analyzed": True,
                "analysis_status": "completed",
                "analyzed_at": completed_at,
            },
        },
        upsert=True,
    )
    await db.game_analyses.update_one(
        {"game_id": game_id, "user_id": user_id},
        {"$setOnInsert": analysis_doc},
        upsert=True,
    )
    stored_game = await db.games.find_one(
        {"coach_session_id": session_id},
        {"_id": 0},
    )
    if not go_through:
        from services.coach_game_queue import leave_for_worker

        await leave_for_worker(db, session_id, user_id)
        logger.info(f"[COACH] Kept session {session_id[:8]} as game {game_id} "
                    f"({len(pgn_moves)} moves, {blunders}B {mistakes}M, acc={accuracy}%)")
        return

    stored_analysis = await db.game_analyses.find_one(
        {"game_id": game_id, "user_id": user_id},
        {"_id": 0},
    )
    try:
        from services.analysis_completion_evidence import (
            complete_analyzed_game_evidence,
            pwc_game_context,
        )

        evidence = await complete_analyzed_game_evidence(
            db,
            user_id=user_id,
            game=stored_game or game_doc,
            analysis=stored_analysis or analysis_doc,
            context=pwc_game_context(session),
        )
        await db.coach_sessions.update_one(
            {"session_id": session_id},
            {"$set": {
                "analysis_evidence_status": "completed",
                "analysis_evidence_completion": {
                    key: value
                    for key, value in evidence.items()
                    if key not in {
                        "observations_data",
                        "focus_envelope",
                        "pwc_evidence",
                    }
                },
                "pic_evidence": evidence.get("pwc_evidence"),
            }},
        )
        # Reuse the same aggregate owners imported games refresh after
        # analysis. These are best-effort projections over canonical stored
        # games/evidence; they do not alter the source event.
        try:
            from services.pattern_decay_service import refresh_user_pattern_decay
            await refresh_user_pattern_decay(db, user_id)
        except Exception as aggregate_error:
            logger.warning(
                "[COACH] post-completion aggregate refresh failed for %s: %s",
                session_id[:8],
                aggregate_error,
            )
        try:
            from services.opening_mastery_tracker import (
                update_mastery_from_analyzed_game,
            )

            await update_mastery_from_analyzed_game(db, user_id, game_id)
        except Exception as opening_error:
            logger.warning(
                "[COACH] opening evidence refresh failed for %s: %s",
                session_id[:8],
                opening_error,
            )
    except Exception as evidence_error:
        await db.coach_sessions.update_one(
            {"session_id": session_id},
            {"$set": {
                "analysis_evidence_status": "retryable_error",
                "analysis_evidence_error": type(evidence_error).__name__,
            }},
        )
        logger.exception(
            "[COACH] Evidence completion failed for %s; the worker will try "
            "it again",
            session_id[:8],
        )
        raise

    logger.info(f"[COACH] Promoted/reconciled session {session_id[:8]} → game {game_id} "
                f"({len(pgn_moves)} moves, {blunders}B {mistakes}M, acc={accuracy}%)")


# "The caller said nothing about who was mated" is not the same answer as
# "the caller said the user was not mated", and None cannot tell them apart.
_NO_MATE_ANSWER = object()


def _stored_proof(proof: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Which proof a stored coaching decision keeps.

    A decision carries its proof in two kinds, and a row that keeps only the
    first misreports the strongest sentences the coach says. The guardian's
    "Are you sure?" lines cannot be caption-verified -- there is no played move
    and no better move to check them against yet -- so _guardian_response marks
    them `caption_verified: False, board_verified: True`
    (services/unified_pwc_coaching_2.py), and _guardian_stop only produces one
    for a danger it can prove on the board.

    Storing caption_verified alone made every guard row read as unverified. On
    session a24cec4b (2026-12-27) all three critical_interrupt rows looked
    unchecked; all three were in fact true on the board, including a mate in
    one the student then avoided. `rule_name` says which proof the words rest
    on ("reason_<kind>"); the end of the game teaches the idea it proves
    (services/coach_game_idea.py).
    """
    p = proof or {}
    return {
        "caption_verified": bool(p.get("caption_verified")),
        "board_verified": bool(p.get("board_verified")),
        "rule_name": p.get("rule_name"),
    }


def apply_game_over_to_update(board, update: dict, surface_session: dict | None = None) -> dict:
    """Stamp completion onto `update` when `board` is a finished game.

    ONE definition, called by every path that applies a move. There were
    three such paths on 2026-10-04 and only two carried this block:
    _apply_coach_move had it, the line-10814 path had it, and
    trigger_coach_move_endpoint did not. Mohit was checkmated by the coach
    (Qf2# in session a93e2bea, 56 moves) and the session stayed
    status=active / result=None, so the board said checkmate and the
    product did not. The caption layer then narrated it as an ordinary
    check and asked him which of three escapes he had.

    `result` is from the USER's point of view: the caller passes the board
    after whoever just moved, and checkmate there means the side to move is
    mated. Callers tell us who that is via `user_is_mated`.
    """
    # A repetition is invisible to the board this is usually handed: it is
    # rebuilt from one FEN each request, and python-chess answers every
    # repetition question from the move stack. So the session's own moves are
    # replayed to ask that one question. A tester repeated Rh7+ Kg8 Rg7+ Kh8
    # five times and the game went on (report_2026-12-14, item e).
    # Who was mated is an ANSWER FROM THE CALLER, never a stored field. It is
    # taken out of `update` first, before any early return, because the early
    # return below used to skip the pop that lived at the end of this function:
    # an ordinary, non-final coach move therefore wrote `_user_is_mated: true`
    # onto a live game. Measured on prod 2026-12-27: 31 of 568 coach_sessions
    # carried it, 9 of them still status=active, one at the position after
    # 1.e4, and it is never stored false. A stored flag saying a game in
    # progress was a checkmate is a trap for whoever reads it next.
    user_is_mated = update.pop("_user_is_mated", _NO_MATE_ANSWER)

    drawn_outright = None
    try:
        from services.coach_game_board import board_with_history, drawn_without_a_claim
        if board.move_stack and len(board.move_stack) > 1:
            drawn_outright = drawn_without_a_claim(board)
        if drawn_outright is None and surface_session:
            drawn_outright = drawn_without_a_claim(board_with_history(surface_session))
    except Exception as exc:
        logger.debug("[coach_play] repetition check skipped: %s", str(exc)[:120])

    if not board.is_game_over() and not drawn_outright:
        return update
    # Every finished game says how it ended and how long it was
    # (docs/coaching_intelligence_scope.md, 1b). Plies are counted from the
    # move counter, so a game started from a set position counts from there.
    update["plies_at_end"] = (board.fullmove_number - 1) * 2 + (0 if board.turn else 1)
    if board.is_checkmate():
        update["termination_reason"] = "checkmate"
    elif board.is_stalemate():
        update["termination_reason"] = "stalemate"
    elif board.is_insufficient_material():
        update["termination_reason"] = "insufficient_material"
    elif drawn_outright:
        update["termination_reason"] = drawn_outright
    if board.is_checkmate():
        update["status"] = "completed"
        # No silent default. A caller that does not say who was mated gets a
        # completed game with no result, and a log line -- rather than a
        # confident "loss" that might be a win. The whole reason this helper
        # exists is that a missing branch shipped quietly for weeks.
        if user_is_mated is not _NO_MATE_ANSWER:
            update["result"] = "loss" if user_is_mated else "win"
        else:
            logger.warning(
                "[coach_play] game over stamped without _user_is_mated; "
                "result left unset rather than guessed"
            )
    elif board.is_stalemate() or board.is_insufficient_material() or drawn_outright:
        # Repetition and the move count used to set a termination_reason and
        # leave the game active with no result -- the reason was stamped and
        # the game went on anyway.
        update["status"] = "completed"
        update["result"] = "draw"
    if (
        update.get("status") == "completed"
        and (surface_session or {}).get("experience_version") == "unified_v1"
    ):
        update["unified_journey.completed_at"] = datetime.now(timezone.utc).isoformat()
        update["unified_journey.completion_result"] = update.get("result")
    return update


async def _apply_coach_move(
    db,
    session_id: str,
    fen: str,
    coach_move_san: str,
    move_history: list,
    teaching_context: Optional[dict] = None,
) -> bool:
    """
    ONE function to apply a coach move. ALL paths use this.
    Sets: current_fen, move_history, coach_move_pending, last_coach_move, status.
    Returns True if successful.

    ``teaching_context`` is why the coach chose THIS move, from
    ``PedagogicalOpponent.get_teaching_context()``. It is optional because not
    every caller has one: a scripted opening reply and a finishing move are
    picked without the selector, so they get None.

    Pass it ONLY for the move it actually describes. ``last_teaching_context``
    keeps whatever the previous call left in it, so handing it over after a
    scripted or finishing move would attach a chess claim about a different
    move -- the same class of bug the stale-intent guard in
    coach_opponent.py already fixes inside the selector.

    Why this parameter exists: Play with Coach 2 goes through
    ``_unified_coach_turn``, which never read the context, so every unified
    coach move reached the caption layer with no intent at all. The card then
    fell through to a weaker true sentence -- "Bd7 attacks your queen on c6,
    and it has no defender" instead of "the coach left one of its pieces
    loose, look for the capture" -- even though the engine search for the
    student's best reply had already run and been thrown away
    (report_2026-12-14 items R99 and R100).
    """
    import chess as _chess
    try:
        surface_session = await db.coach_sessions.find_one(
            {"session_id": session_id},
            # The last three are the clock's: how long the game is, what the
            # coach has left, and when the coach's think began. A projection
            # that leaves them out does not fail -- it silently charges the
            # coach from the game's base time on every move.
            {"_id": 0, "game_mode": 1, "experience_version": 1, "user_id": 1,
             "time_control": 1, "coach_time_remaining": 1, "last_move_at": 1},
        ) or {}
        quiet_surface = (
            surface_session.get("game_mode") == "play"
            or surface_session.get("experience_version") == "unified_v1"
        )
        board = _chess.Board(fen)
        chess_move = board.parse_san(coach_move_san)
        board.push(chess_move)
        fen_after = board.fen()

        entry = {
            "move": coach_move_san,
            "san": coach_move_san,
            "uci": chess_move.uci(),
            "by": "coach",
            "fen_before": fen,
            "fen_after": fen_after,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
        # Same keys, same spellings, as the legacy writer further down this
        # file. get_interactive_coaching reads the move_history ENTRY (not the
        # last_coach_move summary field), so one shape has to serve both paths
        # or the card quality depends on which pipeline played the move.
        if teaching_context:
            entry.update({
                "teaching_goal": teaching_context.get("teaching_goal"),
                "is_best_move": teaching_context.get("is_best_move", True),
                "teaching_intent": teaching_context.get("teaching_goal"),
                "intent_reason": teaching_context.get("intent_reason"),
                "why_instructive": teaching_context.get("why_instructive"),
                "v2": teaching_context.get("v2", False),
                # What the student should actually do about this move, from one
                # search at the time it was played. Absent means nobody
                # searched -- never "go ahead".
                "student_best_reply": teaching_context.get("student_best_reply"),
                "student_best_reply_uci": teaching_context.get(
                    "student_best_reply_uci"),
            })

        update = {
            "coach_move_pending": False,
            "last_coach_move": {
                "move": coach_move_san,
                "san": coach_move_san,
                "uci": chess_move.uci(),
                "explanation": (
                    None
                    if quiet_surface
                    else get_coach_move_explanation(coach_move_san, fen)
                ),
            },
        }

        # Check game over — ONE definition, shared with every other path
        # that applies a move. See apply_game_over_to_update.
        update["_user_is_mated"] = True  # the coach just moved, so the user is mated
        update = apply_game_over_to_update(board, update, surface_session)

        # The coach's think ends here, so the coach's clock pays for it and
        # the student's is untouched. Applied AFTER the game-over helper, which
        # owns its own keys and must not have the clock's mixed into its
        # reasoning. A game that just ended still records the time it took.
        from services.coach_clock import clock_fields

        update.update(
            clock_fields(surface_session, "coach", datetime.now(timezone.utc))
        )

        # Compare-and-swap, not read-modify-write: trigger_coach_move_endpoint
        # and _process_move_and_respond can be resolving the same turn right now.
        landed = await _append_move_atomically(
            db,
            session_id,
            entry=entry,
            fen_before=fen,
            fen_after=fen_after,
            expected_history_length=len(move_history),
            extra_set=update,
        )
        if not landed:
            logger.info(
                "[COACH MOVE] %s not applied to %s; another path already "
                "resolved this turn",
                coach_move_san, session_id[:8],
            )
            return False
        # Keep the caller's local list consistent with what was stored.
        move_history.append(entry)
        logger.info(f"[COACH MOVE] {coach_move_san} applied to {session_id}")

        # Play mode is strictly silent. Unified Coach mode has one narration
        # owner in evaluate-pending, so the shared move writer must not create
        # legacy nags or a second V5 message after the opponent replies.
        if quiet_surface:
            publish_session_event(session_id, {
                "type": "coach_turn_ready",
                "move": coach_move_san,
                "fen": fen_after,
            })
            if update.get("status") == "completed":
                await _leave_finished_game(
                    db, session_id, (surface_session or {}).get("user_id"))
                publish_session_event(session_id, {
                    "type": "game_over",
                    "result": update.get("result"),
                })
            return True

        # ── PHASE 3: PRE-MOVE NAG (2026-07-08, Mohit's Phase 2 follow-up) ──
        # After the coach's move, the position handed BACK to the user may be
        # critical (in check, ≥2 attacked pieces). When the user's active
        # focus is time_management, fire a pre-move coach_message so the
        # user sees a "take the clock" nudge BEFORE they move — not just an
        # impulse_warning after they blunder fast. Restraint: at most once
        # per session (checked via coach_messages count). Silent when focus
        # isn't time_management OR the position isn't critical.
        try:
            _sess_after = await db.coach_sessions.find_one(
                {"session_id": session_id},
                {"_id": 0, "session_focus": 1},
            ) or {}
            _sf_topic = (_sess_after.get("session_focus") or {}).get("topic_key")
            if _sf_topic == "time_management":
                from services.mission_scoreboard import position_is_critical
                if position_is_critical(fen_after):
                    _already = await db.coach_messages.count_documents({
                        "session_id": session_id, "type": "pre_move_nag",
                    })
                    if _already == 0:
                        _nag = (
                            "⚠ Critical moment — take 10 seconds before you move. "
                            "That's your time management focus this week."
                        )
                        await db.coach_messages.insert_one({
                            "session_id": session_id,
                            "type": "pre_move_nag",
                            "message": _nag,
                            "fen": fen_after,
                            "after_coach_move": coach_move_san,
                            "created_at": datetime.now(timezone.utc),
                            "read": False,
                        })
                        logger.info(f"[pre_move_nag] fired for {session_id} after coach {coach_move_san}")
        except Exception as _nag_e:
            logger.warning(f"pre_move_nag check failed: {_nag_e}")

        # ── FOCUS PRE-MOVE NAG (refactored 2026-07-09) ────────────────
        # Dispatches per-focus branch. Branch's find_issues on fen_after
        # + suppress-if-warning-fired restraint live in the shared helper.
        try:
            from services.focus_coaching_branches import (
                get_branch_for_focus as _get_branch, fire_focus_nag as _fire_nag,
            )
            _sess_fbnag = await db.coach_sessions.find_one(
                {"session_id": session_id},
                {"_id": 0, "session_focus": 1, "user_color": 1, "move_history": 1},
            ) or {}
            _focus_key_nag = (_sess_fbnag.get("session_focus") or {}).get("topic_key")
            _branch_nag = _get_branch(_focus_key_nag)
            if _branch_nag:
                _uc_nag = _sess_fbnag.get("user_color") or "white"
                await _fire_nag(
                    db, _sess_fbnag, _branch_nag, fen_after,
                    _uc_nag, coach_move_san, session_id,
                )
        except Exception as _fb_nag_e:
            logger.warning(f"focus nag dispatch failed: {_fb_nag_e}")

        # ── GENERALIZED FOCUS PRE-MOVE NAG (2026-07-09) ─────────────────
        # Extends Phase 3's pre-move nag to every focus topic. time_management
        # and piece_safety have dedicated blocks above (specialized detectors);
        # every OTHER focus uses position_is_critical as the gate + topic-
        # specific text. Same restraint (one nag per session across ALL nag
        # types via `type == 'pre_move_nag'` — the dedicated blocks above
        # also use that type, so they don't double-fire).
        _PRE_MOVE_NAG_BY_TOPIC = {
            "king_safety":        "⚠ Your king is under fire — defend before you push. "
                                  "That's your king safety focus this week.",
            "missed_tactic":      "⚠ There's a tactic here — scan for forks, pins, and checks "
                                  "before you move. That's your tactical focus this week.",
            "tactical_oversight": "⚠ Look at their last move — what does it attack? "
                                  "That's your tactical-awareness focus this week.",
            "calculation_depth":  "⚠ Complex position — calculate two moves deep before you commit. "
                                  "That's your calculation focus this week.",
            "piece_activity":     "⚠ Pause — is any of your pieces doing nothing? "
                                  "That's your piece-activity focus this week.",
            "endgame_technique":  "⚠ Endgame technique matters here — think about the pattern "
                                  "before you move. That's your endgame focus this week.",
            "pawn_structure":     "⚠ Structural moment — look at the pawn breaks before you move. "
                                  "That's your pawn-structure focus this week.",
            # opening_knowledge intentionally omitted — book theory is
            # different in kind from tactical-critical positions.
        }
        try:
            _sess_gen = await db.coach_sessions.find_one(
                {"session_id": session_id},
                {"_id": 0, "session_focus": 1},
            ) or {}
            _sf_gen = (_sess_gen.get("session_focus") or {}).get("topic_key")
            _gen_text = _PRE_MOVE_NAG_BY_TOPIC.get(_sf_gen)
            if _gen_text:
                from services.mission_scoreboard import position_is_critical
                if position_is_critical(fen_after):
                    _already_gen = await db.coach_messages.count_documents({
                        "session_id": session_id, "type": "pre_move_nag",
                    })
                    if _already_gen == 0:
                        await db.coach_messages.insert_one({
                            "session_id": session_id,
                            "type": "pre_move_nag",
                            "message": _gen_text,
                            "focus_topic": _sf_gen,
                            "fen": fen_after,
                            "after_coach_move": coach_move_san,
                            "created_at": datetime.now(timezone.utc),
                            "read": False,
                        })
                        logger.info(f"[pre_move_nag/generalized] fired for {session_id} focus={_sf_gen} after coach {coach_move_san}")
        except Exception as _gen_e:
            logger.warning(f"generalized pre_move_nag check failed: {_gen_e}")

        # Phase 1.3 — adaptive coach-move teaching (Mohit 2026-05-18).
        # Surface V5 named-pattern teaching for the coach's move when
        # a shape/principle hit + adaptive weight + 2/6 cooldown all
        # agree. Wraps everything; never fails coach-move application.
        try:
            from services.live_v5_teaching import evaluate_coach_move_teaching
            from services.coaching_encounter_weights import (
                get_user_principle_weights,
                record_principle_fire,
            )

            _session_doc = await db.coach_sessions.find_one({"session_id": session_id}) or {}
            _user_doc = await db.users.find_one({"user_id": _session_doc.get("user_id")}) or {}
            _coach_moves_made = sum(
                1 for m in _session_doc.get("move_history", []) if m.get("by") == "coach"
            )
            _coach_v5_surfaced = _session_doc.get("coach_v5_surfaced_indices", []) or []
            _move_history_san = [
                m.get("move", "") for m in (_session_doc.get("move_history") or [])
                if m.get("move")
            ]
            # Phase 1.6 — same encounter-weights read as the user-move
            # path. Cross-session principle repetition gate.
            _encounter_weights = await get_user_principle_weights(
                db, _session_doc.get("user_id") or ""
            )

            _decision = evaluate_coach_move_teaching(
                fen_before_coach_move=fen,
                coach_move_san=coach_move_san,
                pv_after_coach=None,
                move_history_san=_move_history_san[:-1],  # exclude this just-pushed coach move
                full_move_number=_session_doc.get("move_history", [{}])[-1].get("move_number"),
                user_doc=_user_doc,
                session_doc=_session_doc,
                coach_moves_made=_coach_moves_made,
                coach_v5_surfaced_indices=_coach_v5_surfaced,
                encounter_weights=_encounter_weights,
            )
            if _decision.should_surface and _decision.v5_block is not None:
                _coach_v5_surfaced = list(_coach_v5_surfaced) + [_coach_moves_made]
                await db.coach_sessions.update_one(
                    {"session_id": session_id},
                    {"$set": {"coach_v5_surfaced_indices": _coach_v5_surfaced}},
                )
                # Phase 1.6 — record the fire so cross-session decay
                # tracks coach-move teaching too. Best-effort, non-fatal.
                try:
                    _fire_pid = _decision.v5_block.get("principle_id")
                    if _fire_pid and _session_doc.get("user_id"):
                        await record_principle_fire(
                            db, _session_doc["user_id"], _fire_pid
                        )
                except Exception:
                    logger.exception(
                        "[live_v5.coach] record_principle_fire failed (non-fatal)"
                    )
                await db.coach_messages.insert_one({
                    "session_id": session_id,
                    "type": "v5_teaching",
                    "move_san": coach_move_san,
                    "anchor_name": _decision.v5_block.get("anchor_name"),
                    "anchor_detail": _decision.v5_block.get("anchor_detail"),
                    "message": _decision.v5_block.get("deterministic_draft"),
                    "principle_id": _decision.v5_block.get("principle_id"),
                    "shape_pattern_id": _decision.v5_block.get("shape_pattern_id"),
                    "polish_status": "draft",
                    "is_coach_move_teaching": True,
                    "protected_entities": _decision.v5_block.get("protected_entities") or [],
                    "created_at": datetime.now(timezone.utc),
                    "read": False,
                })
                logger.info(
                    f"[live_v5.coach] surfaced session={session_id[:8]} "
                    f"coach_move={coach_move_san} anchor={_decision.v5_block.get('anchor_name')!r} "
                    f"weight={_decision.teaching_weight:.2f}"
                )
            else:
                logger.debug(
                    f"[live_v5.coach] no surface session={session_id[:8]} "
                    f"coach_move={coach_move_san} reason={_decision.reason}"
                )
        except Exception:
            logger.exception(f"[live_v5.coach] error evaluating teaching for session={session_id}")

        # Push: coach turn is ready. Frontend fetches /move-feedback on this signal.
        publish_session_event(session_id, {
            "type": "coach_turn_ready",
            "move": coach_move_san,
            "fen": fen_after,
        })
        if update.get("status") == "completed":
            publish_session_event(session_id, {
                "type": "game_over",
                "result": update.get("result"),
            })
        return True

    except Exception as e:
        logger.error(f"[COACH MOVE] Failed to apply {coach_move_san}: {e}")
        await db.coach_sessions.update_one(
            {"session_id": session_id},
            {"$set": {"coach_move_pending": False}}
        )
        # Still notify the frontend so it doesn't hang — failure signal.
        publish_session_event(session_id, {"type": "coach_turn_failed"})
        return False


async def _promote_and_analyze_completed_game(db, session_id: str, user_id: str):
    """Play Mode's game-end analysis — the promote-to-Lab + full postgame
    analysis that Coach Mode gets for free via _process_move_and_respond.
    Play Mode skips that function entirely (it's built around the
    coaching-commentary pipeline Play Mode doesn't want), which meant a
    Play Mode game ending by actual checkmate/stalemate — from either
    side's move — never got promoted to games/game_analyses and never ran
    postgame_analysis, unlike a resigned game (which gets both from the
    always-on /coach/play/end path). Call this whenever a Play Mode
    session's status flips to "completed" via a move (not resign).
    """
    if not user_id:
        return
    try:
        await _promote_session_to_game(db, session_id, user_id)
    except Exception as e:
        logger.warning(f"[PLAY MODE] Game promotion failed for {session_id[:8]}: {e}")

    try:
        session_doc = await db.coach_sessions.find_one({"session_id": session_id})
        if not session_doc:
            return
        move_history = session_doc.get("move_history", [])
        if len(move_history) < 4:
            return
        from services.postgame_analysis import analyze_postgame
        await analyze_postgame(
            db=db,
            session_id=session_id,
            user_id=user_id,
            move_history=move_history,
            evaluations=session_doc.get("evaluations", []),
            game_result=session_doc.get("result"),
            user_rating=coaching_rating_of(session_doc),
            user_color=session_doc.get("user_color", "white"),
            time_controls=session_doc.get("time_controls"),
        )
        logger.info(f"[PLAY MODE] Postgame analysis completed for {session_id[:8]}")
    except Exception as e:
        logger.warning(f"[PLAY MODE] Postgame analysis failed for {session_id[:8]}: {e}")


async def _play_mode_coach_move(session_id: str, fen_after_user: str, user_rating: int):
    """Play Mode's opponent reply. Same engine move as Coach Mode's
    _process_move_and_respond, minus the coaching commentary/analysis
    pipeline — Play Mode is "pure chess, no coaching", not "no opponent".

    Re-fetches move_history fresh from the DB (rather than trusting an
    in-memory list passed at task-creation time) to match
    _process_move_and_respond's pattern and avoid any staleness.
    """
    from coach_play.coach_opponent import CoachOpponent

    try:
        session_doc = await db.coach_sessions.find_one({"session_id": session_id})
        move_history = session_doc.get("move_history", []) if session_doc else []
        coach = CoachOpponent(user_rating=user_rating)
        from coach_play.coach_opponent import session_history_to_uci
        from services.opening_practice_play import realistic_reply
        coach_move_san = realistic_reply(
            (session_doc or {}).get("opening_practice"), fen_after_user,
            len(move_history) // 2,
        ) or await coach.get_move(
            fen_after_user,
            session_history_to_uci(move_history, fen_after_user),
        )
        if not coach_move_san:
            logger.error(f"[PLAY MODE] Coach found no move for session {session_id[:8]}")
            await db.coach_sessions.update_one(
                {"session_id": session_id}, {"$set": {"coach_move_pending": False}}
            )
            publish_session_event(session_id, {"type": "coach_turn_failed"})
            return
        await _apply_coach_move(db, session_id, fen_after_user, coach_move_san, move_history)

        # If the coach's own move just ended the game (checkmate/stalemate),
        # Play Mode's /move handler never calls _process_move_and_respond —
        # which is where this would normally happen. Close that gap here.
        updated = await db.coach_sessions.find_one(
            {"session_id": session_id}, {"_id": 0, "status": 1, "user_id": 1}
        )
        if updated and updated.get("status") == "completed":
            await _promote_and_analyze_completed_game(
                db, session_id, updated.get("user_id")
            )
    except Exception as e:
        logger.error(f"[PLAY MODE] Coach move failed for session {session_id[:8]}: {e}")
        await db.coach_sessions.update_one(
            {"session_id": session_id}, {"$set": {"coach_move_pending": False}}
        )
        publish_session_event(session_id, {"type": "coach_turn_failed"})


async def _unified_coach_turn(
    *,
    session_id: str,
    user_move: str,
    fen_after_user: str,
    user_rating: int,
    move_number: int,
    game_over: bool,
    expected_action_revision: int,
):
    """Persist one live eval, then make one quiet pedagogical reply.

    Unified sessions never enter the legacy narration pipeline. The existing
    PedagogicalOpponent remains responsible for choosing a sound, useful
    reply; ``_apply_coach_move`` owns the atomic write and is silent for this
    experience version.
    """
    try:
        session_doc = await db.coach_sessions.find_one(
            {"session_id": session_id}, {"_id": 0}
        )
        if not session_doc:
            return
        if int(session_doc.get("action_revision") or 0) != expected_action_revision:
            logger.info(f"Skipping stale unified coach task for session {session_id}")
            return
        if session_doc.get("experience_version") != "unified_v1":
            return

        move_history = session_doc.get("move_history") or []
        user_index = next(
            (
                index
                for index in range(len(move_history) - 1, -1, -1)
                if move_history[index].get("by") == "player"
                and move_history[index].get("move") == user_move
            ),
            -1,
        )
        played_uci = ""
        if 0 <= user_index < len(move_history):
            played_uci = str(move_history[user_index].get("uci") or "").lower()

        # ANY decision that graded this move counts, including the background
        # fallback: the end screen counts the rows written here, so a move
        # graded for the card and not written here reads as a move nobody
        # looked at (report_2026-12-14, item c).
        evidence = card_grade_row(session_doc, user_index, played_uci)
        if user_index >= 0 and evidence:
            from services.unified_pwc_coaching import engine_evidence_for_player

            evidence = engine_evidence_for_player(
                evidence, session_doc.get("user_color") or "white"
            )
            enrichment = {
                f"move_history.{user_index}.eval_before": evidence.get("eval_before"),
                f"move_history.{user_index}.eval_after": evidence.get("eval_after"),
                f"move_history.{user_index}.cp_loss": evidence.get("cp_loss"),
                f"move_history.{user_index}.best_move": evidence.get("best_move"),
                f"move_history.{user_index}.evaluation": evidence.get("move_quality"),
            }
            await db.coach_sessions.update_one(
                {"session_id": session_id}, {"$set": enrichment}
            )
            await db.coach_sessions.update_one(
                {
                    "session_id": session_id,
                    "evaluations.move_index": {"$ne": user_index},
                },
                {"$push": {"evaluations": {
                    "move_index": user_index,
                    "move_number": move_number,
                    "move": user_move,
                    "by": "player",
                    "score": evidence.get("eval_after"),
                    "eval_before": evidence.get("eval_before"),
                    "eval_after": evidence.get("eval_after"),
                    "cp_loss": evidence.get("cp_loss"),
                    "best_move": evidence.get("best_move"),
                    "move_quality": evidence.get("move_quality"),
                    "source": "pwc_unified_v1",
                }}},
            )

        if game_over:
            await _promote_and_analyze_completed_game(
                db, session_id, session_doc.get("user_id")
            )
            return

        from coach_play.coach_opponent import PedagogicalOpponent

        history_san = [
            item.get("move") for item in move_history if item.get("move")
        ]
        primary_focus = (
            (session_doc.get("coaching_context") or {}).get("primary_focus") or {}
        ).get("topic_key")
        opponent = PedagogicalOpponent(
            user_rating=user_rating,
            teaching_mode="balanced",
            student_weaknesses=session_doc.get("student_weaknesses") or [],
            teaching_focus=primary_focus,
            move_history=history_san,
            user_color=session_doc.get("user_color") or "white",
            last_game_violations=[],
        )
        opponent.human_user_id = session_doc.get("user_id")  # scope 1c: human-move opponent when on
        opponent.opening_practice = session_doc.get("opening_practice")
        coach_move_san = None
        teaching_moves = session_doc.get("opening_teaching_moves") or []
        expected_index = len(move_history)
        follows_requested_line = bool(teaching_moves)
        if follows_requested_line:
            for index, item in enumerate(move_history):
                if index >= len(teaching_moves):
                    break
                played = str(item.get("move") or "").replace("+", "").replace("#", "").lower()
                expected = str(teaching_moves[index]).replace("+", "").replace("#", "").lower()
                if played != expected:
                    follows_requested_line = False
                    break
        if follows_requested_line and expected_index < len(teaching_moves):
            requested_reply = str(teaching_moves[expected_index] or "")
            try:
                requested_board = chess.Board(fen_after_user)
                requested_board.parse_san(requested_reply)
                coach_move_san = requested_reply
            except (ValueError, chess.InvalidMoveError, chess.IllegalMoveError):
                coach_move_san = None
        if not coach_move_san and session_doc.get("pwc2"):
            from services.finish_the_game import finishing_move

            coach_move_san = await _asyncio.to_thread(finishing_move, fen_after_user)
        # Only the selector knows WHY the move was chosen. A scripted opening
        # reply and a finishing move are picked without it, and
        # last_teaching_context still holds the PREVIOUS move's reasons, so
        # those two must carry no context at all rather than a stale one.
        teaching_context = None
        if not coach_move_san:
            coach_move_san = await opponent.get_move(fen_after_user)
            if coach_move_san:
                teaching_context = opponent.get_teaching_context() or None
        if not coach_move_san:
            raise RuntimeError("opponent returned no legal reply")

        fresh = await db.coach_sessions.find_one(
            {"session_id": session_id},
            {"_id": 0, "action_revision": 1, "move_history": 1},
        ) or {}
        if int(fresh.get("action_revision") or 0) != expected_action_revision:
            logger.info(f"Skipping stale unified reply for session {session_id}")
            return
        landed = await _apply_coach_move(
            db,
            session_id,
            fen_after_user,
            coach_move_san,
            fresh.get("move_history") or [],
            teaching_context=teaching_context,
        )
        if not landed:
            return
        updated = await db.coach_sessions.find_one(
            {"session_id": session_id},
            {"_id": 0, "status": 1, "user_id": 1},
        )
        if updated and updated.get("status") == "completed":
            await _promote_and_analyze_completed_game(
                db, session_id, updated.get("user_id")
            )
    except Exception as exc:
        logger.error(f"[UNIFIED PWC] Coach turn failed for {session_id[:8]}: {exc}")
        await db.coach_sessions.update_one(
            {"session_id": session_id}, {"$set": {"coach_move_pending": False}}
        )
        publish_session_event(session_id, {"type": "coach_turn_failed"})


async def _process_move_and_respond(*args, **kwargs):
    """Time the coach's reply pipeline, then run it.

    The player waits on exactly this task: until it finishes, the board still
    says the coach is thinking. Added 2026-12-09, when "Play with Coach takes too
    long" could only be answered by reading code -- nothing recorded how long a
    reply actually took. One log line per move, same shape as the timing lines
    routes/training.py already emits, so the answer is grep-able:

        grep "coach reply timing" -- docker logs chess-coach-backend

    A slow reply is now a number, not an argument.
    """
    import time as _t
    _started = _t.perf_counter()
    _session_id = kwargs.get("session_id") or (args[0] if args else "?")
    _outcome = "ok"
    try:
        return await _process_move_and_respond_inner(*args, **kwargs)
    except Exception:
        _outcome = "error"
        raise
    finally:
        _elapsed = _t.perf_counter() - _started
        # INFO so it is on in production; WARNING past 3s so slow replies stand
        # out without having to filter.
        _line = (
            f"coach reply timing: session={_session_id} outcome={_outcome} "
            f"total={_elapsed:.2f}s"
        )
        if _elapsed >= 3.0:
            logger.warning(_line + " SLOW")
        else:
            logger.info(_line)


async def _process_move_and_respond_inner(
    session_id: str,
    user_move: str,
    fen_before: str,
    fen_after_user: str,
    user_rating: int,
    user_color: str,
    move_number: int,
    game_over: bool,
    expected_action_revision: int,
):
    """
    Background task: Analyze user's move, generate message, then make coach's move.

    Order:
    1. Analyze user's move with Stockfish
    2. Generate coach message if triggered
    3. Make coach's responding move
    4. Store everything for frontend to poll
    """
    from coach_play.coach_commentary import get_quick_analysis
    from coach_play.coaching_triggers import should_coach_speak
    from coach_play.coach_opponent import CoachOpponent
    from datetime import datetime, timezone
    import chess

    async def _is_current_revision() -> bool:
        current_doc = await db.coach_sessions.find_one(
            {"session_id": session_id},
            {"_id": 0, "action_revision": 1},
        )
        return bool(current_doc) and current_doc.get("action_revision", 0) == expected_action_revision
    
    try:
        # FAST PATH: When curriculum is active, skip heavy analysis
        session_doc_check = await db.coach_sessions.find_one({"session_id": session_id})
        if session_doc_check and session_doc_check.get("experience_version") == "unified_v1":
            await _unified_coach_turn(
                session_id=session_id,
                user_move=user_move,
                fen_after_user=fen_after_user,
                user_rating=user_rating,
                move_number=move_number,
                game_over=game_over,
                expected_action_revision=expected_action_revision,
            )
            return
        if session_doc_check and session_doc_check.get("curriculum_active") and not game_over:
            from services.coach_move_pipeline import get_curriculum_coach_move, get_simple_coach_move
            import asyncio as _asyncio
            
            move_history = session_doc_check.get("move_history", [])
            
            # Try curriculum first (instant)
            coach_move_san = await get_curriculum_coach_move(db, session_doc_check, user_color)
            
            # Fallback to simple Stockfish
            if not coach_move_san:
                coach_move_san = await get_simple_coach_move(
                    db,
                    fen_after_user,
                    user_rating,
                    move_history=session_doc_check.get("move_history", []),
                )
            
            if coach_move_san:
                await _asyncio.sleep(1.5)  # Brief pause for UX
                success = await _apply_coach_move(db, session_id, fen_after_user, coach_move_san, move_history)
                if success:
                    return
            
            # Both failed — don't fall through to heavy path
            logger.warning(f"Curriculum: no move found for {session_id}")
            await db.coach_sessions.update_one(
                {"session_id": session_id}, {"$set": {"coach_move_pending": False}})
            return
        
        # NORMAL PATH: Reuse eval from evaluate-pending (no duplicate Stockfish!)
        # evaluate-pending already ran Stockfish and stored the result in coaching_decisions.
        # We just need to read it and store in move_history for post-game analysis.
        if not await _is_current_revision():
            logger.info(f"Skipping stale coach task for session {session_id}")
            return

        session_doc = await db.coach_sessions.find_one({"session_id": session_id})
        if not session_doc:
            return

        # Get eval data from the coaching_decision that evaluate-pending just stored
        analysis = {"eval_before": 0, "eval_after": 0, "best_move": None,
                    "is_best_move": False, "is_candidate": False, "phase": "middlegame"}
        decisions = session_doc.get("coaching_decisions", [])
        if decisions:
            last_decision = decisions[-1]
            # Use eval from evaluate-pending's fast_eval
            analysis["best_move"] = last_decision.get("best_move")
            cp_loss_from_ep = last_decision.get("cp_loss", 0)
            # Reconstruct rough evals from cp_loss (evaluate-pending stores this)
            analysis["eval_before"] = 0  # Will be overwritten below if available
            analysis["eval_after"] = 0

        # Check if the move_history entry already has eval (from evaluate-pending's fast path)
        move_history = session_doc.get("move_history", [])
        # Index of the entry this block enriches, so the write below can target
        # that element's fields instead of replacing the whole array.
        from services.coach_game_scores import (
            student_loss, white_centipawns, white_scores,
        )

        _eval_index = -1
        for i in range(len(move_history) - 1, -1, -1):
            if move_history[i].get("move") == user_move and move_history[i].get("by") == "player":
                # If evaluate-pending already stored evals, use them
                if move_history[i].get("eval_before") is not None:
                    analysis["eval_before"] = move_history[i]["eval_before"]
                    analysis["eval_after"] = move_history[i]["eval_after"]
                    analysis["best_move"] = move_history[i].get("best_move", analysis["best_move"])
                    analysis["is_best_move"] = move_history[i].get("is_best_move", False)
                else:
                    # Fallback: run quick analysis only if we have NO eval data at all
                    try:
                        quick = await get_quick_analysis(
                            fen_before=fen_before, move_san=user_move,
                            fen_after=fen_after_user, user_color=user_color,
                            move_number=move_number
                        )
                        analysis = quick
                        move_history[i]["eval_before"] = quick.get("eval_before", 0)
                        move_history[i]["eval_after"] = quick.get("eval_after", 0)
                        move_history[i]["is_best_move"] = quick.get("is_best_move", False)
                        move_history[i]["best_move"] = quick.get("best_move")
                    except Exception:
                        pass

                # The grade the student was shown stands. This used to
                # overwrite it with one worked out here, from a second search
                # of the same position -- so the end screen could contradict
                # the card the student had already read (report_2026-12-14,
                # game 5d6a5e94: cards 1/3/1, end screen 4/1/4). It fills in
                # only where the live card never wrote one, which is the
                # legacy path's own grade.
                if not move_history[i].get("evaluation"):
                    # The grader reads White's side; `analysis` is the student's.
                    graded = white_scores(
                        {**analysis, "move": user_move}, user_color
                    ) or (0, 0)
                    move_history[i]["evaluation"] = _classify_move(
                        *graded,
                        user_color,
                        user_rating=coaching_rating_of(session_doc),
                    )
                # 2026-07-24: stamp criticality onto the move so
                # mission_scoreboard's is_focus_moment (time_management
                # branch specifically) has something real to read. This
                # field was never being set anywhere on move_history —
                # position_is_critical() was only ever used transiently
                # for the pre-move nag message, never persisted.
                try:
                    from services.mission_scoreboard import position_is_critical
                    move_history[i]["is_critical"] = position_is_critical(fen_before)
                except Exception:
                    pass
                _eval_index = i
                break

        # Store evaluations list for post-game analysis
        evaluations = session_doc.get("evaluations", [])
        _row = {
            "move_number": move_number,
            "move": user_move,
            "by": "player",
            "score": analysis.get("eval_after", 0),
            "eval_before": analysis.get("eval_before", 0),
            "eval_after": analysis.get("eval_after", 0),
            "best_move": analysis.get("best_move"),
        }
        if 0 <= _eval_index < len(move_history):
            # Which move this is about. Without it the end screen could only
            # match the row by notation, and this very game played Nc3 twice
            # (report_2026-12-14, game 5d6a5e94) -- the first Nc3 then took
            # the second one's numbers. The grade travels with it so the
            # screen never has to work one out.
            _row["move_index"] = _eval_index
            _row["move_quality"] = move_history[_eval_index].get("evaluation")
        evaluations.append(_row)

        # This block ENRICHES one existing entry (eval_before/eval_after/
        # evaluation/is_critical) -- it does not append. Writing the whole array
        # back was the dangerous part: `move_history` came from a session_doc
        # read earlier, so a coach move that landed in between was erased by
        # this write. That is the likeliest mechanism behind the 2026-09-10
        # report where the API returned coach_move "e5" and the stored history
        # held "e6". Update only the fields of the one element instead, so a
        # concurrent append cannot be clobbered.
        _enrich: Dict[str, Any] = {"evaluations": evaluations}
        if 0 <= _eval_index < len(move_history):
            for _field in (
                "eval_before", "eval_after", "is_best_move", "best_move",
                "evaluation", "is_critical",
            ):
                if _field in move_history[_eval_index]:
                    _enrich[f"move_history.{_eval_index}.{_field}"] = (
                        move_history[_eval_index][_field]
                    )
        await db.coach_sessions.update_one(
            {"session_id": session_id},
            {"$set": _enrich},
        )

        # Generate trigger from cached analysis (no extra Stockfish call)
        trigger = should_coach_speak(
            user_rating=user_rating,
            move_san=user_move,
            eval_before=analysis.get("eval_before", 0),
            eval_after=analysis.get("eval_after", 0),
            is_best_move=analysis.get("is_best_move", False),
            is_candidate=analysis.get("is_candidate", False),
            best_move_san=analysis.get("best_move"),
            phase=analysis.get("phase", "middlegame"),
            move_number=move_number,
            opening_name=analysis.get("opening_name")
        )

        # === THE SESSION'S OWN OBJECTIVE ===
        # The trigger above decides on cost alone, so it cannot tell the one
        # thing this session is about from anything else that happened. This
        # block asks that second question, using the production prover on the
        # board and the analysis already cached here -- no extra engine call.
        try:
            await _observe_session_objective(
                session_id=session_id,
                move_san=user_move,
                move_number=move_number,
            )
        except Exception as _obj_exc:
            logger.warning("session objective observation failed: %s",
                           str(_obj_exc)[:160])

        # === FALLBACK DECISION: If evaluate-pending missed this move ===
        try:
            existing_decisions = session_doc.get("coaching_decisions", [])
            move_idx = len(move_history) - 1
            already_has = any(d.get("move_index") == move_idx for d in existing_decisions)

            if not already_has:
                bg_cp_loss = student_loss({
                    "move": user_move,
                    "eval_before": analysis.get("eval_before"),
                    "eval_after": analysis.get("eval_after"),
                }) or 0

                # ─── ONE GRADE ─────
                # This block used to carry its own cp bands (300/120/60),
                # rating-blind, while the live decision graded the same move
                # by the student's rating band. That is how the tester's end
                # screen read "3 Blunders, 0 Mistakes" over a game whose card
                # had called 19.Qg8+ a mistake (report_2026-12-14, item c):
                # two graders, one game.
                #
                # quality_for_loss and not _classify_move_quality: that one
                # wants evals from White's side and flips them by user_color,
                # while the evals in `analysis` are already from the student's
                # side (that is what student_loss above reads), so a Black
                # student's game would be flipped twice. Both go through the
                # same bands.
                from services.realtime_coaching_feedback import quality_for_loss
                bg_quality = quality_for_loss(bg_cp_loss, int(user_rating or 1200))

                bg_layer = "silent"
                bg_text = None
                bg_category = None

                if bg_quality in ("blunder", "mistake"):
                    bg_layer = "critical_interrupt"
                    _bg_detail = _get_move_detail(
                        chess.Board(fen_before) if fen_before else None,
                        chess.Board(fen_after_user) if fen_after_user else None,
                        user_color, bg_cp_loss)
                    bg_text = f"This move loses ground. {_bg_detail}".strip()
                    bg_category = "critical_tactic"
                elif bg_quality == "inaccuracy":
                    bg_layer = "advisory"
                    bg_text = "There was something more accurate here."
                    bg_category = "plan_guidance"

                fallback_decision = {
                    "move_index": move_idx,
                    "move_quality": bg_quality,
                    "cp_loss": bg_cp_loss,
                    "layer": bg_layer,
                    "category": bg_category,
                    "text": bg_text,
                    "eval_valid": True,
                    "elapsed_ms": 0,
                    "source": "background_fallback",
                }
                await db.coach_sessions.update_one(
                    {"session_id": session_id},
                    {"$push": {"coaching_decisions": fallback_decision}}
                )
        except Exception as e:
            logger.warning(f"Fallback decision failed: {e}")

            # === OPENING TEACHING: Advance teaching index if correct move played ===
            if session_doc.get("opening_teaching_active"):
                teaching_moves = session_doc.get("opening_teaching_moves", [])
                teaching_index = session_doc.get("opening_teaching_index", 0)
                
                if teaching_index < len(teaching_moves):
                    expected_move = teaching_moves[teaching_index]
                    # Check if user played the expected opening move
                    if user_move.lower().replace("+", "").replace("#", "") == expected_move.lower().replace("+", "").replace("#", ""):
                        # Correct move! Advance the teaching index by 2 (user move + upcoming coach move)
                        new_index = teaching_index + 2
                        
                        if new_index >= len(teaching_moves):
                            # Opening identifying sequence complete
                            # But DON'T say "completed" if we have deep variations to teach
                            opening_obj = None
                            try:
                                from coach_engine.opening_plans import get_opening_by_moves
                                session_d = await db.coach_sessions.find_one({"session_id": session_id})
                                mh = session_d.get("move_history", []) if session_d else []
                                all_m = [m.get("move", "") for m in mh if m.get("move")]
                                opening_obj = get_opening_by_moves(all_m)
                            except Exception:
                                pass
                            
                            has_deep_variations = opening_obj and getattr(opening_obj, 'variations', None)
                            
                            await db.coach_sessions.update_one(
                                {"session_id": session_id},
                                {"$set": {
                                    "opening_teaching_active": False,
                                    "opening_teaching_complete": True,
                                    "opening_teaching_index": new_index
                                }}
                            )
                            
                            # Only show completion if no deep variations exist
                            if not has_deep_variations:
                                await db.coach_messages.insert_one({
                                    "session_id": session_id,
                                    "type": "coach",
                                    "message": f"Excellent! You've completed the opening! Now let's play freely. Remember the key ideas we learned!",
                                    "trigger": "opening_complete",
                                    "created_at": datetime.now(timezone.utc),
                                    "read": False
                                })
                        else:
                            await db.coach_sessions.update_one(
                                {"session_id": session_id},
                                {"$set": {"opening_teaching_index": new_index}}
                            )
        
        # ═══════════════════════════════════════════════════════════
        # Phase 1.1 — Live V5 teaching wedge (Mohit signoff 2026-05-18)
        # ═══════════════════════════════════════════════════════════
        # Behind feature flag pwc_v5_teaching. Surfaces V5 caption-
        # pipeline named-pattern teaching (RULE_OF_SQUARE, OPPOSITION,
        # pin/skewer, hanging-piece perspective, fork, free-piece eval
        # gate — every fix from this session) as a separate
        # v5_teaching coach_message alongside the existing realtime
        # message path. Deterministic draft only here; async polish
        # is Phase 1.4. State-keyed session suppression via Phase 0.5.
        try:
            from services.live_v5_teaching import (
                v5_teaching_decision_for_live_move,
                update_session_suppression,
                _glossary_for_principle,
            )
            from services.coaching_encounter_weights import (
                get_user_principle_weights,
                record_principle_fire,
                is_first_encounter,
            )
            _user_doc = await db.users.find_one({"user_id": session_doc.get("user_id")}) or {}
            _fired_pids: set = set(session_doc.get("v5_fired_principles") or [])
            _fired_sks: set = set()
            for _s in (session_doc.get("v5_fired_state_keys") or []):
                # state_keys stored as repr() strings of tuples-of-tuples
                # of plain strings/ints. eval-with-no-builtins is safe
                # for that subset; future hardening: replace with json
                # codec using a tuple-marker.
                try:
                    _fired_sks.add(tuple(eval(_s, {"__builtins__": {}})))  # noqa: S307
                except Exception:
                    pass

            # Phase 1.6 — necessity gate read. Decays each row forward to
            # NOW so the live decision sees fresh values. Best-effort: on
            # DB error, returns {} and the gate becomes a no-op (legacy
            # behavior — fire surfaces normally). [[surface-teaching-gold-
            # proactively]] does NOT apply here because we're avoiding
            # over-firing, not surfacing.
            _encounter_weights = await get_user_principle_weights(
                db, session_doc.get("user_id") or ""
            )

            _eval_before_cp = None
            _eval_after_cp = None
            try:
                # White's side, like the game review this layer comes from.
                _eval_before_cp, _eval_after_cp = white_centipawns(
                    {**analysis, "move": user_move}, user_color
                ) or (0, 0)
            except (TypeError, ValueError):
                pass

            # v100 A10-PWC wiring: build per-user-move eval list from
            # session move_history + current move. detect_trajectory walks
            # back LOOKBACK_USER_MOVES from current_move_number and checks
            # if all prior user moves' eval_before was <= -200cp.
            # Synthesise chess full_move_number from list index:
            # move_number = (idx // 2) + 1 (works for both colours
            # since move_history alternates user/opp from move 1).
            _user_evals: List[Dict[str, Any]] = []
            for _idx, _m in enumerate(session_doc.get("move_history") or []):
                # Whole centipawns: what reads this tells the two apart.
                _scores = white_centipawns(_m, user_color)
                if _scores is None:
                    continue  # skip opp moves (PWC only evals user moves)
                _eb, _ea = _scores
                _user_evals.append({
                    "move_number": (_idx // 2) + 1,
                    "eval_before": _eb,
                    "eval_after": _ea,
                })
            # Synthetic entry for the current move (not yet in move_history).
            _user_evals.append({
                "move_number": move_number,
                "eval_before": _eval_before_cp,
                "eval_after": _eval_after_cp,
            })

            _v5_block = v5_teaching_decision_for_live_move(
                fen_before=fen_before,
                played_san=user_move,
                best_move_san=analysis.get("best_move"),
                eval_before_cp=_eval_before_cp,
                eval_after_cp=_eval_after_cp,
                cp_loss=int(analysis.get("cp_loss", 0) or 0),
                pv_after_played=analysis.get("pv_after_played") or [],
                pv_after_best=analysis.get("pv_after_best") or [],
                move_history_san=[
                    m.get("move", "") for m in (session_doc.get("move_history") or [])
                    if m.get("move")
                ],
                full_move_number=move_number,
                mover_is_user=True,
                user_doc=_user_doc,
                session_doc=session_doc,
                session_fired_principles=_fired_pids,
                session_fired_state_keys=_fired_sks,
                encounter_weights=_encounter_weights,
                move_evaluations=_user_evals,
            )
            if _v5_block is not None:
                # Phase 1.2 — structured material-value gate. Build the
                # realtime tag from data we already have, check if V5
                # would duplicate. Suppress when so.
                try:
                    from services.live_v5_teaching import (
                        build_move_feedback_tag,
                        should_suppress_v5_for_tag,
                    )
                    # v100 step 9 — pass eval data so the V5 gate uses
                    # canonical practical_tier (stayed-winning silences
                    # V5 even when cp_loss is mid-tier). mover_is_white
                    # derives from the session's user_color.
                    _mover_is_white = (
                        (session_doc.get("user_color") or "white") == "white"
                    )
                    _rt_tag = build_move_feedback_tag(
                        played_san=user_move,
                        best_move_san=analysis.get("best_move"),
                        cp_loss=int(analysis.get("cp_loss", 0) or 0),
                        user_rating=user_rating,
                        eval_before_cp=_eval_before_cp,
                        eval_after_cp=_eval_after_cp,
                        mover_is_user=True,
                        mover_is_white=_mover_is_white,
                    )
                    _suppress, _reason = should_suppress_v5_for_tag(_rt_tag, _v5_block)
                    if _suppress:
                        logger.info(
                            f"[live_v5] gated session={session_id[:8]} "
                            f"move={move_number}.{user_move} reason={_reason}"
                        )
                        _v5_block = None
                except Exception:
                    logger.exception(f"[live_v5] gate evaluation failed; falling through")

            if _v5_block is not None:
                update_session_suppression(_fired_pids, _fired_sks, _v5_block)
                # v100 A5-PWC: persist trap-recognition state atomically
                # alongside fired_pids / fired_sks. Trap-state fields are
                # nullable so a session without a matched trap stays clean.
                _trap_mut = _v5_block.get("trap_state_mutation") or {}
                _set_update = {
                    "v5_fired_principles": list(_fired_pids),
                    "v5_fired_state_keys": [repr(sk) for sk in _fired_sks],
                }
                if "v5_active_trap" in _trap_mut:
                    _set_update["v5_active_trap"] = _trap_mut["v5_active_trap"]
                    _set_update["v5_active_trap_step_cursor"] = _trap_mut.get("v5_active_trap_step_cursor") or 0
                    _set_update["v5_active_trap_setup_completed_by_user"] = bool(
                        _trap_mut.get("v5_active_trap_setup_completed_by_user")
                    )
                await db.coach_sessions.update_one(
                    {"session_id": session_id},
                    {"$set": _set_update},
                )
                # Phase 1.6 — record the fire in the cross-session
                # encounter-weights collection. Best-effort, non-fatal.
                try:
                    _fire_pid = _v5_block.get("principle_id")
                    if _fire_pid and session_doc.get("user_id"):
                        await record_principle_fire(
                            db, session_doc["user_id"], _fire_pid
                        )
                except Exception:
                    logger.exception(
                        "[live_v5] record_principle_fire failed (non-fatal)"
                    )

                # Phase 2.2-2.4 — cross-game teaching recall.
                # If a principle fired and the user has a past gold
                # entry for it (within ELO band, time-control match,
                # recent enough), attach a recall_block. Session-level
                # suppression: don't surface the same recall game
                # twice; cap at 1 recall per session by default to
                # preserve the "rare and haunting" effect.
                _recall_block = None
                try:
                    _recall_pid = _v5_block.get("principle_id")
                    _session_user_id = session_doc.get("user_id")
                    _session_recall_pids = set(
                        session_doc.get("v5_recall_principles_surfaced") or []
                    )
                    _session_recall_count = int(
                        session_doc.get("v5_recall_count", 0) or 0
                    )
                    _recall_session_cap = int(
                        session_doc.get("v5_recall_session_cap", 1) or 1
                    )
                    if (
                        _recall_pid
                        and _session_user_id
                        and _recall_pid not in _session_recall_pids
                        and _session_recall_count < _recall_session_cap
                    ):
                        from services.teaching_recall import get_recall_for_principle
                        _recall_block = await get_recall_for_principle(
                            db,
                            user_id=_session_user_id,
                            principle_id=_recall_pid,
                            current_game_id=session_id,
                            current_rating=_user_doc.get("rating"),
                            current_time_control=session_doc.get("time_control"),
                        )
                except Exception:
                    logger.exception("[live_v5.recall] lookup failed (non-fatal)")
                    _recall_block = None

                # Phase 800-1400 vocab — first-encounter glossary prefix.
                # Sub-1400 players don't know "pin"/"skewer"/etc. as
                # vocab. On FIRST principle fire for this user, prepend a
                # one-line definition. After acknowledgment (any later
                # encounter), drop it. Best-effort; failure is silent.
                _glossary_prefix = None
                try:
                    _glossary_pid = _v5_block.get("principle_id")
                    _glossary_text = _glossary_for_principle(
                        _glossary_pid, _user_doc.get("rating")
                    )
                    if _glossary_text and session_doc.get("user_id"):
                        if await is_first_encounter(
                            db, session_doc["user_id"], _glossary_pid
                        ):
                            _glossary_prefix = _glossary_text
                except Exception:
                    logger.exception("[live_v5.glossary] lookup failed (non-fatal)")
                    _glossary_prefix = None

                # Path C EXPAND (2026-06-05): concept_key tagging.
                # principle_id carries the central-pipeline concept
                # (TAC_*, OP_*, MID_*, END_*, DEF_*, STR_*). Surface it
                # as concept_key so the skill gate + downstream
                # consumers don't have to know the principle_id alias.
                _concept_key_for_msg = _v5_block.get("principle_id")

                # PWC Mastery Gate — check user mastery before emitting.
                # Default-off behind PWC_SKILL_GATE_ENABLED; pure no-op
                # when the flag is false. When the user has mastered
                # this concept, drop the message entirely. When slipping,
                # replace with a brief reminder per family.
                _gate_decision = "show"
                _gate_state = "unseen"
                _downgrade_text = ""
                try:
                    from services.pwc_skill_gate import (
                        is_enabled as _gate_is_enabled,
                        get_concept_mastery_state,
                        gate_decision_for_concept,
                        GATE_SUPPRESS,
                        GATE_DOWNGRADE,
                        log_gate_event,
                    )
                    if _gate_is_enabled() and session_doc.get("user_id") and _concept_key_for_msg:
                        _gate_state = await get_concept_mastery_state(
                            db,
                            user_id=session_doc["user_id"],
                            concept_id=_concept_key_for_msg,
                        )
                        _decision_dict = gate_decision_for_concept(
                            _gate_state, _concept_key_for_msg,
                        )
                        _gate_decision = _decision_dict["decision"]
                        _downgrade_text = _decision_dict["downgrade_text"]
                        await log_gate_event(
                            db,
                            user_id=session_doc["user_id"],
                            session_id=session_id,
                            concept_id=_concept_key_for_msg,
                            state=_gate_state,
                            decision=_gate_decision,
                            move_number=move_number,
                        )
                        if _gate_decision == GATE_SUPPRESS:
                            logger.info(
                                f"[pwc_gate] SUPPRESS user={session_doc['user_id'][:8]} "
                                f"concept={_concept_key_for_msg} move={move_number}"
                            )
                except Exception as _gate_err:
                    logger.debug(f"[pwc_gate] check failed (non-fatal): {_gate_err}")
                    _gate_decision = "show"

                # If the gate said SUPPRESS, skip the insert entirely.
                if _gate_decision == "suppress":
                    # Skip every downstream side-effect that would
                    # surface a coaching message — but keep state
                    # updates (recall_pids, glossary, etc.) untouched.
                    pass
                else:
                    _msg_text = _v5_block["deterministic_draft"]
                    if _gate_decision == "downgrade" and _downgrade_text:
                        _msg_text = _downgrade_text

                    _insert_doc = {
                        "session_id": session_id,
                        "type": "v5_teaching",
                        "move_number": move_number,
                        "move_san": user_move,
                        "anchor_name": _v5_block["anchor_name"],
                        "anchor_detail": _v5_block["anchor_detail"],
                        "message": _msg_text,
                        "principle_id": _v5_block.get("principle_id"),
                        "concept_key": _concept_key_for_msg,
                        "shape_pattern_id": _v5_block.get("shape_pattern_id"),
                        "polish_status": _v5_block.get("polish_status", "draft"),
                        "is_coach_move_teaching": _v5_block.get("is_coach_move_teaching", False),
                        "protected_entities": _v5_block.get("protected_entities") or [],
                        "gate_state": _gate_state,
                        "gate_decision": _gate_decision,
                        "created_at": datetime.now(timezone.utc),
                        "read": False,
                    }
                    if _recall_block is not None:
                        _insert_doc["recall_block"] = _recall_block
                    if _glossary_prefix:
                        _insert_doc["glossary_prefix"] = _glossary_prefix
                    _insert_result = await db.coach_messages.insert_one(_insert_doc)

                # Persist the recall-suppression state so the next
                # move's lookup sees it.
                if _recall_block is not None:
                    try:
                        _new_recall_pids = list(_session_recall_pids | {_v5_block.get("principle_id")})
                        await db.coach_sessions.update_one(
                            {"session_id": session_id},
                            {"$set": {
                                "v5_recall_principles_surfaced": _new_recall_pids,
                                "v5_recall_count": _session_recall_count + 1,
                            }},
                        )
                    except Exception:
                        logger.exception("[live_v5.recall] suppression persist failed (non-fatal)")
                logger.info(
                    f"[live_v5] session={session_id[:8]} move={move_number} "
                    f"anchor={_v5_block['anchor_name']!r} "
                    f"principle={_v5_block.get('principle_id')!r} "
                    f"recall={bool(_recall_block)}"
                )

                # Phase 1.4 LLM polish task REMOVED 2026-05-27 (Mohit:
                # "no LLM in coaching"). This was the last live LLM path
                # in PWC — an async task that rewrote the V5 teaching
                # block via llm_caption_generator. The deterministic V5
                # draft (build_move_teaching_decision output) is the
                # ground truth and the only text shown now. Per
                # [[one-source-of-truth-for-coaching]]; proven clean by
                # scripts/coaching_census.py.
        except Exception:
            # V5 teaching is additive — never fail the move response.
            logger.exception(f"[live_v5] error surfacing teaching for session={session_id}")

        # ═══════════════════════════════════════════════════════════
        # 800-1400 habit-prompt cadence (locked 2026-05-19).
        # ═══════════════════════════════════════════════════════════
        # Fires every 5th USER move for sub-1400 players. Different
        # message type ("habit_prompt") so frontend can style it as a
        # process-reminder, not a tactical alert. Decoupled from the V5
        # caption pipeline because this is a CADENCE behavior, not a
        # per-move event detector. Best-effort; failure is silent.
        try:
            _hp_user_doc = await db.users.find_one(
                {"user_id": session_doc.get("user_id")}
            ) or {}
            _hp_rating = _hp_user_doc.get("rating")
            # DISABLED 2026-06-26 (Coach Conductor LAW 1: state, never ask). These
            # blind-timer process reminders ("what is your opponent threatening?")
            # are generic quizzes/nags; the per-move conductor replaces them with
            # position-specific statements. docs/pwc_coach_conductor_scope.md.
            if False and (_hp_rating is None or _hp_rating < 1400) and move_number and move_number % 5 == 0:
                # CAP: at most ONE habit prompt per game (founder feedback 2026-06-09 —
                # firing every 5 moves was relentless generic spam, ~8 repeated prompts a game;
                # a coach should not nag on a blind timer). Fires once, then stays quiet for the
                # rest of the game. (Position-specific coaching is the real fix; this kills the spam.)
                _hp_existing = await db.coach_messages.find_one({
                    "session_id": session_id,
                    "type": "habit_prompt",
                })
                if not _hp_existing:
                    _HABIT_PROMPTS = [
                        "Pause — what is your opponent threatening right now?",
                        "Quick check — any of your pieces hanging with no defender?",
                        "Before moving — count attackers and defenders on every piece you might touch.",
                        "Look at every check, capture, and threat — for both sides — before you commit.",
                    ]
                    _prompt_text = _HABIT_PROMPTS[(move_number // 5) % len(_HABIT_PROMPTS)]
                    await db.coach_messages.insert_one({
                        "session_id": session_id,
                        "type": "habit_prompt",
                        "move_number": move_number,
                        "message": _prompt_text,
                        "created_at": datetime.now(timezone.utc),
                        "read": False,
                    })
                    logger.info(
                        f"[habit-prompt] session={session_id[:8]} move={move_number} "
                        f"rating={_hp_rating} prompt={_prompt_text!r}"
                    )
        except Exception:
            logger.exception("[habit-prompt] failed (non-fatal)")

        # ═══════════════════════════════════════════════════════════
        # Phase-3 Component 3 — Light opening announcement during PWC
        # ═══════════════════════════════════════════════════════════
        # Once-per-session, around move 4-6: announce the opening the
        # user is in. Light context only — NOT a YouTube-IM lecture.
        # Also surfaces ONE critical-moment alert when a known trap
        # setup is on the board (also once per trap per session).
        try:
            from services.opening_lookup import (
                match_opening_for_mover,
                match_sub_variation,
            )
            from services.trap_library import get_all_traps

            _opening_session = await db.coach_sessions.find_one(
                {"session_id": session_id},
                {"_id": 0, "opening_announced": 1, "trap_alerts_shown": 1,
                 "move_history": 1, "user_color": 1},
            ) or {}

            _move_history = _opening_session.get("move_history") or []
            _played_san_list = [m.get("move", "") for m in _move_history if m.get("move")]
            _po_color = (_opening_session.get("user_color") or "white").lower()

            # Opening announcement (move 4-6 window, only once)
            if (
                not _opening_session.get("opening_announced")
                and 4 <= (move_number or 0) <= 6
                and _played_san_list
            ):
                _opening_match = match_opening_for_mover(_played_san_list, _po_color)
                _sub_match = match_sub_variation(_played_san_list)

                def _clean_open_name(n):
                    # Make authored tree names read naturally in a spoken
                    # announcement: "Alapin — Main" -> "Alapin"; "Bowdler Attack
                    # (2.Bc4)" -> "Bowdler Attack"; "Caro-Kann — Advance
                    # Variation" -> "Caro-Kann, Advance Variation".
                    if not n:
                        return None
                    for _suf in (" — Main", " — main"):
                        if n.endswith(_suf):
                            n = n[: -len(_suf)]
                    if n.endswith(")") and "(" in n:
                        n = n[: n.rindex("(")].rstrip()
                    n = n.replace(" — ", ", ")  # em-dash -> natural apposition
                    return n.strip().strip(",").strip() or None

                # Prefer the specific sub-line (Alapin, Caro-Kann Advance, …):
                # it teaches more than the family, and the setup_order family
                # lookup misses anti-lines outright (the learner's moves deviate
                # from the rigid main-line setup), so the standalone
                # sub-variation walk is also what lets those games get announced
                # at all.
                _open_name = (
                    _clean_open_name(_sub_match.get("name") if _sub_match else None)
                    or (_opening_match.get("name") if _opening_match else None)
                )

                # A sub-variation label is only a NAME inside the curriculum
                # tree; it is not necessarily something a player would recognise
                # as an opening. On 2026-09-10 a French Defence game announced
                # "You're in the Knight First" -- a generic node label from
                # opening_curriculum.json -- while the same session held
                # opening_to_teach=italian_game_black and
                # detected_opening=french_defense. Three identities, one game.
                #
                # The canonical per-move recognizer
                # (decryption_voice.opening_book) is the authority on what is
                # actually on the board. Announce the sub-line only when it
                # agrees with that identity; otherwise fall back to the family
                # name, and say nothing rather than something contradictory.
                try:
                    from services.decryption_voice.opening_book import (
                        recognize_opening_from_history,
                    )
                    _canonical = recognize_opening_from_history(_played_san_list) or {}
                    _canonical_id = str(_canonical.get("name") or "")
                except Exception:
                    _canonical_id = ""

                if _open_name and _canonical_id:
                    # "defense" is shared by half the opening table, so a bare
                    # token overlap accepted "Sicilian Defense" for a French
                    # game. Drop the words that carry no identity.
                    _GENERIC_OPENING_WORDS = {
                        "defense", "defence", "game", "opening", "variation",
                        "attack", "system", "line", "main", "gambit", "accepted",
                        "declined", "classical", "modern", "closed", "open",
                    }

                    def _tokens(value: str) -> set:
                        return {
                            t for t in str(value).lower()
                            .replace("-", " ").replace("_", " ").replace(",", " ")
                            .split()
                            if len(t) > 3 and t not in _GENERIC_OPENING_WORDS
                        }

                    _family_name = (
                        _opening_match.get("name") if _opening_match else ""
                    ) or ""
                    if not (_tokens(_open_name) & _tokens(_canonical_id)):
                        # The sub-line disagrees with the board. Try the family.
                        if _tokens(_family_name) & _tokens(_canonical_id):
                            _open_name = _family_name
                        else:
                            logger.info(
                                "[opening] suppressing announcement %r: it does "
                                "not match the recognised opening %r",
                                _open_name, _canonical_id,
                            )
                            _open_name = None

                if _open_name:
                    await db.coach_messages.insert_one({
                        "session_id": session_id,
                        "type": "opening_announcement",
                        "move_number": move_number,
                        "opening_name": _open_name,
                        "message": (
                            # Voice 2026-05-19 per Agent-1 audit: dropped
                            # "Keep developing pieces and watch the centre"
                            # (double instruction + chatty). Concrete + brief.
                            f"You're in the {_open_name}. Finish development and contest the centre."
                        ),
                        "created_at": datetime.now(timezone.utc),
                        "read": False,
                    })
                    await db.coach_sessions.update_one(
                        {"session_id": session_id},
                        {"$set": {"opening_announced": True,
                                  "opening_announced_as": _open_name}},
                    )
                    logger.info(
                        f"[opening-announcement] session={session_id[:8]} "
                        f"move={move_number} opening={_open_name!r}"
                    )

            # Trap critical-moment alert (once per trap per session)
            _trap_shown = set(_opening_session.get("trap_alerts_shown") or [])
            if len(_trap_shown) < 1:  # cap at 1 trap alert per session for "rare and haunting"
                _traps = get_all_traps()
                for _opening_key, _trap_list in _traps.items():
                    if len(_trap_shown) >= 1:
                        break
                    for _trap in _trap_list:
                        _setup = _trap.get("setup_moves") or []
                        if not _setup or len(_setup) > len(_played_san_list):
                            continue
                        # Match: setup_moves must be exact prefix of played_san
                        if _played_san_list[:len(_setup)] != _setup:
                            continue
                        _trap_name = _trap.get("name", "Unknown")
                        if _trap_name in _trap_shown:
                            continue
                        # Found a trap setup just reached. Surface neutrally.
                        await db.coach_messages.insert_one({
                            "session_id": session_id,
                            "type": "opening_critical_moment",
                            "move_number": move_number,
                            "trap_name": _trap_name,
                            "opening_key": _opening_key,
                            "message": (
                                # Voice 2026-05-19 per Agent-1 audit: dropped
                                # "Heads up" / "Look both ways" filler.
                                # Concrete + neutral.
                                f"This is the setup for the {_trap_name}. "
                                f"Know your next move before playing."
                            ),
                            "created_at": datetime.now(timezone.utc),
                            "read": False,
                        })
                        _trap_shown.add(_trap_name)
                        await db.coach_sessions.update_one(
                            {"session_id": session_id},
                            {"$set": {"trap_alerts_shown": list(_trap_shown)}},
                        )
                        logger.info(
                            f"[opening-critical] session={session_id[:8]} "
                            f"move={move_number} trap={_trap_name!r}"
                        )
                        break
        except Exception:
            logger.exception("[opening-announcement/critical] failed (non-fatal)")

        # ═══════════════════════════════════════════════════════════
        # NEW: Message Decision Engine (Step 2.5)
        # Replaces ALL old emitters when enabled.
        # ═══════════════════════════════════════════════════════════
        # The new evaluate-pending endpoint handles all coaching decisions.
        # Skip ALL coaching message emission in this background task.
        engine_handled = True
        try:
            from services.message_decision_engine import ENABLE_DECISION_ENGINE
            engine_handled = ENABLE_DECISION_ENGINE
        except ImportError:
            engine_handled = False

        # ═══════════════════════════════════════════════════════════
        # LEGACY COACHING (skipped when engine handles the move)
        # ═══════════════════════════════════════════════════════════

        # Step 3: MOVE-BY-MOVE COACHING for opening phase
        # During opening, ALWAYS generate a commentary message (not trigger-dependent)
        opening_commentary_sent = False
        if not engine_handled and move_number <= 15:
            try:
                if not await _is_current_revision():
                    logger.info(f"Skipping stale opening commentary for session {session_id}")
                    return
                from services.move_by_move_coach import generate_move_commentary
                from coach_engine.opening_plans import build_opening_coaching_context
                
                session_doc = await db.coach_sessions.find_one({"session_id": session_id})
                move_history = session_doc.get("move_history", []) if session_doc else []
                all_moves_san = [m.get("move", "") for m in move_history if m.get("move")]
                
                opening_plan = build_opening_coaching_context(all_moves_san)
                
                commentary = generate_move_commentary(
                    fen_before=fen_before,
                    fen_after=fen_after_user,
                    move_san=user_move,
                    move_by="user",
                    all_moves=all_moves_san,
                    user_color=user_color,
                    user_rating=user_rating,
                    opening_plan=opening_plan,
                    eval_before=analysis.get("eval_before", 0),
                    eval_after=analysis.get("eval_after", 0),
                    is_best_move=analysis.get("is_best_move", True),
                    best_move_san=analysis.get("best_move", ""),
                )
                
                if commentary.message:
                    msg_doc = {
                        "session_id": session_id,
                        "type": "coach",
                        "message": commentary.message,
                        "trigger": "opening_teaching",
                        "move": user_move,
                        "move_number": move_number,
                        "created_at": datetime.now(timezone.utc),
                        "read": False,
                        "move_quality": commentary.move_quality,
                        "teaching_type": commentary.teaching_type,
                    }
                    if commentary.question:
                        msg_doc["question"] = {"prompt": commentary.question}
                    if commentary.trap_warning:
                        msg_doc["trap_warning"] = commentary.trap_warning
                    if commentary.next_hint:
                        msg_doc["next_hint"] = commentary.next_hint
                    if commentary.pattern_note:
                        msg_doc["pattern_note"] = commentary.pattern_note
                    
                    await db.coach_messages.insert_one(msg_doc)
                    opening_commentary_sent = True
            except Exception as e:
                logger.warning(f"Move-by-move coaching failed: {e}")
        
        # Step 4: Generate and store message if triggered (skip if opening commentary already sent)
        if not engine_handled and trigger.should_speak and not opening_commentary_sent:
            if not await _is_current_revision():
                logger.info(f"Skipping stale triggered coaching for session {session_id}")
                return
            # First, try to get wisdom-based explanation
            from coach_play.teaching_integration import enhance_coaching_message
            
            wisdom_enhanced = None
            try:
                # Get session to find user_id
                session_doc = await db.coach_sessions.find_one({"session_id": session_id})
                user_id = session_doc.get("user_id", "unknown") if session_doc else "unknown"
                
                # Parse user move to UCI
                import chess
                board = chess.Board(fen_before)
                chess_move = board.parse_san(user_move)
                
                wisdom_enhanced = enhance_coaching_message(
                    fen=fen_before,
                    user_move_uci=chess_move.uci(),
                    user_color=user_color,
                    eval_before=analysis["eval_before"],
                    eval_after=analysis["eval_after"],
                    best_move_uci=analysis.get("best_move_uci", ""),
                    best_move_eval=analysis.get("best_move_eval", analysis["eval_before"]),
                    move_number=move_number,
                    user_id=user_id,
                    user_rating=user_rating,
                )
            except Exception as e:
                logger.warning(f"Wisdom enhancement failed: {e}")
            
            # Use wisdom-based message if available, otherwise fall back to LLM
            if wisdom_enhanced and wisdom_enhanced.get("rule_id"):
                # Wisdom-based coaching message
                coach_message = wisdom_enhanced.get("chat_message", "")
                rule_id = wisdom_enhanced.get("rule_id")
                memorable_rule = wisdom_enhanced.get("memorable_rule", "")
                highlights = wisdom_enhanced.get("highlights", {})
                question = wisdom_enhanced.get("question")
                teaching_level = wisdom_enhanced.get("level", "teach")
                
                await db.coach_messages.insert_one({
                    "session_id": session_id,
                    "type": "coach",
                    "message": coach_message,
                    "trigger": trigger.trigger_type.value,
                    "move": user_move,
                    "move_number": move_number,
                    "created_at": datetime.now(timezone.utc),
                    "read": False,
                    # Wisdom-based enhancements
                    "rule_id": rule_id,
                    "memorable_rule": memorable_rule,
                    "highlights": highlights,
                    "question": question,
                    "teaching_level": teaching_level,
                    "is_wisdom_based": True,
                })
            else:
                # Use SOCRATIC ENGINE for human-like coaching
                # Never give the answer first - guide them to discover
                from services.human_coach_service import get_socratic_response
                
                eval_before = analysis.get("eval_before", 0)
                eval_after = analysis.get("eval_after", 0)
                best_move = analysis.get("best_move", "")
                delta = int((eval_after - eval_before) * 100)
                
                # Determine position type for Socratic engine
                if abs(delta) >= 200:
                    pass
                elif abs(delta) >= 100:
                    pass
                elif analysis.get("missed_tactic"):
                    pass
                else:
                    pass
                
                # Get Socratic response with emotional adaptation
                try:
                    # Get session for emotional context
                    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
                    
                    # Build emotional context from session
                    emotional_context = None
                    if session_doc:
                        move_history = session_doc.get("move_history", [])
                        blunders_count = sum(1 for m in move_history if m.get("classification") == "BLUNDER")
                        emotional_context = {
                            "blunders_this_game": blunders_count
                        }
                    
                    socratic_response = await get_socratic_response(
                        db=db,
                        user_id=session_doc.get("user_id") if session_doc else "unknown",
                        user_rating=user_rating,
                        fen=fen_before,
                        move_played=user_move,
                        best_move=best_move,
                        eval_loss=abs(delta),
                        emotional_context=emotional_context
                    )
                    
                    coach_message = socratic_response.get("message", "")
                    
                    # Store Socratic dialogue context for continuing the conversation
                    dialogue_context = {
                        "dialogue_id": socratic_response.get("dialogue_id"),
                        "fen": fen_before,
                        "move_played": user_move,
                        "best_move": best_move,
                        "hints_given": 0
                    }
                    
                    await db.coach_messages.insert_one({
                        "session_id": session_id,
                        "type": "coach",
                        "message": coach_message,
                        "trigger": trigger.trigger_type.value,
                        "move": user_move,
                        "move_number": move_number,
                        "created_at": datetime.now(timezone.utc),
                        "read": False,
                        "is_socratic": True,
                        "socratic_dialogue": dialogue_context,
                        "emotional_state": socratic_response.get("emotional_state"),
                        "expects_response": socratic_response.get("expects_response", True),
                        "pattern_connection": socratic_response.get("pattern_connection"),
                        # MEMORY INSIGHTS - makes coach feel human
                        "memory_insight": socratic_response.get("memory_insight"),
                        "focus_note": socratic_response.get("focus_note"),
                        "games_together": socratic_response.get("games_together", 0),
                    })
                    
                except Exception as e:
                    logger.warning(f"Socratic engine failed, using fallback: {e}")
                    # Fallback to simple Socratic-style message
                    if abs(delta) >= 200:
                        coach_message = f"Interesting choice with {user_move}. What were you trying to achieve?"
                    elif abs(delta) >= 100:
                        coach_message = f"Let me ask about {user_move} - what was your thinking there?"
                    else:
                        coach_message = f"Good thinking with {user_move}! What's your plan from here?"
                    
                    await db.coach_messages.insert_one({
                        "session_id": session_id,
                        "type": "coach",
                        "message": coach_message,
                        "trigger": trigger.trigger_type.value,
                        "move": user_move,
                        "move_number": move_number,
                        "created_at": datetime.now(timezone.utc),
                        "read": False,
                        "is_wisdom_based": False,
                        "is_factual_fallback": True,
                    })
        
        # Step 3.5: Proactive teaching for GOOD moves and consequence detection
        # Even if trigger didn't fire, we can praise good moves or warn about consequences
        if not engine_handled and not trigger.should_speak:
            try:
                if not await _is_current_revision():
                    logger.info(f"Skipping stale proactive teaching for session {session_id}")
                    return
                from coach_engine.question_system import (
                    generate_move_praise_question,
                    detect_long_term_consequences
                )
                import chess
                
                board = chess.Board(fen_after_user)
                
                # Check if it was a best/candidate move - praise it!
                if analysis.get("is_best_move") and move_number >= 4:
                    question = generate_move_praise_question(user_move, is_best=True)
                    await db.coach_messages.insert_one({
                        "session_id": session_id,
                        "type": "coach",
                        "message": question.text,
                        "trigger": "praise",
                        "move": user_move,
                        "move_number": move_number,
                        "created_at": datetime.now(timezone.utc),
                        "read": False,
                        "is_praise": True,
                        "question": question.to_dict() if question.options else None,
                    })
                
                # Check for long-term consequences (pawn structure, castling rights)
                elif move_number >= 6:
                    board_before = chess.Board(fen_before)
                    chess_move = board_before.parse_san(user_move)
                    board_before.push(chess_move)
                    
                    user_chess_color = chess.WHITE if user_color == "white" else chess.BLACK
                    consequence = detect_long_term_consequences(
                        board_before, user_chess_color, chess_move
                    )
                    
                    if consequence:
                        await db.coach_messages.insert_one({
                            "session_id": session_id,
                            "type": "coach",
                            "message": consequence,
                            "trigger": "consequence",
                            "move": user_move,
                            "move_number": move_number,
                            "created_at": datetime.now(timezone.utc),
                            "read": False,
                            "is_consequence_warning": True,
                        })
            except Exception as e:
                logger.warning(f"Proactive teaching failed: {e}")
        
        # Step 4: Make coach's responding move (if game not over)
        if not game_over:
            if not await _is_current_revision():
                logger.info(f"Skipping stale coach reply for session {session_id}")
                return
            session_doc = await db.coach_sessions.find_one({"session_id": session_id})
            if session_doc:
                board = chess.Board(fen_after_user)
                
                # === NEW: Check for opening and offer interactive teaching ===
                move_history = session_doc.get("move_history", [])
                user_id = session_doc.get("user_id", "unknown")

                # Persist the detected opening so the NAME + TRAPS + postgame work in
                # NORMAL free play — not only when a teaching lesson is accepted (the
                # old detected_opening write lived in start_opening_lesson). Uses the
                # working curriculum detector over the WHOLE curriculum (every opening),
                # idempotent + best-effort. Unlocks trap detection (gated on
                # detected_opening) + the opening name. (Mohit 2026-06-09: Italian game
                # surfaced no name/traps because detected_opening was never set.)
                if not session_doc.get("detected_opening"):
                    try:
                        _msan = [
                            (mv.get("san") or mv.get("move") or "")
                            for mv in move_history if isinstance(mv, dict)
                        ]
                        _msan = [m for m in _msan if m]
                        if len(_msan) >= 3:
                            _ok, _depth = _detect_opening_from_moves(_msan, user_color)
                            # Confidence gate: only treat it as opening X if the user
                            # actually played INTO it (matched past their 2nd move,
                            # depth >= 3). A shallow match means they transposed out
                            # (1.c4 then 2.e4 = depth 2) — don't label/teach the wrong
                            # opening. (Mohit 2026-06-09.)
                            if _ok and _depth >= 3:
                                await db.coach_sessions.update_one(
                                    {"session_id": session_id},
                                    {"$set": {
                                        "detected_opening": _ok,
                                        "teaching_opening": session_doc.get("teaching_opening") or _ok,
                                    }},
                                )
                                session_doc["detected_opening"] = _ok
                                logger.info(f"[opening] persisted detected_opening={_ok} for {session_id}")
                    except Exception as e:
                        logger.warning(f"[opening] persist failed for {session_id}: {e}")

                # Only check in opening phase (first 12 moves per side)
                if len(move_history) <= 24 and not session_doc.get("opening_offer_shown"):
                    try:
                        from services.opening_teaching_integration import check_opening_and_offer_teaching
                        
                        opening_offer = await check_opening_and_offer_teaching(
                            db=db,
                            session_id=session_id,
                            move_history=move_history,
                            user_color=user_color,
                            user_id=user_id
                        )
                        
                        if opening_offer:
                            # Fit-check: suppress the teaching offer when this
                            # opening is in the user's "avoid" list. Don't push
                            # users to grind theory in openings their pattern
                            # profile says they're not ready for.
                            from services.opening_fit import opening_in_avoid_list
                            should_skip = await opening_in_avoid_list(
                                db, user_id, opening_offer.get("opening_key")
                            )
                            if should_skip:
                                logger.info(
                                    f"Suppressed teaching offer for "
                                    f"{opening_offer['opening_name']} — poor fit "
                                    f"for user {user_id}"
                                )
                                # Mark as shown so we don't re-evaluate every move
                                # within this session.
                                await db.coach_sessions.update_one(
                                    {"session_id": session_id},
                                    {"$set": {"opening_offer_shown": True}},
                                )
                            else:
                                await db.coach_messages.insert_one({
                                    "session_id": session_id,
                                    "type": "opening_teaching_offer",
                                    "message": opening_offer["message"],
                                    "trigger": "opening_detected",
                                    "opening_name": opening_offer["opening_name"],
                                    "opening_key": opening_offer["opening_key"],
                                    "options": opening_offer["options"],
                                    "trap_name": opening_offer.get("trap_name"),
                                    "created_at": datetime.now(timezone.utc),
                                    "read": False,
                                })
                                logger.info(f"Opening detected: {opening_offer['opening_name']} - offered teaching")
                    except Exception as e:
                        logger.warning(f"Opening detection failed: {e}")
                
                # === ENDGAME DETECTION ===
                # Check if we've entered an endgame and offer teaching
                if len(move_history) > 24 and not session_doc.get("endgame_offer_shown"):
                    try:
                        from services.endgame_teaching import check_endgame_and_offer_teaching
                        
                        endgame_offer = await check_endgame_and_offer_teaching(
                            db=db,
                            session_id=session_id,
                            current_fen=fen_after_user,
                            user_id=user_id,
                            user_color=user_color
                        )
                        
                        if endgame_offer:
                            await db.coach_messages.insert_one({
                                "session_id": session_id,
                                "type": "endgame_teaching_offer",
                                "message": endgame_offer["message"],
                                "trigger": "endgame_detected",
                                "endgame_type": endgame_offer["endgame_type"],
                                "lesson_name": endgame_offer["lesson_name"],
                                "key_concepts": endgame_offer["key_concepts"],
                                "options": endgame_offer["options"],
                                "created_at": datetime.now(timezone.utc),
                                "read": False,
                            })
                            logger.info(f"Endgame detected: {endgame_offer['lesson_name']} - offered teaching")
                    except Exception as e:
                        logger.warning(f"Endgame detection failed: {e}")
                
                # Get student weaknesses from their profile (if available)
                student_weaknesses = session_doc.get("student_weaknesses", [])
                teaching_focus = session_doc.get("teaching_focus", None)

                # Get move history for opening guidance
                move_history = session_doc.get("move_history", [])
                move_history_san = [m.get("move") for m in move_history if m.get("move")]

                # Get user's color (coach plays opposite)
                user_color = session_doc.get("user_color", "white")

                # Learning loop: get violations from the user's PREVIOUS session
                last_game_violations = []
                try:
                    prev_session = await db.coach_sessions.find_one(
                        {"user_id": session_doc.get("user_id"), "session_id": {"$ne": session_id}},
                        {"fundamental_violations": 1},
                        sort=[("created_at", -1)],
                    )
                    if prev_session and prev_session.get("fundamental_violations"):
                        last_game_violations = list({
                            v.get("fundamental") for v in prev_session["fundamental_violations"]
                            if v.get("fundamental")
                        })
                except Exception:
                    pass  # Non-critical

                # Use Pedagogical Opponent with Teaching Move Selector v2
                from coach_play.coach_opponent import PedagogicalOpponent
                opponent = PedagogicalOpponent(
                    user_rating=user_rating,
                    teaching_mode="balanced",
                    student_weaknesses=student_weaknesses,
                    teaching_focus=teaching_focus,
                    move_history=move_history_san,
                    user_color=user_color,
                    last_game_violations=last_game_violations,
                )
                opponent.human_user_id = session_doc.get("user_id")  # scope 1c: human-move opponent when on
                opponent.opening_practice = session_doc.get("opening_practice")
                # If opening teaching is active, use the teaching moves
                coach_move = None
                if session_doc.get("opening_teaching_active"):
                    # Re-fetch session to get latest teaching_index (may have been updated)
                    _fresh_session = await db.coach_sessions.find_one(
                        {"session_id": session_id},
                        {"opening_teaching_moves": 1, "opening_teaching_index": 1, "opening_teaching_active": 1}
                    )
                    if _fresh_session and _fresh_session.get("opening_teaching_active"):
                        teaching_moves = _fresh_session.get("opening_teaching_moves", [])
                        teaching_index = _fresh_session.get("opening_teaching_index", 0)

                        # Find the coach's next move in the teaching line
                        # Verify the user has been following the line — if they deviated, stop teaching
                        current_ply = len(move_history)
                        coach_move_idx = current_ply

                        # Check: did user follow the line up to this point?
                        user_deviated = False
                        for i, entry in enumerate(move_history):
                            if i >= len(teaching_moves):
                                break
                            played = entry.get("move", "") if isinstance(entry, dict) else str(entry)
                            expected = teaching_moves[i]
                            if played.replace("+", "").replace("#", "").lower() != expected.replace("+", "").replace("#", "").lower():
                                user_deviated = True
                                logger.info(f"[COACH] User deviated at move {i}: played {played}, expected {expected}")
                                break

                        if user_deviated:
                            # Stop teaching — user went off-book
                            logger.info(f"[COACH] User deviated from opening line, switching to normal play")
                            await db.coach_sessions.update_one(
                                {"session_id": session_id},
                                {"$set": {"opening_teaching_active": False}}
                            )
                        elif coach_move_idx < len(teaching_moves):
                            expected_move = teaching_moves[coach_move_idx]
                            try:
                                board_check = chess.Board(fen_after_user)
                                board_check.parse_san(expected_move)
                                coach_move = expected_move
                                logger.info(f"[COACH] Teaching move: {expected_move} (index {coach_move_idx}/{len(teaching_moves)})")
                            except Exception:
                                logger.warning(f"[COACH] Teaching move '{expected_move}' illegal at index {coach_move_idx}, stopping teaching")
                                await db.coach_sessions.update_one(
                                    {"session_id": session_id},
                                    {"$set": {"opening_teaching_active": False}}
                                )

                if not coach_move:
                    coach_move = await opponent.get_move(fen_after_user)
                teaching_context = opponent.get_teaching_context()

                # If V2 selector created a teaching opportunity, set up consequence tracking
                # so we can tell the student "You found the pin!" or "You missed the skewer!"
                v2_pending_opportunity = None
                if teaching_context.get("created_opportunity"):
                    opp_details = teaching_context.get("opportunity_details", {})
                    v2_pending_opportunity = {
                        "type": teaching_context["created_opportunity"],
                        "expected_moves": [],  # V2 doesn't prescribe exact moves — any exploit counts
                        "target_squares": [],
                        "reason": opp_details.get("explanation", ""),
                        "skill_explanation": opp_details.get("skill_explanation", ""),
                        "eval_sacrifice": 0,
                        "created_at_move_index": len(session_doc.get("move_history", [])),
                        "hide_eval": False,  # V2 moves don't hide eval — they're teaching by position
                        "source": "v2_selector",
                    }

                # ── PREDICT-COACH-MOVE: defer the reveal at the SOURCE (the correct fix) ──────────
                # If a prediction should fire, DON'T apply the coach move now — store it pending and
                # RETURN, leaving the board at fen_after_user (the coach genuinely hasn't moved, so
                # nothing can leak). The frontend shows the panel; /predict-move/answer logs the guess,
                # then /trigger-coach-move applies THIS pending move. FAIL-OPEN: any error falls through
                # to the normal apply below, so PWC can never break. See predict_coach_move_scope.md.
                if (
                    coach_move
                    and session_doc.get("experience_version") != "unified_v1"
                ):
                    try:
                        import asyncio as _aio
                        import chess.engine as _ce
                        from services.predict_coach_move import should_fire, build_options, difficulty_for
                        from stockfish_service import STOCKFISH_PATH as _SF
                        _rating = session_doc.get("user_rating", 1200)

                        def _mpv(fen, n=5):
                            b = chess.Board(fen)
                            out = []

                            def _read(eng):
                                for info in eng.analyse(b, _ce.Limit(time=0.4), multipv=n):
                                    pv = info.get("pv")
                                    if pv:
                                        out.append((b.san(pv[0]), info["score"].pov(b.turn).score(mate_score=10000)))

                            # Borrow the warm engine. Spawning a fresh Stockfish costs a
                            # measured 0.683s on the prod box -- more than this 0.4s
                            # analysis itself -- and this runs on the coach's reply path.
                            # 2026-12-09.
                            try:
                                from services.engine_pool import warm_engine_scope
                                with warm_engine_scope(full_strength=True) as eng:
                                    _read(eng)
                                return out
                            except Exception:
                                out.clear()

                            # Pool unavailable or the engine died mid-analysis: fall back
                            # to a private process so prediction still works.
                            try:
                                with _ce.SimpleEngine.popen_uci(_SF) as eng:
                                    _read(eng)
                            except Exception:
                                pass
                            return out

                        # CHEAP PRE-GATE (no Stockfish): should_fire() can only return True when the
                        # per-game prediction cap is unspent AND there are enough legal moves. Both are
                        # free to check, so do it BEFORE paying the ~0.9s cold multipv spawn. Most moves
                        # past the opening have already hit the cap (2-3/game) — this is the single
                        # biggest per-move coach-latency win: those moves now spawn zero Stockfish here.
                        # 2026-06-25.
                        from services.predict_coach_move import PER_GAME_CAP as _PGC, band_of as _band, MIN_LEGAL as _MINLEG
                        _preds_so_far = session_doc.get("predictions_this_game", 0)
                        _n_legal = chess.Board(fen_after_user).legal_moves.count()
                        _mp = []
                        if _preds_so_far < _PGC[_band(_rating)] and _n_legal >= _MINLEG:
                            _mp = await _aio.to_thread(_mpv, fen_after_user, 5)
                        _rank = next((i + 1 for i, (s, _) in enumerate(_mp) if s == coach_move), None)
                        _gap = (_mp[0][1] - _mp[1][1]) if len(_mp) >= 2 else None  # best - 2nd (mover POV)
                        if _mp and should_fire(_rank, _gap, _n_legal,
                                               _preds_so_far, _rating):
                            _opts = build_options(_mp, coach_move, _rating)
                            if _opts and coach_move in _opts:
                                await db.coach_sessions.update_one(
                                    {"session_id": session_id},
                                    {"$set": {"pending_prediction": {
                                        "coach_move": coach_move, "fen_before": fen_after_user,
                                        "options": _opts, "difficulty": difficulty_for(_rating),
                                    }}},
                                )
                                logger.info(f"[predict] deferring coach move {coach_move} for a prediction")
                                return  # do NOT apply — board stays at fen_after_user; the panel asks, then /trigger reveals
                    except Exception as _pe:
                        logger.warning(f"[predict] defer setup failed (non-fatal, applying normally): {_pe}")

                if coach_move:
                    chess_move = board.parse_san(coach_move)
                    board.push(chess_move)
                    fen_after_coach = board.fen()
                    
                    # CRITICAL: Fetch FRESH move_history that includes evaluations we just stored
                    if not await _is_current_revision():
                        logger.info(f"Skipping stale coach move application for session {session_id}")
                        return
                    fresh_session = await db.coach_sessions.find_one({"session_id": session_id})
                    move_history = fresh_session.get("move_history", []) if fresh_session else []
                    move_history.append({
                        "move": coach_move,
                        "uci": chess_move.uci(),
                        "by": "coach",
                        "fen_before": fen_after_user,
                        "fen_after": fen_after_coach,
                        "timestamp": datetime.now(timezone.utc).isoformat(),
                        "teaching_goal": teaching_context.get("teaching_goal"),
                        "is_best_move": teaching_context.get("is_best_move", True),
                        # V2 teaching data
                        "teaching_intent": teaching_context.get("teaching_goal"),
                        "intent_reason": teaching_context.get("intent_reason"),
                        "why_instructive": teaching_context.get("why_instructive"),
                        "v2": teaching_context.get("v2", False),
                        # What the student should actually do about this move,
                        # from one search at the time it was played. The cards
                        # that tell a student to go and take something read it.
                        # Absent means nobody searched -- never "go ahead".
                        "student_best_reply": teaching_context.get("student_best_reply"),
                        "student_best_reply_uci": teaching_context.get("student_best_reply_uci"),
                    })
                    
                    # === COACH MOVE SNAPSHOT: Dump everything ===
                    try:
                        coach_snapshot = {
                            "ts": datetime.now(timezone.utc).isoformat(),
                            "move_number": board.fullmove_number,
                            "move": coach_move,
                            "by": "coach",
                            "fen_before": fen_after_user,
                            "fen_after": fen_after_coach,
                            # The entire teaching context — everything about why this move was chosen
                            "teaching_context": teaching_context,
                        }
                        await db.coach_sessions.update_one(
                            {"session_id": session_id},
                            {"$push": {"move_snapshots": coach_snapshot}}
                        )
                        logger.info(f"[SNAPSHOT] Coach {coach_move}: "
                                   f"intent={teaching_context.get('teaching_goal')} "
                                   f"rank={teaching_context.get('eval_rank')}")
                    except Exception as e:
                        logger.warning(f"Coach snapshot failed: {e}")

                    # Check if game over after coach move
                    coach_game_over = board.is_game_over()
                    coach_result = None
                    status = "active"
                    if coach_game_over:
                        status = "completed"
                        if board.is_checkmate():
                            coach_result = "loss"  # Coach checkmated user
                        else:
                            coach_result = "draw"
                    
                    # Get new evaluation
                    eval_score, mate_in = await opponent.get_evaluation(fen_after_coach)

                    # Seed the eval-bar cache with the eval we JUST computed so the /state
                    # poll that detects this coach move returns instantly instead of running
                    # the SAME get_evaluation again (that redundant Stockfish was contending
                    # with get_move on the thread pool → 2.7s /state in the HAR). 2026-06-25.
                    try:
                        from coach_play.coach_game_session import (
                            _EVAL_BAR_CACHE as _EBC, _EVAL_BAR_CACHE_MAX as _EBC_MAX,
                        )
                        if len(_EBC) >= _EBC_MAX:
                            for _k in list(_EBC.keys())[:100]:
                                _EBC.pop(_k, None)
                        _EBC[fen_after_coach] = (eval_score, mate_in)
                    except Exception:
                        pass

                    # === PUNISHMENT-PUZZLE ARMING ===
                    # If the coach just played an exploitable move, arm
                    # a guided puzzle: store observation/challenge/reveal
                    # in session.active_puzzle. The user's next move will
                    # be evaluated against the expected refutation.
                    # Confidence-gated — fires only when stockfish + PV
                    # confirm a concrete win (mate, undefended ≥minor,
                    # overextended pawn). See coach_play.punishment_puzzle.
                    if not coach_game_over and not session_doc.get("opening_teaching_active"):
                        try:
                            from coach_play.punishment_puzzle import evaluate_for_puzzle
                            from services.engine_pool import warm_best_moves
                            import asyncio as _aio_pp
                            import uuid as _uuid

                            # Multi-PV from user's POV. Two changes, 2026-12-09:
                            #  - warm engine, not a fresh process: the spawn alone
                            #    measured 0.683s against ~0.11s for the analysis;
                            #  - off the event loop. This was a blocking Stockfish
                            #    call sitting in an async function, so it stalled
                            #    EVERY other request for its whole duration, not
                            #    just this player's move.
                            user_chess_color = chess.WHITE if user_color == "white" else chess.BLACK
                            top_raw = await _aio_pp.to_thread(
                                warm_best_moves, fen_after_coach, 3, 12,
                            )
                            pv_top_moves = []
                            if top_raw and top_raw.get("success"):
                                for entry in top_raw.get("top_moves", []):
                                    san = entry.get("move_san")
                                    ev = entry.get("evaluation")
                                    mate = entry.get("mate_in")
                                    if mate is not None:
                                        # Mate eval: convert to large signed cp
                                        ev_cp = 30000 if mate > 0 else -30000
                                    elif ev is not None:
                                        ev_cp = ev  # already cp
                                    else:
                                        continue
                                    # get_best_moves returns score from white's POV
                                    if user_chess_color == chess.BLACK:
                                        ev_cp = -ev_cp
                                    if san:
                                        pv_top_moves.append((san, int(ev_cp)))

                            # The same analysis says whether taking back is
                            # the student's best reply to a capture.
                            from services.live_v5_teaching import better_than_taking_back
                            if better_than_taking_back(
                                fen_after_coach, chess_move.uci(), pv_top_moves
                            ):
                                move_history[-1]["better_reply"] = True

                            # Frequency cap from puzzle_history
                            puzzle_count = len(fresh_session.get("puzzle_history", []) or []) if fresh_session else 0
                            board_before_coach = chess.Board(fen_after_user)
                            board_after_coach = chess.Board(fen_after_coach)
                            spec = evaluate_for_puzzle(
                                board_before_coach=board_before_coach,
                                coach_move=chess_move,
                                board_after_coach=board_after_coach,
                                user_color=user_chess_color,
                                pv_top_moves=pv_top_moves,
                                session_puzzle_count=puzzle_count,
                                frequency_cap=3,
                            )
                            if spec is not None:
                                puzzle_doc = {
                                    "puzzle_id": _uuid.uuid4().hex[:12],
                                    "pattern_type": spec.pattern_type,
                                    "observation": spec.observation,
                                    "challenge": spec.challenge,
                                    "expected_sans": spec.expected_sans,
                                    "near_miss_sans": spec.near_miss_sans,
                                    "reveal": spec.reveal,
                                    "target_square": spec.target_square,
                                    "armed_at_fen": fen_after_coach,
                                    "armed_after_coach_move": coach_move,
                                    "armed_at_ts": datetime.now(timezone.utc).isoformat(),
                                }
                                await db.coach_sessions.update_one(
                                    {"session_id": session_id},
                                    {"$set": {"active_puzzle": puzzle_doc}},
                                )
                                publish_session_event(session_id, {
                                    "type": "puzzle_armed",
                                    "puzzle": puzzle_doc,
                                })
                                logger.info(
                                    f"[PUZZLE] armed pattern={spec.pattern_type} "
                                    f"after coach_move={coach_move} session={session_id}"
                                )
                        except Exception as puzzle_err:
                            logger.warning(f"[PUZZLE] arming failed (non-fatal): {puzzle_err}")

                    # === OPENING DETECTION AFTER COACH'S MOVE ===
                    # This enables immediate detection for openings where the coach makes the defining move
                    # (e.g., 1.e4 for French Defense: coach plays e4, user will play e6)
                    if not coach_game_over and len(move_history) <= 24 and not session_doc.get("opening_offer_shown") and not session_doc.get("opening_teaching_active"):
                        try:
                            from services.opening_teaching_integration import check_opening_and_offer_teaching
                            
                            # Get updated move history (including coach's move)
                            all_moves_for_detection = [m.get("move", "") for m in move_history]
                            
                            opening_offer = await check_opening_and_offer_teaching(
                                db=db,
                                session_id=session_id,
                                move_history=all_moves_for_detection,
                                user_color=user_color,
                                user_id=session_doc.get("user_id", "unknown")
                            )
                            
                            if opening_offer:
                                # Fit-check: same gating as the user-move
                                # branch above. Suppress when the opening is
                                # in the user's "avoid" list.
                                from services.opening_fit import opening_in_avoid_list
                                _uid_for_fit = session_doc.get("user_id", "unknown")
                                should_skip = await opening_in_avoid_list(
                                    db, _uid_for_fit, opening_offer.get("opening_key")
                                )
                                if should_skip:
                                    logger.info(
                                        f"Suppressed post-coach teaching offer for "
                                        f"{opening_offer['opening_name']} — poor fit "
                                        f"for user {_uid_for_fit}"
                                    )
                                    await db.coach_sessions.update_one(
                                        {"session_id": session_id},
                                        {"$set": {"opening_offer_shown": True}}
                                    )
                                else:
                                    await db.coach_messages.insert_one({
                                        "session_id": session_id,
                                        "type": "opening_teaching_offer",
                                        "message": opening_offer["message"],
                                        "trigger": "opening_detected",
                                        "opening_name": opening_offer["opening_name"],
                                        "opening_key": opening_offer["opening_key"],
                                        "options": opening_offer["options"],
                                        "trap_name": opening_offer.get("trap_name"),
                                        "created_at": datetime.now(timezone.utc),
                                        "read": False,
                                    })
                                    logger.info(f"Opening detected after coach move: {opening_offer['opening_name']}")

                                    # Mark as shown so we don't show again
                                    await db.coach_sessions.update_one(
                                        {"session_id": session_id},
                                        {"$set": {"opening_offer_shown": True}}
                                    )
                        except Exception as e:
                            logger.warning(f"Opening detection after coach move failed: {e}")
                    
                    # === TEACHING: Generate coach's teaching message ===
                    # When decision engine is active, run coach move through it too
                    coach_move_number = len(move_history) // 2
                    # Coach move coaching is now handled by evaluate-pending on the NEXT user move
                    # (opponent idea signals). No separate coach move message emission needed.
                    if engine_handled and not coach_game_over:
                        pass  # Silent — evaluate-pending handles opponent awareness

                    if not engine_handled and not coach_game_over:
                        try:
                            from services.move_by_move_coach import generate_move_commentary
                            from coach_engine.opening_plans import build_opening_coaching_context
                            
                            all_moves = [m.get("move", "") for m in move_history]
                            opening_plan = build_opening_coaching_context(all_moves)
                            
                            # Use move-by-move coach for opening moves
                            if coach_move_number <= 15:
                                commentary = generate_move_commentary(
                                    fen_before=fen_after_user,
                                    fen_after=fen_after_coach,
                                    move_san=coach_move,
                                    move_by="coach",
                                    all_moves=all_moves,
                                    user_color=user_color,
                                    user_rating=user_rating,
                                    opening_plan=opening_plan,
                                )
                                
                                msg_text = commentary.message
                                trigger_type = "opening_teaching"
                                
                                if msg_text:
                                    msg_doc = {
                                        "session_id": session_id,
                                        "type": "coach",
                                        "message": msg_text,
                                        "trigger": trigger_type,
                                        "move": coach_move,
                                        "move_number": coach_move_number,
                                        "is_coach_move": True,
                                        "created_at": datetime.now(timezone.utc),
                                        "read": False,
                                        "teaching_type": commentary.teaching_type,
                                    }
                                    if commentary.question:
                                        msg_doc["question"] = {"prompt": commentary.question}
                                    if commentary.trap_warning:
                                        msg_doc["trap_warning"] = commentary.trap_warning
                                    if commentary.next_hint:
                                        msg_doc["next_hint"] = commentary.next_hint
                                    
                                    # Include opening info
                                    if opening_plan:
                                        msg_doc["opening_key"] = opening_plan.get("key")
                                        msg_doc["opening_name"] = opening_plan.get("name")
                                    
                                    await db.coach_messages.insert_one(msg_doc)
                            else:
                                # Fall back to Active Teaching Engine for middlegame+
                                from services.active_teaching_engine import generate_teaching_feedback
                                
                                feedback = generate_teaching_feedback(
                                    fen=fen_after_coach,
                                    last_move_uci=chess_move.uci(),
                                    student_rating=user_rating,
                                    phase="after_coach_move",
                                    student_color=user_color,
                                    move_context={
                                        "teaching_goal": teaching_context.get("teaching_goal", "natural_play"),
                                        "why_instructive": teaching_context.get("why_instructive", ""),
                                        "concept_taught": teaching_context.get("concept_taught", ""),
                                        "student_challenge": teaching_context.get("student_challenge", ""),
                                        "move_san": coach_move,
                                        "game_phase": teaching_context.get("teaching_content", {}).get("game_phase", "middlegame"),
                                        # V2 enriched data
                                        "v2": teaching_context.get("v2", False),
                                        "intent_reason": teaching_context.get("intent_reason", ""),
                                        "v2_breakdown": teaching_context.get("v2_breakdown", {}),
                                    }
                                )
                                
                                if not feedback.get("error") and feedback.get("message"):
                                    await db.coach_messages.insert_one({
                                        "session_id": session_id,
                                        "type": "coach",
                                        "message": feedback["message"],
                                        "trigger": "teaching",
                                        "move": coach_move,
                                        "move_number": coach_move_number,
                                        "is_coach_move": True,
                                        "created_at": datetime.now(timezone.utc),
                                        "read": False,
                                        "concept": feedback.get("concept"),
                                        "hints": feedback.get("hints", []),
                                    })
                        except Exception as e:
                            logger.warning(f"Opening teaching generation failed: {e}")
                    
                    # === NEW: INTELLIGENT POSITION COACHING ===
                    # Offer position-based coaching when not in opening/endgame teaching
                    # This connects all our analysis systems to provide contextual suggestions
                    # Position coaching disabled — v2 system handles all coaching
                    if False and not coach_game_over:
                        try:
                            should_offer_position_coaching = (
                                not session_doc.get("opening_teaching_active") and
                                not session_doc.get("position_coaching_offered") and
                                len(move_history) >= 12
                            )

                            if should_offer_position_coaching:
                                from services.intelligent_position_coach import analyze_position_and_suggest
                                
                                # Analyze the current position
                                position_coaching = await analyze_position_and_suggest(
                                    board=board,  # Board after coach's move
                                    move_history=move_history_san + [coach_move],
                                    user_color=user_color,
                                    user_id=session_doc.get("user_id", "unknown"),
                                    db=db
                                )
                                
                                if position_coaching:
                                    # Store the position coaching offer as a message
                                    await db.coach_messages.insert_one({
                                        "session_id": session_id,
                                        "type": "position_coaching",
                                        "message": position_coaching.get("main_idea", ""),
                                        "trigger": "position_analysis",
                                        "structure_name": position_coaching.get("structure_name"),
                                        "structure_type": position_coaching.get("structure_type"),
                                        "game_phase": position_coaching.get("game_phase"),
                                        "key_characteristics": position_coaching.get("key_characteristics", []),
                                        "strategic_plans": position_coaching.get("strategic_plans", []),
                                        "tactical_features": position_coaching.get("tactical_features", {}),
                                        "tactical_insights": position_coaching.get("tactical_insights", []),
                                        "teaching_points": position_coaching.get("teaching_points", []),
                                        "critical_squares": position_coaching.get("critical_squares", []),
                                        "options": position_coaching.get("options", []),
                                        "created_at": datetime.now(timezone.utc),
                                        "read": False,
                                    })
                                    
                                    # Mark that we've offered position coaching
                                    await db.coach_sessions.update_one(
                                        {"session_id": session_id},
                                        {"$set": {"position_coaching_offered": True}}
                                    )
                                    
                                    logger.info(f"Position coaching offered: {position_coaching.get('structure_name')} ({position_coaching.get('game_phase')})")
                        except Exception as e:
                            logger.warning(f"Intelligent position coaching failed: {e}")
                    
                    # Update session
                    update_fields = {
                        "coach_move_pending": False,
                        "last_coach_move": {
                            "move": coach_move,
                            # The other two writers of this field store `san`
                            # too, and the panel reads san before move. One
                            # writer leaving it out is a name waiting to go
                            # missing.
                            "san": coach_move,
                            "uci": chess_move.uci(),
                            "timestamp": datetime.now(timezone.utc).isoformat(),
                            "explanation": get_coach_move_explanation(coach_move, fen_after_user, fen_after_coach, len(move_history) // 2),
                        },
                        "status": status,
                        "result": coach_result,
                        "evaluation": {"score": eval_score, "mate_in": mate_in}
                    }

                    # If V2 created a teaching opportunity, store it for consequence tracking
                    if v2_pending_opportunity:
                        update_fields["pending_opportunity"] = v2_pending_opportunity

                    # The revision guard above narrows the window but does not
                    # close it: it is a separate read from this write. Commit the
                    # coach move as a compare-and-swap so a concurrent
                    # trigger_coach_move_endpoint or _apply_coach_move cannot be
                    # overwritten. `move_history` already carries the appended
                    # entry, so swap on the length BEFORE it.
                    _coach_entry = move_history[-1]
                    if not await _append_move_atomically(
                        db,
                        session_id,
                        entry=_coach_entry,
                        fen_before=fen_after_user,
                        fen_after=fen_after_coach,
                        expected_history_length=len(move_history) - 1,
                        extra_set=update_fields,
                    ):
                        logger.info(
                            "Coach move %s for %s not stored; another path "
                            "already resolved this turn",
                            coach_move, session_id[:8],
                        )
                        return

                    # SSE: push to the frontend EventSource subscriber
                    publish_session_event(session_id, {
                        "type": "coach_turn_ready",
                        "move": coach_move,
                        "fen": fen_after_coach,
                    })
                    if status == "completed":
                        publish_session_event(session_id, {
                            "type": "game_over",
                            "result": coach_result,
                        })
                else:
                    # No valid move (shouldn't happen)
                    await db.coach_sessions.update_one(
                        {"session_id": session_id},
                        {"$set": {"coach_move_pending": False}}
                    )
                    publish_session_event(session_id, {"type": "coach_turn_failed"})
        else:
            # Game was over after user's move
            await db.coach_sessions.update_one(
                {"session_id": session_id},
                {"$set": {"coach_move_pending": False}}
            )
            publish_session_event(session_id, {"type": "game_over"})

            # === UPDATE COACH MEMORY AFTER GAME ===
            try:
                from services.coach_memory import update_memory_after_game
                from phase_theory_service import detect_game_phase
                
                session_doc = await db.coach_sessions.find_one({"session_id": session_id})
                if session_doc:
                    # Determine result from user's perspective
                    result = "draw"
                    loss_phase = None
                    if game_over:
                        import chess
                        board = chess.Board(fen_after_user)
                        if board.is_checkmate():
                            # User delivered checkmate
                            result = "win"
                        else:
                            # User lost - determine phase
                            result = "loss"
                            # Get move count to determine phase
                            move_count = len(session_doc.get("move_history", []))
                            move_number = (move_count // 2) + 1
                            loss_phase = detect_game_phase(board, move_number)
                            logger.info(f"Game lost in {loss_phase} phase (move {move_number})")
                    
                    await update_memory_after_game(
                        db=db,
                        user_id=session_doc.get("user_id"),
                        game_result=result,
                        accuracy=0,  # Would need move-by-move analysis
                        blunders=0,
                        mistakes=0,
                        habits_violated=[],
                        habits_improved=[],
                        opening_played=session_doc.get("detected_opening"),
                        endgame_reached=session_doc.get("endgame_offer_shown", False),
                        performance_rating=session_doc.get("user_rating", 1200),
                        loss_phase=loss_phase,
                        # Mohit 2026-05-29: thread move_history + user
                        # color so concept detectors can grade in-game
                        # application. PWC move_history shape matches
                        # what record_concept_applications_from_game
                        # expects (each entry has fen_before + move
                        # SAN). The function filters opponent moves
                        # via board.turn so coach moves don't grade.
                        move_evaluations=session_doc.get("move_history") or [],
                        user_color=session_doc.get("user_color") or "white",
                        game_id=session_id,
                    )
                    logger.info(f"Updated coach memory after game {session_id}")

                    # Promote to games collection for Lab review
                    try:
                        user_id = session_doc.get("user_id")
                        await _promote_session_to_game(db, session_id, user_id)
                    except Exception as promo_err:
                        logger.warning(f"Session promotion failed (non-fatal): {promo_err}")

                    # P1-2: Auto-trigger full postgame analysis immediately
                    # This attaches detailed review data to the user's profile
                    # right when the game ends, not when the user clicks "Review"
                    try:
                        from services.postgame_analysis import analyze_postgame
                        user_id = session_doc.get("user_id")
                        move_history = session_doc.get("move_history", [])
                        evaluations = session_doc.get("evaluations", [])

                        if move_history and len(move_history) >= 4:
                            await analyze_postgame(
                                db=db,
                                session_id=session_id,
                                user_id=user_id,
                                move_history=move_history,
                                evaluations=evaluations,
                                game_result=result,
                                user_rating=coaching_rating_of(session_doc),
                                user_color=session_doc.get("user_color", "white"),
                                time_controls=session_doc.get("time_controls"),
                            )
                            logger.info(f"Auto-analysis completed for session {session_id}")
                    except Exception as analysis_err:
                        logger.warning(f"Auto-analysis failed for {session_id}: {analysis_err}")

            except Exception as e:
                logger.warning(f"Failed to update coach memory: {e}")
            
    except Exception as e:
        logger.error(f"Background move processing failed: {e}")
        # Mark as no longer pending even on error
        await db.coach_sessions.update_one(
            {"session_id": session_id},
            {"$set": {"coach_move_pending": False}}
        )
        # SSE: unblock the frontend so it doesn't wait for safety-poll timeout.
        publish_session_event(session_id, {"type": "coach_turn_failed"})


# =============================================================================
# POST-GAME REFLECTION
# =============================================================================

async def _get_instruction_eligibility_safe(db, user_id: str) -> Optional[dict]:
    """Non-fatal wrapper around focus_bridge.get_instruction_eligibility_state
    -- telemetry must never break the postgame response."""
    try:
        from services.focus_bridge import get_instruction_eligibility_state
        return await get_instruction_eligibility_state(db, user_id)
    except Exception as e:
        logger.debug(f"instruction eligibility telemetry failed (non-fatal): {e}")
        return None


async def _instruction_carried_forward(db, user_id: str, current_session_id: str,
                                        current_instruction_id: Optional[str]) -> bool:
    """Sprint 2 (docs/one_surviving_instruction_scope.md): was this
    session's instruction ALSO the instruction in the user's most recent
    PRIOR session? Consulted only for this yes/no framing signal -- never
    as a source of the current instruction's identity (Correction #6).
    False (not None) on any missing/malformed prior session -- this is a
    "was it the same" question, and "unknown" is honestly "no" here.
    """
    if not current_instruction_id:
        return False
    try:
        prior = await db.coach_sessions.find_one(
            {"user_id": user_id, "session_id": {"$ne": current_session_id},
             "status": {"$in": ["completed", "abandoned", "resigned"]}},
            sort=[("created_at", -1)],
        )
    except Exception:
        return False
    if not prior:
        return False
    prior_instruction_id = (prior.get("mission_scoreboard") or {}).get("instruction_id")
    return bool(prior_instruction_id and prior_instruction_id == current_instruction_id)


@router.get("/postgame/{session_id}")
async def get_postgame_reflection(session_id: str, user: User = Depends(get_current_user)):
    """
    Post-game reflection — called after game ends.
    Returns: accuracy, top 2 mistakes, pattern check, what to do next.
    Uses postgame_analysis.py which is already fully implemented.
    """
    global db

    # Get session
    session = await db.coach_sessions.find_one(
        {"session_id": session_id, "user_id": user.user_id},
        {"_id": 0}
    )
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    # The second page shows the coach's last words and nothing else from here,
    # and those are already written on the game. Going through the whole game
    # again before saying them kept the student waiting at the one moment they
    # listen hardest; that work follows behind, where the game ended.
    if session.get("pwc2"):
        from services import coach_game_idea

        return {
            "has_data": True,
            "session_id": session_id,
            "result": session.get("result", "unknown"),
            "unified_summary": _unified_coaching(session).build_unified_postgame_summary(
                session_doc=session,
                review_href=await _review_once_written(user.user_id, session),
                idea=await coach_game_idea.for_session(db, user.user_id, session),
            ),
        }

    move_history = session.get("move_history", [])
    user_color = session.get("user_color", "white")
    user_rating = session.get("user_rating", 1200)
    game_result = session.get("result", "unknown")

    # Get evaluations from session feedback
    evaluations = []
    feedback_cursor = db.coach_messages.find(
        {"session_id": session_id, "type": "move_feedback"},
        {"_id": 0}
    ).sort("move_number", 1)
    async for msg in feedback_cursor:
        fb = msg.get("feedback", {})
        if fb:
            evaluations.append({
                "move_number": msg.get("move_number", 0),
                "user_move": fb.get("user_move", ""),
                "quality": fb.get("user_move_quality", ""),
                "eval_change": fb.get("user_move_eval_change", 0),
                "best_move": fb.get("best_move", ""),
                "fen_before": fb.get("fen_before", ""),
                "is_sacrifice": fb.get("is_sacrifice", False),
                "is_brilliant": fb.get("is_brilliant", False),
            })
    if not evaluations:
        for item in session.get("evaluations") or []:
            if item.get("by") not in (None, "player"):
                continue
            eval_before = item.get("eval_before")
            eval_after = item.get("eval_after")
            evaluations.append({
                "move_number": item.get("move_number", 0),
                "move": item.get("move", ""),
                "user_move": item.get("move", ""),
                "quality": item.get("move_quality") or item.get("evaluation") or "",
                "evaluation": eval_after,
                "eval_before": eval_before,
                "eval_after": eval_after,
                "eval_change": (
                    float(eval_after) - float(eval_before)
                    if eval_before is not None and eval_after is not None
                    else 0
                ),
                "best_move": item.get("best_move", ""),
                "fen_before": item.get("fen_before", ""),
                "is_sacrifice": item.get("is_sacrifice", False),
                "is_brilliant": item.get("is_brilliant", False),
            })

    from services.after_game_words import after_game_words

    # Off the server's own loop: proving a reason takes real thinking.
    coach_words = " ".join(filter(None, await _asyncio.to_thread(
        after_game_words, session)))

    try:
        from services.postgame_analysis import analyze_postgame
        analysis = await analyze_postgame(
            db=db,
            session_id=session_id,
            user_id=user.user_id,
            move_history=move_history,
            evaluations=evaluations,
            game_result=game_result,
            user_rating=user_rating,
            user_color=user_color,
        )

        from services.mission_scoreboard import build_instruction_verdict

        # Extract the key fields for the reflection UI
        response = {
            "has_data": True,
            "session_id": session_id,
            "result": game_result,

            # How you played
            "accuracy": analysis.accuracy_percentage,
            "total_blunders": analysis.total_blunders,
            "total_mistakes": analysis.total_mistakes,
            "coach_summary": coach_words,
            "encouragement": "",

            # Nothing here was ever proved, and most of it never reached a
            # student who had made a mistake (services/after_game_words.py).
            "key_moments": [],
            "pattern_verdict": None,

            # Sprint 2 (docs/one_surviving_instruction_scope.md): the
            # actual VISIBLE verdict, not just plumbing for analytics --
            # None for anyone not eligible under the rollout gate
            # (focus_bridge.py / primary_weakness_picker.py) or on a
            # pre-Sprint-2 session.
            "instruction_verdict": build_instruction_verdict(session.get("mission_scoreboard")),
            "instruction_id": (session.get("mission_scoreboard") or {}).get("instruction_id"),
            "instruction_text": (session.get("mission_scoreboard") or {}).get("instruction_text"),
            "is_carried_forward": await _instruction_carried_forward(
                db, user.user_id, session_id,
                (session.get("mission_scoreboard") or {}).get("instruction_id"),
            ),
            "instruction_eligibility": await _get_instruction_eligibility_safe(db, user.user_id),

            "memory_insights": [],

            # What to do next
            "priority_focus": analysis.priority_focus,
            "training_suggestions": analysis.training_suggestions[:2] if analysis.training_suggestions else [],
            "games_together": analysis.games_together,
        }
        if session.get("experience_version") == "unified_v1":
            build_unified_postgame_summary = (
                _unified_coaching(session).build_unified_postgame_summary
            )

            response["unified_summary"] = build_unified_postgame_summary(
                session_doc=session,
                review_href=await _review_of_this_game(user.user_id, session_id),
            )
        return response

    except Exception as e:
        logger.error(f"Postgame analysis failed: {e}")
        # Return minimal reflection even if full analysis fails
        response = {
            "has_data": True,
            "session_id": session_id,
            "result": game_result,
            "accuracy": 0,
            "total_blunders": 0,
            "total_mistakes": 0,
            "coach_summary": coach_words,
            "encouragement": "",
            "key_moments": [],
            "memory_insights": [],
            "priority_focus": "Keep playing and reviewing.",
            "training_suggestions": [],
            "games_together": 0,
        }
        if session.get("experience_version") == "unified_v1":
            build_unified_postgame_summary = (
                _unified_coaching(session).build_unified_postgame_summary
            )

            response["unified_summary"] = build_unified_postgame_summary(
                session_doc=session,
                review_href=await _review_of_this_game(user.user_id, session_id),
            )
        return response


# ─── FUNDAMENTALS SUMMARY ─────────────────────────────────────────

@router.get("/fundamentals-summary/{session_id}")
async def get_fundamentals_summary(session_id: str, user=Depends(get_current_user)):
    """Get which fundamentals the player violated during this session."""
    session_doc = await db.coach_sessions.find_one(
        {"session_id": session_id},
        {"fundamental_violations": 1}
    )
    if not session_doc:
        return {"violations": [], "summary": {}}

    violations = session_doc.get("fundamental_violations", [])
    counts = {}
    for v in violations:
        f = v.get("fundamental", "unknown")
        counts[f] = counts.get(f, 0) + 1

    return {"violations": violations, "summary": counts}


# ─── IMPROVEMENT PROOF ──────────────────────────────────────────

_IMPROVEMENT_LABELS = {
    "check_opponents_move": "checking opponent threats",
    "hanging_pieces": "keeping your pieces safe",
    "king_safety": "king safety",
    "calculate": "calculating before moving",
    "development": "developing pieces",
    "center_control": "center control",
    "have_a_plan": "playing with a plan",
}


def improvement_label(fundamental: str) -> str:
    """Human-readable label for a fundamental / cognitive-gap key. De-underscores
    any unmapped key so a raw snake_case key (e.g. 'piece_activity') never reaches
    the user. Single source for the endpoint AND pwc_coaching_lint (Mohit 2026-06-08
    found 'piece_activity' leaking the underscore)."""
    return _IMPROVEMENT_LABELS.get(fundamental, (fundamental or "").replace("_", " "))


@router.get("/improvement-proof")
async def get_improvement_proof(user: User = Depends(get_current_user)):
    """
    Compare the student's recent games vs earlier games to show improvement.
    Returns data for a progress modal shown every 5 games.
    """
    user_id = user.user_id

    # Get all completed coach sessions sorted by date
    sessions = await db.coach_sessions.find(
        {"user_id": user_id, "status": {"$in": ["completed", "resigned"]}},
        {"_id": 0, "session_id": 1, "result": 1, "created_at": 1,
         "fundamental_violations": 1, "user_rating": 1}
    ).sort("created_at", -1).to_list(20)

    total_games = len(sessions)
    if total_games < 2:
        return {"show_proof": False, "total_games": total_games}

    # Show proof every 5 games
    show_proof = total_games % 5 == 0

    # Split into recent (last 5) and earlier (5 before that)
    recent = sessions[:5]
    earlier = sessions[5:10] if len(sessions) >= 10 else sessions[5:]

    def count_violations(session_list):
        counts = {}
        total = 0
        for s in session_list:
            for v in s.get("fundamental_violations", []):
                f = v.get("fundamental", "unknown")
                counts[f] = counts.get(f, 0) + 1
                total += 1
        return counts, total

    recent_counts, recent_total = count_violations(recent)
    earlier_counts, earlier_total = count_violations(earlier)

    # Win rate
    recent_wins = sum(1 for s in recent if s.get("result") == "win")
    earlier_wins = sum(1 for s in earlier if s.get("result") == "win")

    # Find improvements and regressions
    improvements = []
    regressions = []
    all_fundamentals = set(list(recent_counts.keys()) + list(earlier_counts.keys()))

    for f in all_fundamentals:
        r = recent_counts.get(f, 0)
        e = earlier_counts.get(f, 0)
        if e > 0 and r < e:
            improvements.append({
                "fundamental": f,
                "before": e,
                "after": r,
                "change": e - r,
            })
        elif r > e:
            regressions.append({
                "fundamental": f,
                "before": e,
                "after": r,
                "change": r - e,
            })

    improvements.sort(key=lambda x: x["change"], reverse=True)
    regressions.sort(key=lambda x: x["change"], reverse=True)

    # Build simple message
    message = ""
    if improvements:
        best = improvements[0]
        # Single-source label resolution (de-underscores unmapped keys); pluralize
        # "mistake" so it doesn't read "1 mistakes". (Mohit 2026-06-08.)
        label = improvement_label(best["fundamental"])
        n_before = best["before"]
        noun = "mistake" if n_before == 1 else "mistakes"
        message = f"You're getting better at {label}! ({n_before} {noun} → {best['after']})"
    elif recent_total < earlier_total:
        message = f"Fewer mistakes overall! ({earlier_total} → {recent_total})"
    elif recent_wins > earlier_wins:
        message = f"More wins! ({earlier_wins} → {recent_wins} in last 5 games)"
    else:
        message = "Keep playing — improvement takes time."

    return {
        "show_proof": show_proof,
        "total_games": total_games,
        "message": message,
        "recent": {
            "games": len(recent),
            "wins": recent_wins,
            "total_violations": recent_total,
            "violations": recent_counts,
        },
        "earlier": {
            "games": len(earlier),
            "wins": earlier_wins,
            "total_violations": earlier_total,
            "violations": earlier_counts,
        },
        "improvements": improvements[:3],
        "regressions": regressions[:2],
    }


# ─── SESSION EXPORT (Debug) ──────────────────────────────────────

@router.get("/export-session/{session_id}")
async def export_session(session_id: str, user=Depends(get_current_user)):
    """Export full session data for debugging — includes all coaching system data."""
    global db
    from datetime import datetime, timezone

    session = await db.coach_sessions.find_one(
        {"session_id": session_id, "user_id": user.user_id},
        {"_id": 0}
    )
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")

    from coach_play.coach_game_session import public_session_document
    session = public_session_document(session)

    user_id = session.get("user_id", "")

    # Messages (match by move_index first, fallback to SAN)
    messages = await db.coach_messages.find(
        {"session_id": session_id},
        {"_id": 0}
    ).sort("created_at", 1).to_list(500)

    # Postgame
    postgame = await db.postgame_analyses.find_one(
        {"session_id": session_id}, {"_id": 0}
    )

    # Player data
    player_strength = await db.player_strength_profiles.find_one(
        {"user_id": user_id}, {"_id": 0}
    )
    player_profile = await db.player_profiles.find_one(
        {"user_id": user_id}, {"_id": 0}
    )
    thinking_recent = await db.thinking_scores.find(
        {"user_id": user_id}, {"_id": 0, "habit_scores": 1, "overall_score": 1}
    ).sort("calculated_at", -1).limit(5).to_list(5)
    problems = await db.problem_lifecycle.find(
        {"user_id": user_id}, {"_id": 0}
    ).to_list(10)

    # Build move timeline
    move_history = session.get("move_history", [])
    fen_history = session.get("fen_history", [])
    evaluations = session.get("evaluations", [])

    moves = []
    for i, entry in enumerate(move_history):
        move_data = {
            "index": i,
            "move": entry.get("move") if isinstance(entry, dict) else entry,
            "by": entry.get("by") if isinstance(entry, dict) else None,
        }
        if i < len(fen_history):
            move_data["fen_before"] = fen_history[i]
        if i + 1 < len(fen_history):
            move_data["fen_after"] = fen_history[i + 1]
        if i < len(evaluations):
            move_data["eval"] = evaluations[i]

        # Messages by move_index (preferred) or SAN (fallback)
        move_san = move_data["move"]
        move_msgs = [
            m for m in messages
            if m.get("move_index") == i or
               (m.get("move") == move_san and m.get("move_index") is None)
        ]
        if move_msgs:
            move_data["coaching"] = move_msgs
        moves.append(move_data)

    export = {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "session_id": session_id,
        "summary": {
            "user_id": user_id,
            "user_color": session.get("user_color"),
            "result": session.get("result"),
            "termination": session.get("termination_reason"),
            "total_moves": len(move_history),
            "user_rating": session.get("user_rating"),
            "detected_opening": session.get("detected_opening"),
            "opening_teaching_active": session.get("opening_teaching_active"),
            "focus_concept": session.get("focus_concept"),
            "created_at": session.get("created_at"),
            "ended_at": session.get("ended_at"),
        },
        "moves": moves,
        "messages": messages,
        "evaluations": evaluations,

        # Per-move snapshots — complete coaching data per move
        "move_snapshots": session.get("move_snapshots", []),

        # Decision engine data
        "coaching_decisions": session.get("coaching_decisions", []),
        "mde_debug_logs": session.get("mde_debug_logs", []),
        "behavior_summary": session.get("behavior_summary"),
        "fundamental_violations": session.get("fundamental_violations", []),
        "last_coaching_move_index": session.get("last_coaching_move_index"),

        # Player data — what the system knows about this player
        "player_data": {
            "strength_profile": {
                "strongest": player_strength.get("strongest") if player_strength else None,
                "weakest": player_strength.get("weakest") if player_strength else None,
                "overall_score": player_strength.get("overall_score") if player_strength else None,
                "overall_label": player_strength.get("overall_label") if player_strength else None,
                "domains": player_strength.get("domains") if player_strength else None,
            } if player_strength else None,
            "profile": {
                "average_accuracy": player_profile.get("average_accuracy") if player_profile else None,
                "top_weaknesses": player_profile.get("top_weaknesses") if player_profile else None,
                "phase_accuracy": player_profile.get("phase_accuracy") if player_profile else None,
            } if player_profile else None,
            "recent_habit_scores": thinking_recent,
            "active_problems": problems,
        },

        "postgame": postgame,
        "raw_session": {
            k: v for k, v in session.items()
            if k not in ("fen_history", "move_history", "evaluations", "pgn", "mde_debug_logs")
        },
    }

    return export


# ─────────────────────────────────────────────────────────────────────
# PROFILE AGGREGATION — triggered when play-mode games end
# ─────────────────────────────────────────────────────────────────────

async def _trigger_profile_aggregation(db, user_id: str):
    """
    Trigger PWC profile aggregation for a user (background task).
    Called after play-mode games complete to update player_profiles and player_identities.
    """
    try:
        from services.pwc_profile_aggregation_service import aggregate_pwc_games_into_profile

        result = await aggregate_pwc_games_into_profile(db, user_id, min_games=3)
        if result:
            logger.info(f"[PWC-Profile] Aggregated profile for {user_id}: {result['move_quality']}")
        else:
            logger.debug(f"[PWC-Profile] Not enough games to aggregate for {user_id}")
    except Exception as e:
        logger.error(f"[PWC-Profile] Error triggering aggregation for {user_id}: {e}", exc_info=True)


@router.get("/player-profile")
async def get_player_profile(user: User = Depends(get_current_user)):
    """
    Get aggregated player profile from PWC play-mode games.
    Used on home page to show deep understanding after multiple play sessions.

    Returns:
    - move_quality: blunder/mistake rates
    - tactical_patterns: pattern recognition rates
    - opening_repertoire: openings played with accuracy
    - endgame_conversion: endgame strength
    - time_resilience: performance under time pressure
    - tactical_style: derived strengths/weaknesses
    """
    global db
    try:
        profile = await db.player_profiles.find_one(
            {"user_id": user.user_id, "source": "pwc_play_mode"},
            {"_id": 0}
        )

        identity = await db.player_identities.find_one(
            {"user_id": user.user_id},
            {"_id": 0, "pwc_tactical_profile": 1}
        )

        if not profile:
            return {
                "has_profile": False,
                "message": "Complete at least 5 play-mode games to see your profile",
            }

        return {
            "has_profile": True,
            "profile": profile,
            "tactical_style": identity.get("pwc_tactical_profile") if identity else None,
        }

    except Exception as e:
        logger.error(f"[Player-Profile] Error fetching profile for {user.user_id}: {e}")
        return {"has_profile": False, "error": str(e)}

