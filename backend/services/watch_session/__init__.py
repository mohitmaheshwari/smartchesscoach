"""Watch the game with the coach: one session per game (docs/coach_session_engine_scope.md).

build_session() is the whole pipeline for one game: screen every position, pick
up to three stops, play their lines out, write and check the words. It takes its
engine, its natural-move source and its model call as arguments, so the worker
on Mohit's PC and (later) a server worker run the same code.
"""
from __future__ import annotations

import time
from datetime import datetime, timezone
from typing import Any, Dict

import chess.engine

from services.watch_session.picker import NaturalMoves, count_silent, game_moves, pick_stops, screen_game
from services.watch_session.writer import Ask, write_stop

SCHEMA_VERSION = 1


def build_session(game: Dict[str, Any], viewer_elo: int, natural: NaturalMoves,
                  eng: chess.engine.SimpleEngine, ask: Ask) -> Dict[str, Any]:
    """game: a `games` row with game_id, pgn and user_color. Returns the watch_sessions row."""
    t0 = time.time()
    user_color = (game.get("user_color") or "white").lower()
    moves = game_moves(game.get("pgn") or "")
    rows = screen_game(moves, viewer_elo, user_color == "white", natural, eng)
    stops, dropped = pick_stops(rows, moves, eng)
    t1 = time.time()
    written = []
    for s in stops:
        w = write_stop(s, user_color, ask)
        written.append({**s, **w})
    shown = [s for s in written if s["status"] == "passed"]
    return {
        "schema_version": SCHEMA_VERSION,
        "game_id": game["game_id"],
        "user_id": game.get("user_id"),
        "user_color": user_color,
        "viewer_elo": int(viewer_elo),
        "moves_uci": [m.uci() for m in moves],
        "status": "ready",
        "stops": written,
        "dropped": dropped,
        "counts": {"positions": len(rows), "silent": count_silent(rows), "stops": len(written),
                   "shown": len(shown), "held": len(written) - len(shown)},
        "cost_usd": round(sum(s["cost_usd"] for s in written), 4),
        "seconds": {"engine": round(t1 - t0, 1), "writer": round(time.time() - t1, 1)},
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
