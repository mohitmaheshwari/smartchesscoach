"""
Engine Pool — shared warm Stockfish instance for the hot coaching path.

`fast_eval_service` already keeps one Stockfish process warm for
`/evaluate-pending`. This module exposes that same pool to other hot-path
callers so they don't each pay the ~200ms popen_uci spawn cost per move.

Usage:
    from services.engine_pool import warm_engine_scope

    with warm_engine_scope(skill_level=8) as engine:
        result = engine.play(board, chess.engine.Limit(depth=6))

The context manager handles:
  - Locking (the engine is shared across threads; only one analysis at a time)
  - Optional skill-level configuration (reset to max after the call)
  - Engine restart on EngineTerminatedError

Do NOT call `engine.quit()` inside the scope — the engine is meant to stay warm.
"""

import chess
import chess.engine
import logging
import threading
from contextlib import contextmanager
from typing import Optional, Iterator

logger = logging.getLogger(__name__)

_POOL_LOCK = threading.Lock()


def _ensure_engine():
    """Import lazily so this module stays importable without fast_eval_service."""
    from services import fast_eval_service
    return fast_eval_service._get_engine()


def _restart_engine():
    from services import fast_eval_service
    return fast_eval_service._restart_engine()


@contextmanager
def warm_engine_scope(
    skill_level: Optional[int] = None,
    uci_elo: Optional[int] = None,
    full_strength: bool = False,
) -> Iterator[chess.engine.SimpleEngine]:
    """Acquire the warm engine under a lock. Configures strength for this call.

    Args:
        skill_level: Stockfish Skill Level (0-20). Legacy throttle — adds
            randomness to move selection. Use this for users below 1320
            (UCI_Elo's lower bound).
        uci_elo: Stockfish UCI_Elo target (1320-3190). When set, enables
            UCI_LimitStrength=true + UCI_Elo=<value>. Calibrated against
            CCRL data — coach plays human-like at the chosen rating.
            Takes precedence over skill_level when both are provided.

    Yields:
        A live chess.engine.SimpleEngine.

    Raises:
        chess.engine.EngineTerminatedError: engine was restarted; caller should retry.
    """
    with _POOL_LOCK:
        engine = _ensure_engine()
        configured = False
        configured_strength_path = None  # "uci_elo" | "skill" — what we set, for cleanup
        try:
            if full_strength:
                # ANALYSIS borrowers must not inherit a weakening left behind by a
                # PLAY borrower. The reset in `finally` below is wrapped in a bare
                # except, so a failed reset is silent -- and the coach opponent
                # deliberately sets UCI_LimitStrength/Skill Level to play badly.
                # Without this, "the engine's best move" could quietly become
                # "a 1200-rated player's move", which is wrong in a different way
                # than being slow. Asked for explicitly, not assumed. 2026-12-09.
                try:
                    engine.configure({"UCI_LimitStrength": False, "Skill Level": 20})
                except Exception as e:
                    logger.warning("engine_pool: could not force full strength: %s", e)
            if uci_elo is not None:
                try:
                    engine.configure({
                        "UCI_LimitStrength": True,
                        "UCI_Elo": int(uci_elo),
                    })
                    configured = True
                    configured_strength_path = "uci_elo"
                except Exception as e:
                    logger.debug(f"engine_pool: UCI_Elo configure failed, falling back to Skill Level: {e}")
                    # Fall through to skill_level path if also provided.
            if not configured and skill_level is not None:
                try:
                    engine.configure({"Skill Level": int(skill_level)})
                    configured = True
                    configured_strength_path = "skill"
                except Exception as e:
                    logger.debug(f"engine_pool: Skill Level configure failed: {e}")
            yield engine
        except chess.engine.EngineTerminatedError:
            logger.warning("engine_pool: engine terminated during use — restarting")
            _restart_engine()
            raise
        finally:
            # Reset to full strength so the next borrower starts clean.
            if configured:
                try:
                    if configured_strength_path == "uci_elo":
                        # Disable UCI_LimitStrength AND reset Skill Level to max.
                        engine.configure({"UCI_LimitStrength": False})
                        engine.configure({"Skill Level": 20})
                    else:
                        engine.configure({"Skill Level": 20})
                except Exception:
                    pass


def warm_best_moves(fen: str, num_moves: int = 3, depth: int = 12) -> dict:
    """Top moves for a position, using the warm engine instead of a new process.

    Same return shape as `stockfish_service.get_best_moves_for_position`, so a
    hot-path caller can swap one for the other. That function opens its own
    Stockfish, and spawning one costs a measured 0.683s on the prod box, against
    0.011-0.179s for the depth-12 multipv analysis itself -- so on the coach's
    reply path the spawn was most of the wait. 2026-12-09.

    Batch callers (the analysis workers) should keep using the private-process
    version: they run for minutes and would otherwise serialise behind the one
    shared engine that the live site needs.

    Falls back to the private-process version if the pool cannot be borrowed, so
    this never turns a slow answer into no answer.
    """
    try:
        board = chess.Board(fen)
        with warm_engine_scope(full_strength=True) as engine:
            info = engine.analyse(
                board,
                chess.engine.Limit(depth=depth),
                multipv=num_moves,
            )
        moves = []
        for line in info:
            pv = line.get("pv")
            if not pv:
                continue
            move = pv[0]
            score = line["score"].white()
            moves.append({
                "move_san": board.san(move),
                "move_uci": move.uci(),
                "evaluation": score.score() if not score.is_mate() else None,
                "mate_in": score.mate() if score.is_mate() else None,
            })
        return {"success": True, "fen": fen, "top_moves": moves}
    except Exception as e:
        logger.info("engine_pool: warm multipv unavailable (%s); using a private engine", e)
        try:
            from stockfish_service import get_best_moves_for_position
            return get_best_moves_for_position(fen, num_moves=num_moves, depth=depth)
        except Exception as e2:
            logger.error("engine_pool: multipv failed outright: %s", e2)
            return {"success": False, "error": str(e2)}
