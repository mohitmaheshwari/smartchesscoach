"""After a real loss on the second Play with Coach page: what took it, and one
chance to take the move back.

A student who drops a piece early has little reason to play on, and nothing to
learn from the rest of a lost game. Offered once in a game, for the first real
loss. Every page 2 coach game already counts as helped (services/helped_games).
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Tuple

import chess

from services.caption_facts import _captured_value_for_legal_move
from services.coach_move_answer import material_lost_on

# A piece for a pawn is a loss; a fair trade is not.
A_PIECE = 200
_MISTAKES = {"mistake", "blunder"}


def _what_took_it(player: Mapping[str, Any], reply: Mapping[str, Any]) -> Optional[str]:
    """"My pawn took your bishop on c4." when the move really lost it."""
    board = chess.Board(str(player.get("fen_before") or ""))
    move = board.parse_uci(str(player["uci"]))
    won = _captured_value_for_legal_move(board, move) if board.is_capture(move) else 0
    board.push(move)
    took = board.parse_uci(str(reply["uci"]))
    lost = board.piece_at(took.to_square)
    if (lost is None or not board.is_capture(took) or lost.piece_type == chess.PAWN
            or material_lost_on(board, took.to_square, won) < A_PIECE):
        return None
    mine = chess.piece_name(board.piece_type_at(took.from_square))
    return (f"My {mine} took your {chess.piece_name(lost.piece_type)} "
            f"on {chess.square_name(took.to_square)}.")


def take_back_offer(session_doc: Mapping[str, Any]) -> Optional[Dict[str, str]]:
    """The offer for the position on the board, or None. It carries that
    position, so neither the page nor the server acts on an older one."""
    if (
        not session_doc.get("pwc2")
        or session_doc.get("experience_version") != "unified_v1"
        or session_doc.get("game_mode") != "coach"
        or session_doc.get("status") != "active"
        or session_doc.get("evidence_mode") == "checkpoint_unassisted"
        or session_doc.get("opening_practice")
        or session_doc.get("practice_mode")
        or session_doc.get("taken_back")
    ):
        return None
    moves: List[Mapping[str, Any]] = session_doc.get("move_history") or []
    bad = {
        str(item.get("move_key"))
        for item in session_doc.get("coaching_decisions") or []
        if item.get("eval_valid") and item.get("move_quality") in _MISTAKES
    }
    try:
        for index in range(len(moves) - 1):
            move, reply = moves[index], moves[index + 1]
            if (move.get("by") != "player" or reply.get("by") != "coach"
                    or f"{index}:{move.get('uci')}" not in bad):
                continue
            words = _what_took_it(move, reply)
            if not words:
                continue
            # The first real loss is the one that is offered, or none is.
            if index != len(moves) - 2:
                return None
            return {"fen": str(session_doc.get("current_fen") or ""), "text": words}
    except (KeyError, TypeError, ValueError):
        return None
    return None


def take_back_change(session_doc: Mapping[str, Any]) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """(condition, update) that puts the game back before the student's last
    move. The condition fails if anything has moved since it was read."""
    moves = list(session_doc.get("move_history") or [])
    keep, undone = moves[:-2], moves[-2:]
    key = f"{len(keep)}:{undone[0].get('uci')}"
    decisions = list(session_doc.get("coaching_decisions") or [])
    last = keep[-1] if keep and keep[-1].get("by") == "coach" else None
    change: Dict[str, Any] = {
        "current_fen": undone[0]["fen_before"],
        "move_history": keep,
        "coaching_decisions": [d for d in decisions if d.get("move_key") != key],
        "evaluations": [e for e in session_doc.get("evaluations") or []
                        if (e.get("move_index") or 0) < len(keep)],
        "coach_move_pending": False,
        "last_coach_move": {k: last.get(k) for k in ("move", "san", "uci")} if last else None,
        # Stops a reply still being worked out for the move that is now gone.
        "action_revision": int(session_doc.get("action_revision") or 0) + 1,
        # The mistake itself stays on record.
        "taken_back": {
            "moves": undone,
            "decisions": [d for d in decisions if d.get("move_key") == key],
            "at": datetime.now(timezone.utc).isoformat(),
        },
    }
    condition = {
        "session_id": session_doc["session_id"],
        "user_id": session_doc["user_id"],
        "status": "active",
        "current_fen": session_doc["current_fen"],
        "taken_back": {"$exists": False},
        f"move_history.{len(moves) - 1}": {"$exists": True},
        f"move_history.{len(moves)}": {"$exists": False},
    }
    return condition, change
