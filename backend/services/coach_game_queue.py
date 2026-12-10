"""Finished coach games, waiting for an analysis worker to go through them.

Reading every move of a game takes seconds of pure thinking. Done in the
website it froze every student's pages, and on a thread of its own it still
left them seventy times slower, because the two share one core (2026-12-10).
So the website keeps the game and leaves a note here, and a worker does it.

The note is in the database, so nothing is lost when either one restarts: the
claim is only a lease, and a note nobody finished is there to be taken again.
Not analysis_queue: every row there is a game to be read by the engine, and is
counted on the students' own pages as one.
"""
from __future__ import annotations

import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone
from typing import Any

logger = logging.getLogger(__name__)

LEASE = timedelta(minutes=10)
MAX_TRIES = 3


def _now() -> datetime:
    return datetime.now(timezone.utc)


async def leave_for_worker(
    db: Any, session_id: str, user_id: str, *, in_seconds: int = 0,
) -> None:
    """Ask for a finished game to be gone through, once it is ready to be."""
    await db.coach_game_queue.update_one(
        {"_id": session_id},
        {"$set": {"user_id": user_id, "tries": 0,
                  "ready_at": _now() + timedelta(seconds=in_seconds)}},
        upsert=True,
    )


def _claim(db: Any):
    from pymongo import ReturnDocument

    return db.coach_game_queue.find_one_and_update(
        {"ready_at": {"$lte": _now()}, "tries": {"$lt": MAX_TRIES}},
        {"$set": {"ready_at": _now() + LEASE}, "$inc": {"tries": 1}},
        sort=[("ready_at", 1)],
        return_document=ReturnDocument.AFTER,
    )


async def _go_through(session_id: str, user_id: str) -> None:
    from motor.motor_asyncio import AsyncIOMotorClient
    from routes.coach_play import _promote_session_to_game

    client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    try:
        await _promote_session_to_game(
            client[os.environ.get("DB_NAME", "chess_coach")],
            session_id, user_id, go_through=True,
        )
    finally:
        client.close()


def go_through_one(db: Any) -> bool:
    """Take one waiting game, if there is one. True when there was."""
    note = _claim(db)
    if not note:
        return False
    try:
        asyncio.run(_go_through(note["_id"], note["user_id"]))
        # Not if it has been asked for again in the meantime.
        db.coach_game_queue.delete_one({"_id": note["_id"], "ready_at": note["ready_at"]})
        logger.info("[COACH GAME] gone through: %s", note["_id"][:8])
    except Exception:                                         # noqa: BLE001
        logger.exception("[COACH GAME] %s failed, try %s of %s",
                         note["_id"][:8], note["tries"], MAX_TRIES)
    return True
