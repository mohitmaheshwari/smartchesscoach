"""
A game survives a backend restart.

report_2026-12-14: "In 2 of the 4 games the coach never answered my move. The
board said 'Your turn', the panel went empty, and every later move was
ignored." Both games were running while a release deployed.

Why: the coach's reply runs in `asyncio.create_task(_process_move_and_respond(...))`
(routes/coach_play.py:9214, :9228). A restart kills that task mid-flight, and
nothing ever re-queues it — the session keeps `coach_move_pending: True`
forever, so the client polls a turn that will never resolve.

This module answers one question from the stored session alone: does the coach
still owe this game a move? When it does, the route re-queues exactly the task
the restart killed. The move itself is applied by `_append_move_atomically`
with `expected_history_length`, so a resume can never double-move even if two
polls land at once.

Nothing here writes to the database or touches an engine: a read, a parse, and
a clock comparison.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Optional, Set

import chess

logger = logging.getLogger(__name__)

#: A reply normally lands in about a second (coach_play 2026-12-09 timing
#: lines). Below this, a task is probably still running and a resume would be
#: a duplicate; above it, nothing is coming. Chosen, not measured against a
#: distribution of reply times.
RESUME_AFTER_S = 8.0

#: Sessions a resume has already been queued for in THIS process. A restart
#: empties it, which is correct: the new process has no task running either.
_RESUMING: Set[str] = set()


def _parsed_time(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str) and value:
        try:
            when = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return when if when.tzinfo else when.replace(tzinfo=timezone.utc)
    return None


def seconds_since_last_move(session_doc: Dict[str, Any]) -> Optional[float]:
    """How long ago the last move was stored, or None when nothing says."""
    history = session_doc.get("move_history") or []
    for entry in reversed(history):
        when = _parsed_time((entry or {}).get("timestamp"))
        if when:
            return (datetime.now(timezone.utc) - when).total_seconds()
    return None


def coach_owes_a_move(session_doc: Dict[str, Any]) -> Optional[str]:
    """
    Why the coach still owes this session a move, or None.

    The answer comes from the stored position, not from a flag alone: a stale
    `coach_move_pending` on a game where it is the student's turn is not a
    turn to recompute.
    """
    if not session_doc:
        return None
    if not session_doc.get("coach_move_pending"):
        return None

    status = (session_doc.get("status") or "active").lower()
    if status not in ("active", "in_progress", "playing"):
        return f"not resumable: status={status}"

    fen = session_doc.get("current_fen")
    if not fen:
        return None
    try:
        board = chess.Board(fen)
    except ValueError:
        return None
    if board.is_game_over():
        return None

    user_color = (session_doc.get("user_color") or "white").lower()
    student_to_move = board.turn == (chess.WHITE if user_color == "white" else chess.BLACK)
    if student_to_move:
        # The flag is stale, not a pending turn. Nothing to recompute.
        return None

    history = session_doc.get("move_history") or []
    last = history[-1] if history else {}
    if (last or {}).get("by") not in ("player", "user"):
        return None

    return "the coach is to move and the student's move was the last one stored"


def resume_is_due(session_doc: Dict[str, Any]) -> bool:
    """Whether to re-queue the coach's reply for this session now."""
    reason = coach_owes_a_move(session_doc)
    if not reason or reason.startswith("not resumable"):
        return False

    session_id = session_doc.get("session_id") or ""
    if session_id in _RESUMING:
        return False

    waited = seconds_since_last_move(session_doc)
    if waited is not None and waited < RESUME_AFTER_S:
        return False  # a task is very likely still running
    return True


def mark_resuming(session_id: str) -> None:
    _RESUMING.add(session_id)


def clear_resuming(session_id: str) -> None:
    _RESUMING.discard(session_id)


def resume_arguments(session_doc: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    The arguments `_process_move_and_respond` was called with for the move the
    restart interrupted, rebuilt from the stored session.

    `expected_action_revision` is the session's CURRENT revision: the task
    aborts when it does not match, and the revision the killed task carried is
    gone with it.
    """
    history = session_doc.get("move_history") or []
    if not history:
        return None
    last = history[-1]
    fen_before = last.get("fen_before")
    fen_after = last.get("fen_after") or session_doc.get("current_fen")
    move_san = last.get("move")
    if not (fen_before and fen_after and move_san):
        return None

    played = sum(1 for m in history if (m or {}).get("by") in ("player", "user"))
    return {
        "session_id": session_doc.get("session_id"),
        "user_move": move_san,
        "fen_before": fen_before,
        "fen_after_user": fen_after,
        "user_rating": int(session_doc.get("user_rating") or 1200),
        "user_color": (session_doc.get("user_color") or "white").lower(),
        "move_number": played,
        "game_over": False,
        "expected_action_revision": int(session_doc.get("action_revision") or 0),
    }
