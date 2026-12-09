"""A human-move opponent for Play with Coach (docs/coaching_intelligence_scope.md, 1c).

The opponent players actually meet in coach mode ranks full-strength depth-10
lines; players under 1000 scored 0 of 45 real games against it (2026-11-18).
This opponent plays the way a person at the player's own rating plays: each
move is sampled from Maia-2's distribution of what such a player plays in
this position, so its mistakes are human-shaped (a natural but loose move, a
missed defence), not engine noise.

Two things bound it. Maia's extreme tail is never sampled (TAIL_CUTOFF, set
from how much of real play sits there in our players' games, calibration of
2026-11-19, below). And, Mohit 2026-12-09, "the opponent safeguards stay": the
caller puts the move through the same blunder guard and punish rule as the
ordinary opponent's (coach_opponent.PedagogicalOpponent.get_move).

Behind PWC_HUMAN_OPPONENT_USERS (comma list of user ids, or "*"). Off for
everyone else. If Maia is unavailable the caller falls back to the existing
opponent, so a game can never stall on this.
"""
from __future__ import annotations

import asyncio
import logging
import os
import random
from concurrent.futures import Future, ThreadPoolExecutor
from typing import Any, Dict, Optional

import chess

logger = logging.getLogger(__name__)

FLAG_ENV = "PWC_HUMAN_OPPONENT_USERS"
VERSION = "human_opponent.v1"
# Moves Maia gives less than this are never sampled. Calibration on 1,200 real
# moves from our players (2026-11-19): Maia is well calibrated (moves it gives
# 1-10% were played 3.6% of the time against 3.5% predicted). Real players make
# moves under 1% 0.7-5% of the time by band, so a 1% veto would delete real
# play; under 0.2% holds 0-1.3% of real moves. Hence 0.2%.
TAIL_CUTOFF = 0.002
MAIA_TOP_K = 200
_MAIA: Any = None
# A move normally takes about a tenth of a second. Past this the ordinary
# opponent answers instead, so the student never waits on Maia.
MOVE_TIMEOUT_S = 1.5
# One thread: the model is loaded once, and torch is pinned to one thread.
_POOL = ThreadPoolExecutor(max_workers=1, thread_name_prefix="maia")
# The job that is loading the model or has overrun. Until it ends, every move
# goes straight to the ordinary opponent instead of queueing behind it.
_BUSY: Optional[Future] = None


def enabled_for(user_id: Optional[str]) -> bool:
    if not user_id:
        return False
    ids = {x.strip() for x in os.environ.get(FLAG_ENV, "").split(",") if x.strip()}
    return "*" in ids or user_id in ids


def _maia():
    global _MAIA
    if _MAIA is None:
        from services.human_behavior_engine import Maia2Provider

        path = os.environ.get("MAIA2_MODEL_PATH")
        _MAIA = Maia2Provider(model_path=path) if path else False
        if _MAIA:
            # The backend container has no CPU quota, so the provider's
            # quota-based cap does not apply and torch spreads one tiny
            # inference over every core of a shared box: measured on prod
            # 2026-11-19, median 5.2 s and up to 25 s per move. One thread is
            # the measured fast case (0.11 s per position, human_behavior_engine).
            try:
                import torch

                torch.set_num_threads(1)
            except Exception:
                logger.warning("human opponent: could not pin torch to one thread")
    return _MAIA or None


def warm() -> bool:
    """Load the model and run one prediction, so the first coach move after a
    restart is not the one that pays for loading (25 s measured on prod,
    2026-11-19). Called in the background at startup when the flag names anyone."""
    global _BUSY
    try:
        job = _BUSY = _POOL.submit(choose_move, chess.STARTING_FEN, 1200, 1200)
        return job.result() is not None
    except Exception:
        logger.exception("human opponent warm-up failed")
        return False


def sample(distribution: Dict[str, float], rng: random.Random, cutoff: float = TAIL_CUTOFF) -> Optional[str]:
    """One move from a {uci: probability} distribution, its tail below
    `cutoff` removed and the rest renormalised. Pure, for tests."""
    kept = {m: p for m, p in distribution.items() if p >= cutoff}
    if not kept:
        kept = {max(distribution, key=distribution.get): 1.0} if distribution else {}
    if not kept:
        return None
    moves, weights = zip(*kept.items())
    return rng.choices(moves, weights=weights, k=1)[0]


def choose_move(fen: str, target_rating: int, player_rating: int,
                rng: Optional[random.Random] = None) -> Optional[Dict[str, Any]]:
    """The opponent's move, or None (caller falls back). Blocking: run it in
    an executor. `target_rating` is the strength played at; in v1 it is the
    player's own rating (no floor), adapted later from results."""
    maia = _maia()
    if maia is None:
        return None
    from services.human_behavior_engine import MoveContext

    try:
        board = chess.Board(fen)
        dist = maia.predict(MoveContext(fen=fen, player_elo=int(target_rating), opponent_elo=int(player_rating)),
                            top_k=MAIA_TOP_K)
    except Exception:
        logger.exception("human opponent: Maia failed")
        return None
    if not dist:
        return None
    legal = {m.uci(): (dist.probability_of(m.uci()) or 0.0) for m in board.legal_moves}
    total = sum(legal.values())
    if total <= 0:
        return None
    legal = {m: p / total for m, p in legal.items()}
    uci = sample(legal, rng or random.Random())
    if not uci:
        return None
    ranked = sorted(legal, key=legal.get, reverse=True)
    return {
        "san": board.san(chess.Move.from_uci(uci)),
        "uci": uci,
        "probability": round(legal[uci], 4),
        "rank": ranked.index(uci) + 1,
        "legal_moves": len(legal),
        "target_rating": int(target_rating),
        "version": VERSION,
    }


async def move_in_time(fen: str, target_rating: int, player_rating: int,
                       timeout: float = MOVE_TIMEOUT_S) -> Optional[Dict[str, Any]]:
    """`choose_move`, or None when Maia fails or is too slow."""
    global _BUSY
    if _BUSY is not None and not _BUSY.done():
        return None
    job = _POOL.submit(choose_move, fen, target_rating, player_rating)
    try:
        return await asyncio.wait_for(asyncio.wrap_future(job), timeout)
    except asyncio.TimeoutError:
        _BUSY = job
        logger.warning("human opponent: no move in %.1fs; using the ordinary opponent", timeout)
    except Exception:
        logger.exception("human opponent failed; using the ordinary opponent")
    return None


def teaching_context(choice: Dict[str, Any]) -> Dict[str, Any]:
    """What the coach-play routes read after a move. Natural play: no
    teaching intent, no claim that the move is best."""
    return {
        "teaching_goal": "natural_play",
        "move_type": "human_policy",
        "is_best_move": None,
        "v2": False,
        "why_instructive": "",
        "human_policy": {"used": True, "reason": VERSION, "chess_authority": False,
                         "probability": choice.get("probability"), "rank": choice.get("rank"),
                         "target_rating": choice.get("target_rating"),
                         "safeguard_replaced_it": bool(choice.get("safeguard_replaced_it"))},
    }
