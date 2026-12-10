"""`fast_eval`, with the two lines its searches found: what follows the move the
student played (`line_played`) and the better move and what follows it
(`line_best`).

Only games started on Play with Coach 2 use it. The search itself, its sizes
and its time limit are fast_eval_service's own.
"""
import logging
import time
from typing import Dict, List, Optional, Tuple

import chess
import chess.engine

from services.fast_eval_service import (
    HARD_TIMEOUT_MS,
    PASS_A_NODES,
    PASS_B_NODES,
    _build_result,
    _compute_cp_loss,
    _get_engine,
    _restart_engine,
    _timeout_result,
    _white_pawns,
)

logger = logging.getLogger(__name__)


def fast_eval(
    fen_before: str,
    uci_move: str,
    cached_eval_before: Optional[float] = None,
) -> Dict:
    """
    2-pass fast evaluation.

    Pass A: Quick eval of position after move (depth ~8-10, ~100ms)
    Pass B: Only if Pass A shows risk, slightly deeper (~150ms)

    Returns:
        {
            "eval_before": float,  # centipawns / 100
            "eval_after": float,
            "cp_loss": int,  # always positive, from side-to-move perspective
            "best_move": str,  # SAN
            "move_quality": str,  # good/inaccuracy/mistake/blunder
            "depth": int,
            "nodes": int,
            "elapsed_ms": float,
            "line_played": [SAN],  # what the search expects after the move
            "line_best": [SAN],    # the best move and what follows it
        }
    """
    start = time.monotonic()

    try:
        board_before = chess.Board(fen_before)
        move = chess.Move.from_uci(uci_move)

        if move not in board_before.legal_moves:
            return _timeout_result(cached_eval_before)

        side_to_move = board_before.turn  # WHITE or BLACK
        engine = _get_engine()

        # ─── EVAL BEFORE (use cache or quick compute) ─────
        best_move_san, line_best = "", []
        if cached_eval_before is not None:
            eval_before = cached_eval_before
        else:
            # One search answers both "how was it before?" and "what was
            # best?", so a caller without a cached score pays no extra pass.
            eval_before, line_best = _quick_eval_and_line(
                engine, board_before, PASS_A_NODES)
            best_move_san = line_best[0] if line_best else ""

        elapsed = (time.monotonic() - start) * 1000
        if elapsed > HARD_TIMEOUT_MS:
            # Out of budget BEFORE the move itself was searched. Passing
            # eval_before as eval_after made cp_loss 0, which classifies as
            # "good" -- a verdict on a move we never looked at.
            return _timeout_result(eval_before)

        # ─── EVAL AFTER (position after user's move) ─────
        board_after = board_before.copy()
        board_after.push(move)

        eval_after, line_played = _quick_eval_and_line(engine, board_after, PASS_A_NODES)

        # ─── BEST MOVE ─────
        if not best_move_san:
            try:
                info_best = engine.analyse(board_before, chess.engine.Limit(nodes=PASS_A_NODES))
                if info_best.get("pv"):
                    line_best = _line_san(board_before, info_best["pv"])
                    best_move_san = line_best[0]
            except Exception:
                pass

        elapsed = (time.monotonic() - start) * 1000
        if elapsed > HARD_TIMEOUT_MS:
            return {**_build_result(eval_before, eval_after, best_move_san, side_to_move, 8, PASS_A_NODES, elapsed),
                    "line_played": line_played, "line_best": line_best}

        # ─── PASS B: Only if risky ─────
        cp_loss_raw = _compute_cp_loss(eval_before, eval_after, side_to_move)

        if cp_loss_raw >= 80:  # Looks like a mistake — verify deeper
            eval_after, line_played = _quick_eval_and_line(engine, board_after, PASS_B_NODES)

            # Re-eval best move deeper too
            try:
                info_deep = engine.analyse(board_before, chess.engine.Limit(nodes=PASS_B_NODES))
                if info_deep.get("pv"):
                    line_best = _line_san(board_before, info_deep["pv"])
                    best_move_san = line_best[0]
            except Exception:
                pass

        elapsed = (time.monotonic() - start) * 1000
        return {**_build_result(eval_before, eval_after, best_move_san, side_to_move, 10, PASS_B_NODES, elapsed),
                "line_played": line_played, "line_best": line_best}

    except chess.engine.EngineTerminatedError:
        logger.warning("Fast eval: engine crashed, restarting")
        _restart_engine()
        return _timeout_result(cached_eval_before)
    except Exception as e:
        logger.error(f"Fast eval failed: {e}")
        return _timeout_result(cached_eval_before)


def _line_san(board: chess.Board, pv: List[chess.Move]) -> List[str]:
    """The first few moves of a search's own line, as SAN."""
    board, out = board.copy(stack=False), []
    for move in pv[:4]:
        out.append(board.san(move))
        board.push(move)
    return out


def _quick_eval_and_line(
    engine: chess.engine.SimpleEngine, board: chess.Board, nodes: int,
) -> Tuple[float, List[str]]:
    """Eval in centipawns/100 (White's perspective), and the line behind it."""
    try:
        info = engine.analyse(board, chess.engine.Limit(nodes=nodes))
        return _white_pawns(info), _line_san(board, info.get("pv") or [])
    except Exception:
        return 0.0, []
