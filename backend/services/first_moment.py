"""One proved moment from a new student's first game, before the rest is read.

A student who has just connected their games sits watching a page that says
"this can take a few minutes" (components/firstLesson/ReadingScene.jsx). On the
live site today that wait is 15.6s for a 30-ply game and 46.9s for a 134-ply
one, and about three quarters of it is the engine reading every position of the
game (measured 2026-12-14, four fresh accounts).

Nearly all of that is spent on moves nobody is waiting for. The moment the
coach opens on is almost always in the opening: so read the opening window
FIRST, at the same depth, with the same function, and if one moment can be
proved there, say it while the rest of the game is still being read.

Nothing here is cheaper than the full pass. Same engine, same depth, same
cp_loss arithmetic, same `first_discovery.find_moment` -- the only difference
is that it looks at the first moves before the last ones. So there is nothing
for the full pass to contradict, and `first_discovery.load_moment` keeps the
moment this found rather than re-ranking it when the rest arrives.
"""
from __future__ import annotations

import io
import logging
from typing import Any, Dict, List, Mapping, Optional

import chess
import chess.pgn

logger = logging.getLogger(__name__)

# How far into the game to look, in plies, and in this order. 24 plies is move
# twelve: past the book and into the first real decisions. A game with nothing
# provable in its first 48 plies simply waits for the full pass, as it does
# today -- the windows are bounded on purpose, because an unbounded search here
# would read the whole game twice.
WINDOWS = (24, 48)


def truncate(pgn: str, plies: int) -> Optional[str]:
    """The first `plies` plies as a game of their own, with no result claimed."""
    try:
        game = chess.pgn.read_game(io.StringIO(str(pgn or "")))
    except Exception:                                      # noqa: BLE001
        return None
    if game is None:
        return None
    moves = list(game.mainline_moves())[:plies]
    if not moves:
        return None
    out = chess.pgn.Game()
    for key, value in game.headers.items():
        out.headers[key] = value
    # It did not end here, and a Result would say it did.
    out.headers["Result"] = "*"
    node: Any = out
    for move in moves:
        node = node.add_main_variation(move)
    return str(out)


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


def read_opening(game: Mapping[str, Any], depth: int,
                 windows=WINDOWS) -> Dict[str, Any]:
    """The first moment provable in the opening of this game, with the searches
    it paid for.

    Returns {"moment": first_discovery's own internal moment or None, "table":
    the engine's searches}. The moment comes from first_discovery so the words
    and the board come from the one place that owns them; the table goes to the
    full read, which then never searches an opening position twice."""
    from services import first_discovery as fd
    from stockfish_service import analyze_game_with_stockfish

    user_color = str(game.get("user_color") or "white").lower()
    table: Dict[tuple, Any] = {}
    total = plies_in(game.get("pgn"))
    if not total:
        return {"moment": None, "table": table}
    for plies in windows:
        part = truncate(game.get("pgn"), plies)
        if not part:
            break
        # `table` is filled in place: after this it holds every position this
        # window searched, and the full read is given the same dict.
        # same_root="first_words": only the student's own moves that could be
        # this moment are scored side by side with the best move; the full read
        # scores the rest (stockfish_service.FIRST_WORDS_PAIR_FROM_CP).
        result = analyze_game_with_stockfish(part, user_color=user_color, depth=depth,
                                             seed_table=table, same_root="first_words")
        if not result or not result.get("success"):
            logger.info("[first-moment] %s: engine said no at %d plies",
                        game.get("game_id"), plies)
            break
        moves = result.get("moves") or []
        found = fd.find_moment({**game, "pgn": part},
                               observations(moves, user_color), moves)
        if found:
            return {"moment": found, "table": table}
        # That window already held the whole game. Reading it again at a wider
        # one would search the same positions and find the same nothing.
        if plies >= total:
            break
    return {"moment": None, "table": table}


def plies_in(pgn: Any) -> int:
    try:
        game = chess.pgn.read_game(io.StringIO(str(pgn or "")))
    except Exception:                                      # noqa: BLE001
        return 0
    return len(list(game.mainline_moves())) if game else 0


def publish(db, game: Mapping[str, Any], depth: int) -> Dict[str, Any]:
    """Write the moment onto the game, where the waiting page can read it.

    On the game document and not in a store of its own: it belongs to this one
    game, it is replaced by nothing, and the page already asks about this game.
    Returns {"moment": what the page will show or None, "table": the searches
    to hand the full read}."""
    from services import first_discovery as fd

    read = read_opening(game, depth)
    found = read["moment"]
    if not found:
        return {"moment": None, "table": read["table"]}
    public = fd.public_moment(game["game_id"], found)
    db.games.update_one(
        {"game_id": game["game_id"], "user_id": game["user_id"]},
        {"$set": {"first_moment": public, "first_moment_ply": int(found["ply"])}},
    )
    return {"moment": public, "table": read["table"]}
