"""One proved moment from a new student's first game, said the instant the
engine has read it.

A student who has just connected sits watching a page while the game is
analysed (components/firstLesson/ReadingScene.jsx). The page says true things
from its first paint -- how many games arrived, which one is first, that it is
waiting its turn -- but the coach has nothing to say until the engine has read
the moves.

The engine pass IS the wait. Everything the worker does after it -- cognitive
gaps, the story, the tags, the caption version -- took 3.7 to 7.4 seconds on
the five first games measured on prod on 2026-12-14, with the student watching
through all of it. So the moment is published the moment the engine returns,
and the rest of the pipeline takes as long as it needs.

This used to read the first 24 plies, then the first 48, ahead of the full
pass, and say whatever it could prove there. Measured on 2026-12-14 over 16 of
a real student's own games, the moment was inside the first 24 plies in 2 of
them and inside 48 in 9; and on a game where the opening proved nothing, the
extra pass cost 44% more engine time than one pass over the whole game (four
alternating runs, same PGN, four engines both ways). It was paying most of the
analysis to answer two games in sixteen, so it is gone.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Mapping, Optional

logger = logging.getLogger(__name__)


def observations(moves: List[Mapping[str, Any]], user_color: str) -> List[Dict[str, Any]]:
    """`move_observations` rows, from what the engine just returned.

    Only the fields find_moment reads. The colour is the student's because
    these are the student's own moves: analyze_game_with_stockfish keeps the
    opponent's in a separate list."""
    return [{"fen_before": m["fen_before"],
             "cp_loss": m.get("cp_loss") or 0,
             "eval_before": m.get("eval_before"),
             "eval_after": m.get("eval_after"),
             "color": user_color}
            for m in moves or () if m.get("fen_before")]


def publish_from_moves(db, game: Mapping[str, Any],
                       moves: List[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """Say the moment the instant the engine has read the game.

    The engine pass is the wait. Everything the worker does after it --
    cognitive gaps, the story, the tags, the caption version -- took 3.7 to
    7.4 seconds on the five first games measured on prod on 2026-12-14, and
    the student is watching the page through all of it. `moves` already holds
    every field find_moment reads, so the moment can be said here and the rest
    can take as long as it needs.

    Returns the page's copy, or None when this game has nothing provable.
    """
    from services import first_discovery as fd

    user_color = str(game.get("user_color") or "white").lower()
    # find_moment takes the observations and the engine rows. Both are the
    # student's own moves: analyze_game_with_stockfish returns those as
    # "moves" and keeps the opponent's in a list of their own.
    rows = list(moves or ())
    found = fd.find_moment(game, observations(rows, user_color), rows)
    if not found:
        return None
    public = fd.public_moment(game["game_id"], found)
    db.games.update_one(
        {"game_id": game["game_id"], "user_id": game["user_id"]},
        {"$set": {"first_moment": public, "first_moment_ply": int(found["ply"])}},
    )
    return public
