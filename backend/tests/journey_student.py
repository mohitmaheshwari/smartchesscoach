"""A made-up student for the journey tests: thirty whole games of legal chess.

Two weak players were set against each other and the games kept in
fixtures/journey_student_games.json. The rows are built again here, and the
loose pieces come from the detector the live deriver uses, so the tests read
what production would have stored. The student was given habits on purpose: he
plays e4 and answers e4 with e5, and about a third of his big mistakes come on
moves he played in a second or two.
"""
from __future__ import annotations

import functools
import json
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Tuple

import chess
import chess.pgn

from services.destination_safety_detector import derive_destination_safety_exact

_SEEN = {"r": "responded_to_threat", "i": "ignored_opponent_threat", "p": "punished_opponent_blunder",
         "m": "missed_opponent_blunder"}


def _game(n: int, kept: Dict[str, Any]) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    board, mine, rows = chess.Board(), iter(kept["mine"]), []
    me = chess.WHITE if kept["color"] == "white" else chess.BLACK
    for san in kept["moves"].split():
        move = board.parse_san(san)
        if board.turn == me:
            loss, before, spent, left, best, reply, seen = next(mine)
            after = board.copy()
            after.push(move)
            fact = derive_destination_safety_exact({
                "fen_before": board.fen(), "move_uci": move.uci(), "cp_loss": loss,
                "pv_after_played": [after.san(chess.Move.from_uci(reply))] if reply else []})
            rows.append({
                "game_id": f"g{n}", "ply": board.ply() + 1, "move_number": board.fullmove_number,
                "color": kept["color"], "fen_before": board.fen(), "move_san": san, "move_uci": move.uci(),
                "cp_loss": loss, "eval_before": before, "time_spent_seconds": spent, "time_left_seconds": left,
                "was_castle": board.is_castling(move), "was_capture": board.is_capture(move),
                "was_forcing": board.is_capture(move) or board.gives_check(move),
                "destination_safety_exact": fact, "best_san": best,
                "missed_pattern": "piece_safety" if fact["fires"] else None,
                "subtype": "destination_safety_exact" if fact["fires"] else None,
                **{name: letter in seen for letter, name in _SEEN.items()}})
        board.push(move)
    white, black = kept["ratings"]
    return ({"game_id": f"g{n}", "user_id": "u1", "result": kept["result"], "user_color": kept["color"],
             "termination": kept["how"], "platform": "lichess", "platform_game_id": f"p{n}",
             "pgn": str(chess.pgn.Game.from_board(board)), "played_at_utc": datetime.fromisoformat(kept["played_at"]),
             "is_analyzed": True, "white_rating": white, "black_rating": black}, rows)


@functools.lru_cache(maxsize=4)
def student(games: int = 30) -> Tuple[List[Dict[str, Any]], Dict[str, List[Dict[str, Any]]]]:
    """(games newest first, {game_id: rows}). Treat as read-only."""
    kept = json.loads((Path(__file__).parent / "fixtures" / "journey_student_games.json").read_text())
    made = [_game(n, g) for n, g in enumerate(kept[:games])]
    return [g for g, _ in made], {g["game_id"]: r for g, r in made}
