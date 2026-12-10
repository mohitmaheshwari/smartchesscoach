"""May this person open this game?

The one check for a route that is handed a game id. A stored analysis can be
read by game id alone, and anyone signed in can send any id, so a route calls
this before it reads or writes anything.

The student who played the game may, and so may a reviewer
(services/access_scope.py). An academy coach opens a student's game through
routes/academy_games.py instead.
"""
from __future__ import annotations

from typing import Any

from fastapi import HTTPException

from services.access_scope import user_scope_filter


async def require_game_access(db: Any, user: Any, game_id: str) -> None:
    """404 unless `user` may open the game.

    Somebody else's game and no game at all get the same answer, so a guessed
    id tells a stranger nothing.
    """
    game = await db.games.find_one(
        {"game_id": game_id, **user_scope_filter(user)},
        {"_id": 0, "game_id": 1},
    )
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
