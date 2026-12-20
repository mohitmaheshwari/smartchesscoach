"""One proved moment from a new student's first game, shown before the whole
game is read.

A student who has just connected sits watching a page while the game is
analysed (components/firstLesson/ReadingScene.jsx). The page says true things
from its first paint, but the coach has nothing to say about their game until
the engine has read it -- and the full read is the wait.

So before the full read, a quick look (every position once, at QUICK_DEPTH)
picks CANDIDATES moves -- the ones the review's own picker would choose on the
quick numbers, then the costliest -- and only those are searched at the
analysis depth. first_discovery.find_moment then picks the moment from those
checked moves alone, so every number it stands on comes from the full-depth
search, never from the quick look. The review later opens on the same move
(first_discovery.load_moment keeps first_moment_ply).

Why not a quick review that the deep one replaces: measured 2026-12-18 on 24
cohort games, a depth-12 look changed "mistake or worse" on 34 of 88 moves and
the costliest move in 8 of 24 games. The quick look is only trusted to FIND:
the costliest move by the full read was in its top 3 in 17 of 19 games, and
13 of 13 losses of 300 cp or more were.

Time, same 24 games, 4 engines, one PC: quick look 1.3 s, the check of 3
moves 5.6 s (medians; worst 2.0 s and 7.7 s).

docs: chessguru_tasks/FAST_FIRST_WORDS_scope.md, change 2.
"""
from __future__ import annotations

import io
import logging
from typing import Any, Dict, List, Mapping, Optional

import chess
import chess.pgn

logger = logging.getLogger(__name__)

QUICK_DEPTH = 12
CANDIDATES = 3


def observations(moves: List[Mapping[str, Any]], user_color: str) -> List[Dict[str, Any]]:
    """`move_observations` rows: only the fields find_moment reads."""
    return [{"fen_before": m["fen_before"],
             "cp_loss": m.get("cp_loss") or 0,
             "eval_before": m.get("eval_before"),
             "eval_after": m.get("eval_after"),
             "color": user_color}
            for m in moves or () if m.get("fen_before")]


def publish_from_moves(db, game: Mapping[str, Any],
                       moves: List[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """Save the moment find_moment picks from these rows on the game.

    Returns the page's copy, or None when nothing in them is provable."""
    from services import first_discovery as fd

    user_color = str(game.get("user_color") or "white").lower()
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


def _white_cp(info: Optional[Mapping[str, Any]], best_convention: bool) -> Optional[int]:
    """White's score from one search, as the analysis stores it."""
    import stockfish_service as sf

    if not info or info.get("score") is None:
        return None
    sc = info["score"].white()
    if sc.is_mate():
        return (10000 if sc.mate() > 0 else -10000) if best_convention else sf._mate_cp(sc.mate())
    return sc.score()


def _loss(table, before: str, after: str, depth: int, is_white: bool) -> Optional[int]:
    """Best move's score minus the score after the move, for the mover."""
    import stockfish_service as sf

    best = _white_cp(table.get((before, depth, 1)), True)
    cur = _white_cp(table.get((after, depth, 1)), False)
    if best is None or cur is None:
        return None
    sign = 1 if is_white else -1
    return max(0, sf._clamp_eval(sign * best) - sf._clamp_eval(sign * cur))


def _candidates(pgn: str, user_color: str, looks: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """The moves to check at full depth, CANDIDATES of them.

    First the ones the review's own picker would choose on the quick numbers,
    in its order: find_moment wants the first move that changed the game and
    can be proved on the board, which is often not the costliest. Then, if
    there is room, the costliest of the rest. Measured 2026-12-18 on 24 cohort
    games: checking only the 3 costliest showed a moment in 6 of the 11 games
    where the review opens on one."""
    from services import first_discovery as fd

    game = {"pgn": pgn, "user_color": user_color}
    by_fen = {fd._key(c["before"]): c for c in looks}
    chosen: List[Dict[str, Any]] = []
    pool = [c["row"] for c in looks]
    while pool and len(chosen) < CANDIDATES:
        found = fd.find_moment(game, observations(pool, user_color), pool)
        if not found:
            break
        key = fd._key(found["before"].fen())
        chosen.append(by_fen[key])
        pool = [r for r in pool if fd._key(r["fen_before"]) != key]
    for c in sorted(looks, key=lambda x: -x["loss"]):
        if len(chosen) >= CANDIDATES:
            break
        if c not in chosen:
            chosen.append(c)
    return chosen


def quick_rows(pgn: str, user_color: str, *, depth: Optional[int] = None,
               workers: Optional[int] = None) -> List[Dict[str, Any]]:
    """The student's worst-looking moves, each searched at the analysis depth.

    Rows carry what find_moment reads: fen_before, cp_loss, eval_before and
    eval_after (White's side, as the analysis stores them) and best_move (SAN),
    all from the full-depth search."""
    import stockfish_service as sf

    depth = depth or sf.DEFAULT_DEPTH
    workers = workers or sf.STOCKFISH_PREFETCH_WORKERS
    path = sf.ANALYSIS_STOCKFISH_PATH
    played = chess.pgn.read_game(io.StringIO(str(pgn or "")))
    if played is None:
        return []
    me = str(user_color or "white").lower() != "black"
    board = played.board()
    plies = []
    for move in played.mainline_moves():
        before, mover_white = board.fen(), board.turn == chess.WHITE
        board.push(move)
        plies.append((before, board.fen(), move, mover_white, board.is_checkmate()))
    if not plies:
        return []

    positions = [plies[0][0]] + [after for _, after, _, _, _ in plies]
    quick = sf._run_searches([(f, QUICK_DEPTH, 1) for f in positions], workers, path)
    looks = []
    for before, after, move, mover_white, mate in plies:
        if mover_white != me or mate:
            continue
        info = quick.get((before, QUICK_DEPTH, 1))
        if not info or not info.get("pv") or info["pv"][0] == move:
            continue
        loss = _loss(quick, before, after, QUICK_DEPTH, mover_white)
        if loss:
            looks.append({"loss": loss, "before": before, "after": after, "move": move,
                          "white": mover_white,
                          "row": {"fen_before": before, "cp_loss": loss,
                                  "eval_before": _white_cp(info, False),
                                  "eval_after": _white_cp(quick.get((after, QUICK_DEPTH, 1)), False),
                                  "best_move": chess.Board(before).san(info["pv"][0])}})
    picked = _candidates(pgn, user_color, looks)
    if not picked:
        return []

    deep = sf._run_searches(
        [j for c in picked for j in ((c["before"], depth, 1), (c["after"], depth, 1))], workers, path)
    pairs = []
    for c in picked:
        info = deep.get((c["before"], depth, 1))
        if info and info.get("pv") and info["pv"][0] != c["move"]:
            pairs.append((c["before"], depth, 2, (info["pv"][0].uci(), c["move"].uci())))
    deep.update(sf._run_searches(pairs, workers, path))

    rows = []
    for c in picked:
        before, after, move, mover_white = c["before"], c["after"], c["move"], c["white"]
        info = deep.get((before, depth, 1))
        if not info or not info.get("pv"):
            continue
        best = info["pv"][0]
        loss = 0
        if best != move:
            pair = (before, depth, 2, (best.uci(), move.uci()))
            loss = (sf.same_root_cp_loss(sf._pair_scores(deep[pair], best, move), mover_white)
                    if pair in deep else None)
            if loss is None:
                loss = _loss(deep, before, after, depth, mover_white)
        rows.append({"fen_before": before,
                     "cp_loss": int(loss or 0),
                     "eval_before": _white_cp(info, False),
                     "eval_after": _white_cp(deep.get((after, depth, 1)), False),
                     "best_move": chess.Board(before).san(best)})
    return rows


def publish_quick(db, game: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """Find, check and save one moment before the full read. None when nothing
    among the checked moves is provable; the page then stays as it was."""
    return publish_from_moves(db, game, quick_rows(game.get("pgn") or "",
                                                   str(game.get("user_color") or "white")))
