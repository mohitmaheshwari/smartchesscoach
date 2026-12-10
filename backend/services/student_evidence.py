"""student_evidence.py -- what a student's own games prove, for the coach to say.

2026-12-09. Two questions the stored coach file cannot answer:

  * why he loses. Nothing stores a reason for a loss, but the pieces are there:
    the result, the engine's score before each of his moves, and the detectors
    trusted to plan his training. For each lost game, find the last moment he
    still stood about level; the move he played there is the one that turned it.
    If three or more of his lost games, and one in five, turned on the same
    proven thing, that is an answer. If not, there is none, and the coach says so.
  * one true example of what he is working on, so that two students with the same
    objective do not hear the same sentence.

Nothing here guesses. A turning move with no trusted detector on it, and no
piece that could be taken and was, counts as "not known". Read once per chat, a
bounded number of games, never `game_analyses`.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

import chess

from services.coach_plan_service import RESULTS_LOST_FLOOR, mover_eval, quality_id
from services.game_outcome import lost_on_time, user_lost
from services.player_coach_file import DECIDING_CP, dedupe_games
from services.player_coach_habit import EVIDENCE_GAMES, HABIT_GAMES
from services.standard_chess import without_variants

LOST_CP = -200            # he is losing from here on
MIN_LOST = 5              # fewer lost games than this say nothing either way
_VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}

_WHAT = {
    "piece_safety": "he left a piece where it could be taken.",
    "king_safety": "his king was under attack and he did not deal with it.",
    "missed_tactic": "he had something to win and missed it.",
    "time_management": "his time ran out, and he was not losing on the board.",
}
_TO_FIND = {"fork": "a fork", "pin": "a pin", "skewer": "a skewer", "mate": "a checkmate"}

_GAME = {"_id": 0, "game_id": 1, "result": 1, "user_color": 1, "termination": 1,
         "platform": 1, "platform_game_id": 1, "url": 1, "pgn": 1, "opening": 1,
         "played_at_utc": 1}
_MOVE = {"_id": 0, "game_id": 1, "ply": 1, "eval_before": 1, "cp_loss": 1, "color": 1,
         "fen_before": 1, "move_uci": 1, "missed_pattern": 1, "subtype": 1}


def _piece(board: chess.Board, square: int) -> str:
    piece = board.piece_at(square)
    return chess.piece_name(piece.piece_type) if piece else "piece"


def taken_piece(row: Mapping[str, Any], next_row: Optional[Mapping[str, Any]]) -> Optional[str]:
    """"rook on g8": a piece he left hanging and his opponent then took, for
    clearly more than he got. None when the board does not show exactly that."""
    from services.first_steps import is_hanging

    if not next_row:
        return None
    try:
        board = chess.Board(row["fen_before"])
        move = chess.Move.from_uci(row["move_uci"])
        if move not in board.legal_moves:
            return None
        me, won = board.turn, board.piece_at(move.to_square)
        board.push(move)
        after = chess.Board(next_row["fen_before"])
    except (KeyError, TypeError, ValueError):
        return None
    for square, piece in board.piece_map().items():
        if piece.color != me or piece.piece_type not in _VALUE or not is_hanging(board, square):
            continue
        taker = after.piece_at(square)
        if taker is None or taker.color == me or taker.piece_type not in _VALUE:
            continue
        net = _VALUE[piece.piece_type] - (_VALUE.get(won.piece_type, 0) if won else 0)
        if board.attackers(me, square):              # he takes back
            net -= _VALUE[taker.piece_type]
        if net >= 2:
            return f"{chess.piece_name(piece.piece_type)} on {chess.square_name(square)}"
    return None


def _topic_of(row: Mapping[str, Any]) -> Optional[str]:
    parts = str(quality_id(row) or "").split(":")
    return parts[1] if len(parts) == 3 and parts[1] in _WHAT else None


def _detail(row: Mapping[str, Any], topic: str, taken: Optional[str] = None) -> str:
    """One thing that happened, in words, read off the position."""
    try:
        board = chess.Board(row["fen_before"])
        move = chess.Move.from_uci(row["move_uci"])
        san = board.san(move)
    except (KeyError, TypeError, ValueError, AssertionError):
        return ""
    in_one = f"In one of his games, with {'White' if board.turn == chess.WHITE else 'Black'}, "
    if topic == "piece_safety":
        where = taken or f"{_piece(board, move.from_square)} on {chess.square_name(move.to_square)}"
        return f"{in_one}his {where} could be taken" + (", and it was." if taken else ".")
    if topic == "missed_tactic":
        there = _TO_FIND.get(str(row.get("subtype") or "").replace("missed_", ""), "something")
        return f"{in_one}there was {there} to find and he played {san}."
    if topic == "king_safety":
        return f"{in_one}his king was under attack and he played {san}."
    return ""


def _turning_move(rows: Sequence[Mapping[str, Any]], color: str) -> Optional[int]:
    """Index of the move after which he never stood level again, or None."""
    evals = [mover_eval(r.get("eval_before"), color) for r in rows]
    if not evals or any(e is None for e in evals):
        return None
    last = max((i for i, e in enumerate(evals) if e >= RESULTS_LOST_FLOOR), default=None)
    if last is None or last + 1 >= len(evals) or evals[last + 1] > LOST_CP:
        return None
    return last if (rows[last].get("cp_loss") or 0) >= DECIDING_CP else None


def _ran_out_of_time(game: Mapping[str, Any], rows: Sequence[Mapping[str, Any]]) -> bool:
    """He lost on the clock in a game he was not losing."""
    if not lost_on_time(game) or not rows:
        return False
    before = mover_eval(rows[-1].get("eval_before"), game.get("user_color") or "white")
    return before is not None and before - (rows[-1].get("cp_loss") or 0) > LOST_CP


def turning_points(games: Sequence[Mapping[str, Any]],
                   rows: Mapping[str, Sequence[Mapping[str, Any]]],
                   ) -> Tuple[List[Mapping[str, Any]], Dict[str, List[Tuple[Optional[Mapping[str, Any]], str]]]]:
    """(his lost games, {topic: (the move that turned it, that move in words)}).

    The ONE place that decides what a loss turned on. `losses` answers Coach
    Chat from it and services.journey draws its boards from the same rows, so
    the two surfaces can never give a student different answers. A game lost on
    the clock has no turning move, so its row is None.
    """
    lost = [g for g in games if user_lost(g)]
    found: Dict[str, List[Tuple[Optional[Mapping[str, Any]], str]]] = defaultdict(list)
    for game in lost:
        moves = rows.get(game["game_id"]) or []
        if _ran_out_of_time(game, moves):
            found["time_management"].append((moves[-1] if moves else None, ""))
            continue
        i = _turning_move(moves, game.get("user_color") or "white")
        if i is None:
            continue
        topic, taken = _topic_of(moves[i]), taken_piece(moves[i], moves[i + 1])
        if taken:                                # what the board shows comes first
            topic = "piece_safety"
        if topic:
            found[topic].append((moves[i], _detail(moves[i], topic, taken)))
    return lost, found


def one_cause(lost: Sequence[Mapping[str, Any]],
              found: Mapping[str, List[Tuple[Optional[Mapping[str, Any]], str]]],
              ) -> Optional[Tuple[str, List[Tuple[Optional[Mapping[str, Any]], str]]]]:
    """(topic, its turning moves) when one thing really is the answer, else None.

    Three games and one in five. Both callers use this, so neither can be
    stricter than the other about the same student.
    """
    if len(lost) < MIN_LOST or not found:
        return None
    topic, items = max(found.items(), key=lambda kv: len(kv[1]))
    if len(items) >= EVIDENCE_GAMES and len(items) * 5 >= len(lost):
        return topic, items
    return None


def losses(games: Sequence[Mapping[str, Any]],
           rows: Mapping[str, Sequence[Mapping[str, Any]]]) -> Optional[Dict[str, Any]]:
    """What his lost games turned on. `games` newest first, all read."""
    lost, found = turning_points(games, rows)
    if len(lost) < MIN_LOST:
        return None
    out: Dict[str, Any] = {"window": len(games), "lost": len(lost), "cause": None}
    got = one_cause(lost, found)
    if got:
        topic, items = got
        out["cause"] = {"topic": topic, "in_games": len(items), "what": _WHAT[topic],
                        "detail": items[0][1]}
    return out


def own_games(games: Sequence[Mapping[str, Any]],
              rows: Mapping[str, Sequence[Mapping[str, Any]]]) -> Dict[str, Dict[str, Any]]:
    """Per objective: in how many of his games it came up, and the newest time."""
    out: Dict[str, Dict[str, Any]] = {}
    for game in games:
        seen: set = set()
        for row in rows.get(game["game_id"]) or []:
            topic = _topic_of(row)
            if topic is None:
                continue
            detail = _detail(row, topic)
            if not detail:
                continue
            entry = out.setdefault(topic, {"in_games": 0, "of_games": len(games),
                                           "detail": detail})
            if topic not in seen:
                seen.add(topic)
                entry["in_games"] += 1
    flagged = sum(lost_on_time(g) for g in games)
    if flagged:
        out["time_management"] = {
            "in_games": flagged, "of_games": len(games),
            "detail": "In one of his games, his time ran out."}
    return out


async def read_evidence(db: Any, user_id: str) -> Dict[str, Any]:
    """{"losses", "own_games"} from his newest games that have been read."""
    games = await db.games.find(
        {"user_id": user_id, "is_analyzed": True}, _GAME,
    ).sort("played_at_utc", -1).limit(HABIT_GAMES + 10).to_list(None)
    games = [g for g in dedupe_games(without_variants(games))
             if g.get("platform") not in ("coach", "chessguru")][:HABIT_GAMES]
    if not games:
        return {}
    ids = [g["game_id"] for g in games]
    # Every move of a lost game; of the others, only what went wrong.
    lost = [g["game_id"] for g in games if user_lost(g)]
    found = await db.move_observations.find(
        {"user_id": user_id, "$or": [
            {"game_id": {"$in": lost}},
            {"game_id": {"$in": ids}, "missed_pattern": {"$ne": None}}]}, _MOVE).to_list(None)
    return evidence_from(games, found)


def evidence_from(games: Sequence[Mapping[str, Any]],
                  found: Iterable[Mapping[str, Any]]) -> Dict[str, Any]:
    color = {g["game_id"]: g.get("user_color") for g in games}
    rows: Dict[str, List[Mapping[str, Any]]] = defaultdict(list)
    for row in found:
        if row.get("color") in (None, color.get(row.get("game_id"))):
            rows[row["game_id"]].append(row)
    for moves in rows.values():
        moves.sort(key=lambda r: r.get("ply") or 0)
    out: Dict[str, Any] = {}
    why = losses(games, rows)
    if why:
        out["losses"] = why
    mine = own_games(games, rows)
    if mine:
        out["own_games"] = mine
    return out
