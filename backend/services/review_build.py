"""Who is building a game's review cards, and what happens when nobody finishes.

The game page builds a saved game's cards again whenever the card version goes
up. It used to clear the old cards, set a plain "generating" mark, and start.
A restart in the middle (every deploy is one) left the mark behind with nobody
working, and the student saw "your coach is going through every move" for ever.

The rules, all kept on the game's own analysis row:
- One step claims the build, so two opens together start one build.
- A claim carries its time. An old one is dead and the next open takes over.
  The old plain mark has no time and is not read at all, so the games it left
  stuck are built when they are next opened.
- Only the claim's holder may save. A build that was overtaken changes nothing.
- A build that failed is not started again by a page that is only waiting. The
  student is told, and can ask again.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Mapping, Optional, Tuple

BUILD = "decryption_v5_build"
FAILED = "decryption_v5_failed"
PLAN_TRIED = "decryption_v5_plan_tried"
# About 4 seconds a game on a quiet PC (measured 2026-12-20 over 466 games);
# the page itself promises "a minute".
ALIVE_FOR = timedelta(minutes=3)
# A build that dies this often without failing is taking the server with it.
MOST_TRIES = 3

BUILDING_WORDS = "Your coach is analyzing every move. This takes about 45 seconds..."
FAILED_WORDS = (
    "I could not finish this review. Your game is safe. "
    "Please try again in a moment."
)

_running: set = set()


def keep(task) -> None:
    """Hold a running build. asyncio keeps only a weak reference to a task,
    so one nobody holds can be thrown away half way."""
    _running.add(task)
    task.add_done_callback(_running.discard)


def cards_are_current(analysis: Optional[Mapping[str, Any]]) -> bool:
    """May anything quote this game's saved cards? Old ones stay on the row
    until their replacements are saved, so "there are cards" is not enough."""
    from services.game_decryption_v5_service import V5_COACHING_VERSION

    analysis = analysis or {}
    return bool(analysis.get("decryption_v5_data")) and (
        (analysis.get("decryption_v5_version") or 0) >= V5_COACHING_VERSION)


def _alive(build: Mapping[str, Any], version: int, now: datetime) -> bool:
    try:
        started = datetime.fromisoformat(str(build["started_at"]))
    except (KeyError, ValueError):
        return False
    return bool(build.get("token")) and build.get("version") == version and (
        now - started < ALIVE_FOR)


async def claim(
    db, game_id: str, version: int, *, again: bool = False,
    now: Optional[datetime] = None,
) -> Tuple[str, Optional[str]]:
    """("mine", token), ("building", None) or ("failed", None).

    `again`: the student pressed "Try again" after a failure.
    """
    now = now or datetime.now(timezone.utc)
    row = await db.game_analyses.find_one(
        {"game_id": game_id}, {"_id": 0, BUILD: 1, FAILED: 1}) or {}
    build = row.get(BUILD) or {}
    if _alive(build, version, now):
        return "building", None
    if not again:
        if (row.get(FAILED) or {}).get("version") == version:
            return "failed", None
        if build.get("version") == version and build.get("tries", 0) >= MOST_TRIES:
            await failed(db, game_id, build.get("token"), version)
            return "failed", None
    tries = build.get("tries", 0) if build.get("version") == version and not again else 0
    token = uuid.uuid4().hex
    won = await db.game_analyses.update_one(
        # Only if the claim is still the one just read (None: there was none).
        {"game_id": game_id, f"{BUILD}.token": build.get("token")},
        {"$set": {BUILD: {"token": token, "version": version, "tries": tries + 1,
                          "started_at": now.isoformat()}},
         "$unset": {FAILED: "", "decryption_v5_generating": ""}},
    )
    return ("mine", token) if won.modified_count else ("building", None)


async def save(db, game_id: str, token: str, fields: Dict[str, Any],
               unset: Tuple[str, ...] = ()) -> bool:
    """Save the new cards and end the claim. False: somebody newer has it."""
    done = await db.game_analyses.update_one(
        {"game_id": game_id, f"{BUILD}.token": token},
        {"$set": fields, "$unset": {name: "" for name in (BUILD, FAILED, *unset)}},
    )
    return bool(done.modified_count)


async def failed(db, game_id: str, token: Optional[str], version: int) -> None:
    await db.game_analyses.update_one(
        {"game_id": game_id, f"{BUILD}.token": token},
        {"$set": {FAILED: {"version": version,
                           "at": datetime.now(timezone.utc).isoformat()}},
         "$unset": {BUILD: ""}},
    )


async def build_for_saving(db, game_id: str) -> Tuple[Optional[list], Optional[Dict[str, Any]]]:
    """(cards, update) for a script that rebuilds a game's saved cards.

    Built the way the game page builds them (routes/coach.py): as the game's
    owner, with its game id (or the hand-written captions are skipped and then
    written over), with the opponent's moves, with no learning writes (a
    rebuild would count every lesson as shown again) and no model. `update`
    is the game_analyses update: the cards, their version and time, and the
    plan that quotes them, or the old plan taken away.

    (None, None) when the game, its analysis, its PGN or its moves are missing.
    """
    from services.game_decryption_v5_service import (
        V5_COACHING_VERSION,
        generate_game_decryption_v5,
    )

    game = await db.games.find_one(
        {"game_id": game_id},
        {"_id": 0, "pgn": 1, "user_color": 1, "user_plays_as": 1, "user_id": 1})
    analysis = await db.game_analyses.find_one(
        {"game_id": game_id}, {"_id": 0, "stockfish_analysis": 1, "user_id": 1})
    if not game or not analysis:
        return None, None
    sf = analysis.get("stockfish_analysis") or {}
    moves = sf.get("move_evaluations") or []
    if not game.get("pgn") or not moves:
        return None, None
    plan: Dict[str, Any] = {}
    cards = await generate_game_decryption_v5(
        game["pgn"],
        game.get("user_color") or game.get("user_plays_as") or "white",
        moves,
        analysis.get("user_id") or game.get("user_id") or "",
        db,
        game_id=game_id,
        opponent_move_evaluations=sf.get("opponent_move_evaluations") or [],
        game_teaching_plan_output=plan,
        persist_learning_side_effects=False,
        allow_llm_polish=False,
    )
    if not cards:
        return cards, None
    update: Dict[str, Any] = {"$set": {
        "decryption_v5_data": cards,
        "decryption_v5_version": V5_COACHING_VERSION,
        "decryption_v5_generated_at": datetime.now(timezone.utc).isoformat(),
    }}
    if plan:
        update["$set"]["game_teaching_plan"] = plan
    else:
        update["$unset"] = {"game_teaching_plan": ""}
    return cards, update
