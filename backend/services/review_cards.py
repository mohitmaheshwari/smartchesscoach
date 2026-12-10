"""A game's review cards, made when someone opens the game.

The background analysis does the engine work and the practice evidence. This
turns what it saved into cards: never a new engine run, never a change to the
player's evidence, never in the web process (the generator is seconds of solid
CPU, and the site runs on one).

Two people opening the same game build it once: the build is claimed on
`game_analyses.review_cards_job`, for LEASE, so a build that dies lets go.
"""
from __future__ import annotations

import asyncio
import io
import logging
import os
import uuid
from concurrent.futures import ProcessPoolExecutor
from concurrent.futures.process import BrokenProcessPool
from datetime import datetime, timedelta, timezone
from multiprocessing import get_context
from typing import Any, Dict, List, Mapping, Optional

import chess
import chess.pgn

logger = logging.getLogger(__name__)

JOB = "review_cards_job"
BUILT_FOR = "review_cards_built_for"
LEASE = timedelta(seconds=120)
# A build that failed may be tried again after this, by the next open or tap.
RETRY_AFTER = timedelta(seconds=5)
POLL_MS = 1000

_pool: Optional[ProcessPoolExecutor] = None
_running: set = set()


def _executor() -> ProcessPoolExecutor:
    global _pool
    if _pool is None:
        # spawn: a fork would copy the web server's open sockets and threads.
        _pool = ProcessPoolExecutor(max_workers=1, mp_context=get_context("spawn"))
    return _pool


def shutdown() -> None:
    global _pool
    if _pool is not None:
        _pool.shutdown(wait=False, cancel_futures=True)
        _pool = None


def _drop_pool() -> None:
    """Throw the card process away, stuck or dead; the next build starts another."""
    global _pool
    if _pool is None:
        return
    for process in list(getattr(_pool, "_processes", None) or {}):
        try:
            _pool._processes[process].terminate()
        except Exception:  # noqa: BLE001 - already gone
            pass
    shutdown()


async def warm() -> None:
    """Load the generator once, so the first student to click does not wait for it."""
    try:
        await asyncio.get_running_loop().run_in_executor(_executor(), _load_generator)
    except Exception as exc:  # noqa: BLE001 - the first click loads it instead
        logger.warning("[review-cards] warm-up failed: %r", exc)


# Four moves with a blunder in them: enough for the generator to load what it loads.
_WARM_UP_GAME = "1. e4 e5 2. Qh5 Nc6 3. Bc4 Nf6 4. Qxf7# 1-0"
_WARM_UP_ROW = {
    "move_number": 3, "move": "Nf6", "move_uci": "g8f6", "best_move": "g6", "best_move_uci": "g7g6",
    "fen_before": "r1bqkbnr/pppp1ppp/2n5/4p2Q/2B1P3/8/PPPP1PPP/RNB1K1NR b KQkq - 3 3",
    "eval_before": 0, "eval_after": 900, "cp_loss": 900, "evaluation": "blunder",
    "eval_line_played": ["Qxf7#"], "pv_after_best": ["g6", "Qf3", "Nf6"],
}


def _load_generator() -> None:
    from services.game_decryption_v5_service import generate_game_decryption_v5
    logging.disable(logging.ERROR)  # it has no database, and says so on every move
    try:
        asyncio.run(generate_game_decryption_v5(
            _WARM_UP_GAME, "black", [_WARM_UP_ROW], "", None, game_id="warm-up",
            opponent_move_evaluations=[], game_teaching_plan_output={},
            persist_learning_side_effects=False, allow_llm_polish=False,
            concept_corrections={"checked": []}))
    finally:
        logging.disable(logging.NOTSET)


def skeleton_rows(game: Mapping[str, Any], analysis: Optional[Mapping[str, Any]] = None
                  ) -> List[Dict[str, Any]]:
    """The moves of a game as the review page draws them, with nothing said yet.

    One row per move the card generator would make a card for, in the same order,
    so the student's place survives the cards arriving.
    """
    try:
        parsed = chess.pgn.read_game(io.StringIO(str(game.get("pgn") or "")))
    except Exception:
        parsed = None
    if parsed is None:
        return []
    color = game.get("user_color") or game.get("user_plays_as") or "white"
    stockfish = ((analysis or {}).get("stockfish_analysis") or {})
    evals = {
        " ".join(str(row.get("fen_before") or "").split()[:4]): row
        for row in stockfish.get("move_evaluations") or []
    }
    rows: List[Dict[str, Any]] = []
    board = parsed.board()
    for index, move in enumerate(parsed.mainline_moves()):
        try:
            san = board.san(move)
        except (AssertionError, ValueError):
            continue  # the generator skips it too
        white = board.turn == chess.WHITE
        row = {
            "move_number": index // 2 + 1,
            "move_san": san,
            "is_user_move": white == (color == "white"),
            "is_white": white,
            "fen_before": board.fen(),
        }
        saved = evals.get(" ".join(row["fen_before"].split()[:4])) if row["is_user_move"] else None
        row["eval_before"] = (saved or {}).get("eval_before")
        row["eval_after"] = (saved or {}).get("eval_after")
        board.push(move)
        row["fen_after"] = board.fen()
        rows.append(row)
    for i, row in enumerate(rows):  # the opponent's move runs from your last score to your next
        if not row["is_user_move"]:
            row["eval_before"] = rows[i - 1]["eval_after"] if i else None
            row["eval_after"] = rows[i + 1]["eval_before"] if i + 1 < len(rows) else None
    return rows


def _expired(now: datetime) -> Dict[str, Any]:
    return {"$or": [{JOB: {"$exists": False}}, {f"{JOB}.lease_until": {"$lte": now}}]}


async def request_build(db, game_id: str, *, formula: str) -> str:
    """Start the cards unless someone already has. Returns "building" or "failed"."""
    now = datetime.now(timezone.utc)
    token = uuid.uuid4().hex
    claimed = await db.game_analyses.update_one(
        {"game_id": game_id, **_expired(now)},
        {"$set": {JOB: {"state": "building", "token": token, "started_at": now,
                        "lease_until": now + LEASE}}},
    )
    if not claimed.modified_count:
        current = await db.game_analyses.find_one(
            {"game_id": game_id}, {"_id": 0, f"{JOB}.state": 1}) or {}
        return (current.get(JOB) or {}).get("state") or "building"
    task = asyncio.create_task(_run(db, game_id, token, formula))
    _running.add(task)
    task.add_done_callback(_running.discard)
    return "building"


async def _run(db, game_id: str, token: str, formula: str) -> None:
    built = False
    try:
        built = await asyncio.wait_for(
            asyncio.get_running_loop().run_in_executor(
                _executor(), build_in_child, game_id, token, formula),
            timeout=LEASE.total_seconds() - 5,
        )
    except (BrokenProcessPool, asyncio.TimeoutError) as exc:
        logger.error("[review-cards] the card process died or hung on %s: %r", game_id, exc)
        _drop_pool()
    except Exception as exc:  # noqa: BLE001 - whatever it was, the student gets the board
        logger.error("[review-cards] %s failed: %r", game_id, exc)
    if built:
        return
    await db.game_analyses.update_one(
        {"game_id": game_id, f"{JOB}.token": token},
        {"$set": {f"{JOB}.state": "failed",
                  f"{JOB}.lease_until": datetime.now(timezone.utc) + RETRY_AFTER}},
    )


# --- below here runs in the card process ---------------------------------------

def build_in_child(game_id: str, token: str, formula: str) -> bool:
    async def go() -> bool:
        from motor.motor_asyncio import AsyncIOMotorClient
        client = AsyncIOMotorClient(os.environ.get("MONGO_URL", "mongodb://localhost:27017"))
        try:
            return await build_and_save(
                client[os.environ.get("DB_NAME", "chess_coach")], game_id, token, formula)
        finally:
            client.close()
    return asyncio.run(go())


async def build_and_save(db, game_id: str, token: str, formula: str) -> bool:
    from services.game_decryption_v5_service import (
        V5_COACHING_VERSION, generate_game_decryption_v5)

    analysis = await db.game_analyses.find_one(
        {"game_id": game_id}, {"_id": 0, "stockfish_analysis": 1, "concept_corrections": 1})
    game = await db.games.find_one(
        {"game_id": game_id},
        {"_id": 0, "pgn": 1, "user_color": 1, "user_plays_as": 1, "user_id": 1})
    if not analysis or not game:
        return False
    stockfish = analysis.get("stockfish_analysis") or {}
    evaluations = stockfish.get("move_evaluations") or []
    plan: Dict[str, Any] = {}
    corrections = dict(analysis.get("concept_corrections") or {})
    cards = await generate_game_decryption_v5(
        game.get("pgn") or "",
        game.get("user_color") or game.get("user_plays_as") or "white",
        evaluations,
        # The student whose game it is, not whoever is looking at it.
        game.get("user_id"),
        db,
        game_id=game_id,
        opponent_move_evaluations=stockfish.get("opponent_move_evaluations") or [],
        game_teaching_plan_output=plan,
        persist_learning_side_effects=False,
        allow_llm_polish=False,
        concept_corrections=corrections,
    )
    if not cards:
        return False
    fields: Dict[str, Any] = {
        "decryption_v5_data": cards,
        "decryption_v5_version": V5_COACHING_VERSION,
        "decryption_v5_generated_at": datetime.now(timezone.utc).isoformat(),
        BUILT_FOR: {"version": V5_COACHING_VERSION, "formula": formula},
    }
    cleared = {JOB: "", "decryption_v5_generating": ""}
    if plan:
        fields["game_teaching_plan"] = plan
    else:
        cleared["game_teaching_plan"] = ""  # never the old plan over new cards
    if "checked" in corrections:
        fields["concept_corrections"] = corrections
    fields.update(await _extras(db, game, evaluations))
    saved = await db.game_analyses.update_one(
        {"game_id": game_id, f"{JOB}.token": token},
        {"$set": fields, "$unset": cleared},
    )
    if saved.modified_count:
        try:
            from services.game_summary_service import compute_and_store_summary
            await compute_and_store_summary(db, game_id, game.get("user_id"))
        except Exception as exc:  # noqa: BLE001
            logger.warning("[review-cards] game summary for %s: %r", game_id, exc)
    return True


async def _extras(db, game: Mapping[str, Any], evaluations: List[Dict[str, Any]]) -> Dict[str, Any]:
    """The line on the review's first card about the student's own pattern."""
    try:
        from services.motif_profile_service import build_motif_blindspot_callout
        profile = await db.player_profiles.find_one(
            {"user_id": game.get("user_id")},
            {"_id": 0, "motif_profile": 1, "games_analyzed_count": 1})
        if profile:
            return {"motif_blindspot": build_motif_blindspot_callout(
                profile.get("motif_profile"), profile.get("games_analyzed_count") or 0, evaluations)}
    except Exception as exc:  # noqa: BLE001
        logger.warning("[review-cards] pattern line: %r", exc)
    return {}
