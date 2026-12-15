"""
Coach Session Puzzle Extractor
================================

After each Play with Coach game, extract positions where the player
made mistakes. These become training material for the next session.

More relevant than imported game puzzles because:
  - The coach was there when it happened
  - The player can replay the exact moment
  - Tagged with the focus cluster for targeted training
"""

import chess
import logging
from typing import List, Dict
from datetime import datetime, timezone

from services.puzzle_extraction_service import verified_issue_type
from services.verified_puzzle_admission import AdmissionStatus
from services.verified_puzzle_builder import build_position_verdict

logger = logging.getLogger(__name__)


async def extract_puzzles_from_coach_session(
    db,
    session_id: str,
    user_id: str,
    min_cp_loss: int = 120,
) -> List[Dict]:
    """
    Extract training positions from a coach session.

    Uses move_history with eval data (eval_before, eval_after, best_move).
    Only extracts user moves with significant cp_loss.

    Returns list of created puzzle dicts.
    """
    # This pool is shown to other players, and it stores the source's first
    # name. The consent page tells a parent we do not show their child to
    # other people, so an academy child's session never enters it -- the same
    # guard extract_puzzles_from_game and extract_training_positions have had,
    # which this extractor was missing. An account that is not a real student
    # stays out too (services/real_student.py). One read answers both.
    from services.real_student import ACCOUNT_FLAG_FIELDS, account_is_not_a_real_student
    owner = await db.users.find_one(
        {"user_id": user_id},
        {"managed_by_academy": 1, **ACCOUNT_FLAG_FIELDS})
    if (owner or {}).get("managed_by_academy"):
        return []
    if account_is_not_a_real_student(owner, user_id):
        logger.info("[coach-puzzles] %s: not a real student, nothing shared", user_id)
        return []

    session = await db.coach_sessions.find_one(
        {"session_id": session_id},
        {"_id": 0, "move_history": 1, "user_color": 1, "user_rating": 1,
         "evaluations": 1, "detected_opening": 1, "focus_concept": 1}
    )
    if not session:
        return []

    move_history = session.get("move_history", [])
    evaluations = session.get("evaluations", [])
    user_color = session.get("user_color", "white")
    user_rating = session.get("user_rating", 1200)
    opening = session.get("detected_opening", "")
    focus = session.get("focus_concept", {})

    # Rating-aware threshold
    if user_rating < 1000:
        min_cp_loss = max(min_cp_loss, 200)
    elif user_rating < 1400:
        min_cp_loss = max(min_cp_loss, 150)

    created = []
    from services.coach_game_scores import student_loss, student_scores

    for i, move_entry in enumerate(move_history):
        if not isinstance(move_entry, dict):
            continue
        if move_entry.get("by") != "player":
            continue

        fen_before = move_entry.get("fen_before")
        move_san = move_entry.get("move")
        best_move = move_entry.get("best_move")
        if not fen_before or not move_san:
            continue

        scores = student_scores(move_entry)
        if scores is None:
            continue
        eval_before, eval_after = scores
        cp_loss = student_loss(move_entry) or 0

        if cp_loss < min_cp_loss:
            continue

        if not best_move or best_move == move_san:
            continue

        # Validate position
        try:
            board = chess.Board(fen_before)
            best_obj = board.parse_san(best_move)
            best_uci = best_obj.uci()
            played_obj = board.parse_san(move_san)
            played_uci = played_obj.uci()
        except Exception:
            continue

        # Skip if already exists
        existing = await db.community_training_positions.find_one({
            "fen": fen_before,
            "best_move_san": best_move,
            "source_user_id": user_id,
        })
        if existing:
            continue

        legacy_pattern_type = _classify_pattern(board, move_san, best_move, cp_loss)
        move_evidence = {
            "fen_before": fen_before,
            "move": move_san,
            "best_move_san": best_move,
            "best_move_uci": best_uci,
            "cp_loss": cp_loss,
            "eval_before": eval_before,
            "eval_after": eval_after,
            "pv_after_best": move_entry.get("pv_after_best") or [],
            "pv_after_played": move_entry.get("pv_after_played") or [],
        }
        verdict = build_position_verdict(
            source_kind="coach_session",
            source_ref=f"{session_id}:{i}",
            move_evaluation=move_evidence,
            broad_category=None,
        )
        pattern_type = verified_issue_type(verdict)

        # Difficulty
        if cp_loss >= 400:
            difficulty = "easy"
        elif cp_loss >= 200:
            difficulty = "medium"
        else:
            difficulty = "hard"

        move_number = (i // 2) + 1

        puzzle = {
            "position_id": f"coach_{session_id[:8]}_m{move_number}",
            "fen": fen_before,
            "best_move_san": best_move,
            "best_move_uci": best_uci,
            "user_move_san": move_san,
            "user_move_uci": played_uci,
            "cp_loss": cp_loss,
            "eval_cp": int(eval_before * 100),
            "eval_before_user": int(eval_before * 100),
            "eval_after_user": int(eval_after * 100),
            "pattern_type": pattern_type,
            "legacy_pattern_type": legacy_pattern_type,
            "moment_tag": "learning_moment",
            "difficulty": difficulty,
            "move_number": move_number,
            "opening_name": opening,
            "source_game_id": session_id,
            "source_user_id": user_id,
            "source_user_name": "",
            "source_user_rating": user_rating,
            "source_type": "coach_session",
            "user_color": user_color,
            "pv_after_best": move_evidence["pv_after_best"],
            "pv_after_played": move_evidence["pv_after_played"],
            "verified_admission": verdict.to_document(),
            "approved": verdict.status != AdmissionStatus.QUARANTINE,
            "attempts": 0,
            "solves": 0,
            "solve_rate": 0.0,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }

        # Tag with focus cluster if available
        if focus and focus.get("signal"):
            puzzle["focus_cluster"] = focus["signal"]

        await db.community_training_positions.insert_one(puzzle)
        created.append(puzzle)

    if created:
        logger.info(f"[COACH-PUZZLES] Extracted {len(created)} puzzles from session {session_id[:8]}")

    return created


def _classify_pattern(board: chess.Board, user_move: str, best_move: str, cp_loss: int) -> str:
    """Classify the type of mistake for puzzle tagging."""
    try:
        move = board.parse_san(user_move)
        best = board.parse_san(best_move)

        # Did user miss a capture?
        if board.is_capture(best) and not board.is_capture(move):
            return "tactical_oversight"

        # Did user leave a piece hanging?
        board_after = board.copy()
        board_after.push(move)
        user_color = board.turn
        opponent = not user_color
        for sq in chess.SQUARES:
            p = board_after.piece_at(sq)
            if p and p.color == user_color and p.piece_type not in (chess.KING, chess.PAWN):
                atts = board_after.attackers(opponent, sq)
                defs = board_after.attackers(user_color, sq)
                if atts and not defs:
                    return "piece_safety"

        if cp_loss >= 300:
            return "calculation_depth"

        return "tactical_oversight"
    except Exception:
        return "calculation_depth"
