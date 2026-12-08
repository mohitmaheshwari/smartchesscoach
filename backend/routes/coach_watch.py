"""Watch the game with the coach (docs/coach_session_engine_scope.md).

GET  /api/coach/watch/availability   is Watch on for this user (the per-user flag)
GET  /api/coach/watch/{game_id}      the session, or where it is: preparing / not_started / failed
POST /api/coach/watch/{game_id}      ask for a session (queues the game; the worker builds it)

Sessions are built off the request path by backend/scripts/watch_session_worker.py.
These handlers only read watch_sessions and write one watch_queue row.
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict

from fastapi import APIRouter, Depends, HTTPException

from routes.auth import User, get_current_user
from services.access_scope import user_scope_filter
from services.watch_session import progress
from services.watch_session.view import public_session

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/coach/watch", tags=["watch"])

db = None

USER_FLAG = "watch_with_coach"
MAX_PRESSED_RETRIES = 3


def set_db(database):
    global db
    db = database


async def _enabled(user: User) -> bool:
    doc = await db.users.find_one({"user_id": user.user_id}, {"_id": 0, f"feature_flags.{USER_FLAG}": 1}) or {}
    cfg = (doc.get("feature_flags") or {}).get(USER_FLAG) or {}
    return isinstance(cfg, dict) and cfg.get("enabled") is True


async def _owned_game(game_id: str, user: User) -> Dict[str, Any]:
    game = await db.games.find_one({"game_id": game_id, **user_scope_filter(user)},
                                   {"_id": 0, "game_id": 1, "user_id": 1})
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    return game


_speed_cache: Dict[str, Any] = {"at": 0.0, "speed": None}


async def _speed() -> Dict[str, float]:
    """Seconds per position and per stop over the last builds; re-read every ten minutes."""
    if _speed_cache["speed"] is None or time.time() - _speed_cache["at"] > 600:
        history = await db.watch_sessions.find({}, {"_id": 0, "counts": 1, "seconds": 1}
                                               ).sort("created_at", -1).limit(30).to_list(30)
        _speed_cache.update(at=time.time(), speed=progress.rates(history))
    return _speed_cache["speed"]


async def _progress(q: Dict[str, Any]) -> Dict[str, Any]:
    try:
        worker = await db.watch_worker.find_one({"_id": "pc"}, {"_id": 0})
        ahead = 0
        if q.get("status") == "queued":
            # Rows the worker takes first: running ones, then pressed before ours (presses go first).
            mine_pressed = q.get("source") == "pressed"
            ahead = await db.watch_queue.count_documents({"$or": [
                {"status": "running"},
                {"status": "queued", "source": "pressed", "pressed_at": {"$lt": q.get("pressed_at") or ""}},
                *([] if mine_pressed else [{"status": "queued", "source": {"$ne": "pressed"},
                                            "created_at": {"$lt": q.get("created_at") or ""}}]),
            ]})
        return progress.estimate(q, worker, await _speed(), ahead)
    except Exception:  # noqa: BLE001 - the card falls back to the plain "preparing" text
        logger.exception("watch progress for %s", q.get("game_id"))
        return {}


async def _state(game_id: str) -> Dict[str, Any]:
    doc = await db.watch_sessions.find_one({"game_id": game_id}, {"_id": 0})
    if doc:
        session = public_session(doc)
        return {"state": "ready" if session["stops"] else "no_moment", "session": session}
    q = await db.watch_queue.find_one({"game_id": game_id}, {"_id": 0})
    status = (q or {}).get("status")
    if status in ("queued", "running"):
        return {"state": "preparing", "progress": await _progress(q)}
    if status == "failed":
        return {"state": "failed"}
    if status == "unsupported":
        return {"state": "unsupported"}
    return {"state": "not_started"}


@router.get("/availability")
async def watch_availability(user: User = Depends(get_current_user)):
    return {"available": await _enabled(user)}


@router.get("/{game_id}")
async def get_watch(game_id: str, user: User = Depends(get_current_user)):
    if not await _enabled(user):
        raise HTTPException(status_code=404, detail="Not available")
    await _owned_game(game_id, user)
    return await _state(game_id)


@router.post("/{game_id}")
async def request_watch(game_id: str, user: User = Depends(get_current_user)):
    if not await _enabled(user):
        raise HTTPException(status_code=404, detail="Not available")
    game = await _owned_game(game_id, user)
    current = await _state(game_id)
    if current["state"] in ("ready", "no_moment", "preparing", "unsupported"):
        return current
    now = datetime.now(timezone.utc).isoformat()
    await db.watch_queue.update_one(
        {"game_id": game_id},
        {"$setOnInsert": {"game_id": game_id, "user_id": game.get("user_id"), "attempts": 0, "created_at": now}},
        upsert=True)
    # A failed build is re-queued by a press, a few times only: a game that keeps
    # failing waits for a person.
    await db.watch_queue.update_one(
        {"game_id": game_id, "status": {"$nin": ["queued", "running", "done"]},
         "attempts": {"$lt": MAX_PRESSED_RETRIES}},
        {"$set": {"status": "queued", "source": "pressed", "pressed_at": now, "lease_until": None}})
    return await _state(game_id)
