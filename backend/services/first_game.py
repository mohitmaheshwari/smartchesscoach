"""The first game a new student sees: which one, and how it gets to the front.

One place, because two requests choose it. POST /import-games runs first and
decides which game the analysis workers pick up; POST /journey/first-aha then
opens that game. When they chose separately, the import queued thirty equal
games, the workers took whichever landed first, and the game the student was
waiting for sat behind a whole other analysis (2026-12-09: 201s of a 541s wait).
"""
from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any, List, Mapping, Optional

from services.game_outcome import user_lost

# Above everything else in analysis_queue (a first sync's games sit at 20..30,
# live games at 10). The worker also writes this game's captions faster.
FIRST_GAME_PRIORITY = 100

_REACHED_MOVE_TEN = re.compile(r"(?:^|\s)10\.")


def _day(game: Mapping[str, Any]) -> str:
    return str(game.get("date_played") or "").replace(".", "-")[:10]


def rank_first_games(games: List[Mapping[str, Any]]) -> List[Mapping[str, Any]]:
    """Newest loss first, then the older losses, then the rest, newest first.

    Games of the same day keep the order they came in (both importers are
    newest-first)."""
    newest = sorted(games, key=_day, reverse=True)
    return [g for g in newest if user_lost(g)] + [g for g in newest if not user_lost(g)]


def is_real_game(pgn: Any) -> bool:
    """Did it reach move ten? A walk-out after three moves teaches nothing."""
    moves = re.split(r"\n\s*\n", str(pgn or "").replace("\r", "").strip())[-1]
    return bool(_REACHED_MOVE_TEN.search(moves))


def pick_first_game(games: List[Mapping[str, Any]]) -> Optional[Mapping[str, Any]]:
    """The game to open on, from games that carry their PGN."""
    ranked = rank_first_games(games)
    return next((g for g in ranked if is_real_game(g.get("pgn"))),
                ranked[0] if ranked else None)


def queue_row(game: Mapping[str, Any], user_id: str, priority: int) -> dict:
    return {
        "game_id": game["game_id"],
        "user_id": user_id,
        "pgn": game.get("pgn", ""),
        "user_color": game.get("user_color", "white"),
        "status": "pending",
        "queued_at": datetime.now(timezone.utc).isoformat(),
        "attempts": 0,
        "priority": priority,
    }


async def choose_stored_first_game(db, user_id: str) -> Optional[dict]:
    """pick_first_game over what the database holds, reading few PGNs."""
    games = await db.games.find(
        {"user_id": user_id},
        {"_id": 0, "game_id": 1, "date_played": 1, "result": 1, "user_color": 1},
    ).to_list(None)
    ranked = rank_first_games(games)
    for game in ranked[:20]:
        stored = await db.games.find_one(
            {"game_id": game["game_id"]}, {"_id": 0, "pgn": 1}) or {}
        if is_real_game(stored.get("pgn")):
            return {**game, "pgn": stored["pgn"]}
    return dict(ranked[0]) if ranked else None


async def put_at_front(db, game: Mapping[str, Any], user_id: str) -> None:
    """Make this the next game analysed, and never queue it a second time."""
    game_id = game["game_id"]
    bumped = await db.analysis_queue.update_one(
        {"game_id": game_id, "status": "pending"},
        {"$set": {"priority": FIRST_GAME_PRIORITY,
                  "updated_at": datetime.now(timezone.utc)}})
    if bumped.matched_count:
        return
    # A worker may already have it. Adding a row then would analyse the game
    # twice, and the second run would overwrite the page while it is read.
    if await db.analysis_queue.find_one(
            {"game_id": game_id, "status": {"$in": ["pending", "processing"]}}, {"_id": 1}):
        return
    if await db.game_analyses.find_one({"game_id": game_id}, {"_id": 1}):
        return
    await db.analysis_queue.insert_one(queue_row(game, user_id, FIRST_GAME_PRIORITY))
