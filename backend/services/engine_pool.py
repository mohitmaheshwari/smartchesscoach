"""
Engine Pool — warm Stockfish instances for the hot coaching path.

`fast_eval_service` keeps a small pool of Stockfish processes warm for
`/evaluate-pending`. This module hands the same pool to other hot-path
callers so they don't each pay the ~200ms popen_uci spawn cost per move.

Usage:
    from services.engine_pool import warm_engine_scope

    with warm_engine_scope(skill_level=8) as engine:
        result = engine.play(board, chess.engine.Limit(depth=6))

The context manager handles:
  - Checking one engine out of the pool, and handing it back
  - Optional skill-level configuration (reset to max before it goes back)
  - Discarding the engine if it broke while on loan

Do NOT call `engine.quit()` inside the scope — the engine is meant to stay warm.

This module used to hold a single `_POOL_LOCK` around one shared engine. The
lock did not do what its name suggested: `fast_eval` borrowed that same engine
WITHOUT taking the lock, so a card's search and a coach's reply could run on
one engine at once. Two things came of that. Concurrent commands corrupted
python-chess's protocol (see the pool comment in fast_eval_service), and
`skill_level` / `uci_elo` set here for the coach OPPONENT was configured onto
the very engine a card might be searching on -- the `full_strength=True`
guard below only protects borrowers who come through this scope, and
`fast_eval` does not. A borrowed-per-caller engine removes both.
"""

import chess
import chess.engine
import logging
from contextlib import contextmanager
from typing import Optional, Iterator

logger = logging.getLogger(__name__)


def _ensure_engine():
    """Import lazily so this module stays importable without fast_eval_service."""
    from services import fast_eval_service
    return fast_eval_service._get_engine()


def _hand_back(engine, broken: bool = False) -> None:
    from services import fast_eval_service
    fast_eval_service._release_engine(engine, broken=broken)


def _restart_engine():
    from services import fast_eval_service
    return fast_eval_service._restart_engine()


@contextmanager
def warm_engine_scope(
    skill_level: Optional[int] = None,
    uci_elo: Optional[int] = None,
    full_strength: bool = False,
) -> Iterator[chess.engine.SimpleEngine]:
    """Check one warm engine out of the pool. Configures strength for this call.

    The engine is YOURS for the body of the `with` and goes back when it
    exits, so nobody else's search and nobody else's strength setting can
    land on it meanwhile. If every engine is busy, this blocks until one
    comes back.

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
    engine = _ensure_engine()
    broke = False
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
            # Still asked for explicitly even now that each borrower has its
            # own engine: an engine comes back to the pool reset, but a reset
            # that failed silently would otherwise travel with it.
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
        logger.warning("engine_pool: engine terminated during use — discarding it")
        broke = True
        raise
    except Exception:
        # Any failure on a borrowed engine makes it suspect. The old code let
        # everything but EngineTerminatedError go straight back into service,
        # which is how one corrupted protocol poisoned every later call.
        broke = True
        raise
    finally:
        # Reset to full strength so the next borrower starts clean.
        if configured and not broke:
            try:
                if configured_strength_path == "uci_elo":
                    # Disable UCI_LimitStrength AND reset Skill Level to max.
                    engine.configure({"UCI_LimitStrength": False})
                    engine.configure({"Skill Level": 20})
                else:
                    engine.configure({"Skill Level": 20})
            except Exception:
                # A weakened engine must not go back into the pool: the next
                # borrower would get a 1200-rated "best move".
                broke = True
        _hand_back(engine, broken=broke)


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
