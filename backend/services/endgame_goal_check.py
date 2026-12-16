"""Does a move keep the goal of an endgame exercise? (Step 8A, 16 Dec 2026)

An endgame lesson position has one written move (`correct_move_san`), but the
goal of the exercise is the RESULT: a win stays a win, a draw stays a draw.
Kings Face Off, position 1 (`8/4k3/8/8/4K3/4P3/8/8 w`): Kd5 is written, and
Kf5 and Ke5 win too (Syzygy). Before this, only Kd5 was accepted, and a
student who played Kf5 was told about Kf3, a move they never played.

`teaching_engine.process_endgame_move` asks the exact tablebase first
(`exact_endgame_service.probe_configured_fathom`). On a server where it is not
configured, it asks here: one fixed-depth engine read per move, one thread, a
cleared hash before each read.

THE THRESHOLDS ARE MEASURED, NOT CHOSEN BY FEEL
-----------------------------------------------
Every legal move of every lesson position in
`data/coaching/endgame_theory_tree.json` with five men or fewer (46
positions, 617 moves) was read at depth 20 this way and compared with the
Syzygy 3-4-5 tables (16 Dec 2026, Stockfish 17.1):

    tablebase draws    scored -33 .. +39 cp
    tablebase wins     scored mate, or +430 cp and up
    tablebase losses   scored mate, or -428 cp and down

So WIN_CP = 300 sits 130 cp under the lowest win and 261 cp over the highest
draw, and DRAW_CP = 50 sits 378 cp inside the nearest win or loss. With these,
617 of 617 moves were classed the same as the tablebase, 0 wrongly.

Positions with more than five men have no tablebase here to check against, so
this module does not judge them (MAX_MEN): those keep the written move only.

A move that wins by a different path is accepted even if it is slower. When
the written move delivers checkmate, only a checkmate counts: there the goal
of the exercise is the mate itself.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, Optional

import chess
import chess.engine

logger = logging.getLogger(__name__)

GOAL_DEPTH = 20
WIN_CP = 300
DRAW_CP = 50
MAX_MEN = 5

WIN, DRAW, LOSS = "win", "draw", "loss"
_RANK = {LOSS: 0, DRAW: 1, WIN: 2}


def outcome_of(score: Optional[chess.engine.PovScore], mover: chess.Color) -> Optional[str]:
    """win / draw / loss for `mover`, or None when the score is not clear."""
    if score is None:
        return None
    pov = score.pov(mover)
    if pov.is_mate():
        mate = pov.mate()
        return WIN if (mate is not None and mate > 0) else LOSS
    cp = pov.score()
    if cp is None:
        return None
    if cp >= WIN_CP:
        return WIN
    if cp <= -WIN_CP:
        return LOSS
    if abs(cp) <= DRAW_CP:
        return DRAW
    return None


def _outcome_after(board: chess.Board, move: chess.Move, engine, depth: int) -> Optional[str]:
    after = board.copy(stack=False)
    after.push(move)
    if after.is_checkmate():
        return WIN
    if after.is_stalemate() or after.is_insufficient_material():
        return DRAW
    info = engine.analyse(board, chess.engine.Limit(depth=depth),
                          root_moves=[move], game=object())
    return outcome_of(info.get("score"), board.turn)


def judge_with_engine(fen: str, played_uci: str, written_uci: str, engine,
                      depth: int = GOAL_DEPTH) -> Dict[str, Any]:
    """Does `played` keep the goal the written move reaches?

    {"keeps_goal": bool|None, "goal": win/draw/None, "played": outcome,
     "reason": short code}. keeps_goal is None when it cannot be told: the
    caller then keeps the written move only (never a correct verdict from
    missing evidence)."""
    try:
        board = chess.Board(fen)
        played = chess.Move.from_uci(played_uci)
        written = chess.Move.from_uci(written_uci)
    except ValueError:
        return {"keeps_goal": None, "goal": None, "played": None, "reason": "invalid_input"}
    if played not in board.legal_moves or written not in board.legal_moves:
        return {"keeps_goal": None, "goal": None, "played": None, "reason": "illegal_move"}
    after_written = board.copy(stack=False)
    after_written.push(written)
    if after_written.is_checkmate():
        after_played = board.copy(stack=False)
        after_played.push(played)
        mates = after_played.is_checkmate()
        return {"keeps_goal": mates, "goal": "mate", "played": "mate" if mates else None,
                "reason": "written_move_mates"}

    if chess.popcount(board.occupied) > MAX_MEN:
        return {"keeps_goal": None, "goal": None, "played": None, "reason": "outside_measured_range"}

    goal = _outcome_after(board, written, engine, depth)
    if goal not in (WIN, DRAW):
        # A lost position, or the engine does not clearly agree with the
        # lesson: no other move is accepted on the engine's word.
        return {"keeps_goal": None, "goal": goal, "played": None, "reason": "goal_not_clear"}
    got = _outcome_after(board, played, engine, depth)
    if got is None:
        return {"keeps_goal": None, "goal": goal, "played": None, "reason": "played_not_clear"}
    return {"keeps_goal": _RANK[got] >= _RANK[goal], "goal": goal, "played": got,
            "reason": "engine_fixed_depth"}


def _judge_with_tablebase(fen: str, played_uci: str, written_uci: str) -> Optional[Dict[str, Any]]:
    """The exact tablebase, when the server has it configured; else None."""
    try:
        from services.exact_endgame_service import probe_configured_fathom

        exact, _reason = probe_configured_fathom(fen)
    except Exception:                                       # noqa: BLE001
        return None
    if exact is None or exact.root_outcome not in (WIN, DRAW):
        return None
    return {"keeps_goal": played_uci in exact.result_preserving_moves_uci,
            "goal": exact.root_outcome, "played": None, "reason": "tablebase"}


def judge(fen: str, played_uci: str, written_uci: str) -> Dict[str, Any]:
    """Tablebase first (when configured), then judge_with_engine with the
    product's Stockfish (one thread). Never raises: a failure is "could not
    tell". The checkmate rule applies whichever source answers."""
    mate_rule = judge_with_engine(fen, played_uci, written_uci, engine=None) \
        if _written_mates(fen, written_uci) else None
    if mate_rule is not None:
        return mate_rule
    exact = _judge_with_tablebase(fen, played_uci, written_uci)
    if exact is not None:
        return exact
    try:
        from stockfish_service import StockfishEngine

        with StockfishEngine(threads=1) as wrapper:
            return judge_with_engine(fen, played_uci, written_uci, wrapper.engine)
    except Exception:                                       # noqa: BLE001
        logger.warning("endgame goal check failed", exc_info=True)
        return {"keeps_goal": None, "goal": None, "played": None, "reason": "engine_failure"}


def _written_mates(fen: str, written_uci: str) -> bool:
    try:
        board = chess.Board(fen)
        move = chess.Move.from_uci(written_uci)
    except ValueError:
        return False
    if move not in board.legal_moves:
        return False
    board.push(move)
    return board.is_checkmate()
