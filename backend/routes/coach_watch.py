"""Watch the game with the coach (docs/coach_session_engine_scope.md).

GET  /api/coach/watch/availability   is Watch on for this user (the per-user flag)
GET  /api/coach/watch/games          the player's recent games, each with its Watch state and ETA
GET  /api/coach/watch/{game_id}      the session, or where it is: preparing / not_started / failed
POST /api/coach/watch/{game_id}      ask for a session (queues the game; the worker builds it)
POST /api/coach/watch/{game_id}/try  the viewer's own move at a stop: Stockfish reads it (scope section 12)

Sessions are built off the request path by backend/scripts/watch_session_worker.py, in two
halves: the engine half in the background (watch_prepared), the words when the student opens
Watch (watch_sessions). These handlers only read those two and write one watch_queue row.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timezone
from typing import Any, Dict

import asyncio

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from routes.auth import User, get_current_user
from services.access_scope import user_scope_filter
from services.standard_chess import without_variants
from services.watch_session import SCHEMA_VERSION, progress
from services.watch_session.view import (COUNT_FIELDS, known_count, partial_session, public_session,
                                         shown_count, with_steps)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/coach/watch", tags=["watch"])

db = None

MAX_PRESSED_RETRIES = 3
GAMES_LIMIT = 30
SAN_TOKEN = re.compile(r"(?<![.\w])(?:O-O(?:-O)?|[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?)[+#]?")


def set_db(database):
    global db
    db = database


async def _enabled(user: User) -> bool:
    """Watch is open to every signed-in student (Mohit, 2026-12-09: no per-user gates).

    Was: only users with feature_flags.watch_with_coach.enabled. What each student costs is
    bounded in the worker instead: automatic builds only for students active in the last
    week, under a daily dollar cap; a game the student presses is always built."""
    return user is not None


async def _owned_game(game_id: str, user: User) -> Dict[str, Any]:
    game = await db.games.find_one({"game_id": game_id, **user_scope_filter(user)},
                                   {"_id": 0, "game_id": 1, "user_id": 1})
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    return game


_speed_cache: Dict[str, Any] = {"at": 0.0, "speed": None}


async def _speed() -> Dict[str, float]:
    """Seconds per position and per stop over the last builds; re-read every ten minutes."""
    if _speed_cache["speed"] is None or time.time() - _speed_cache["at"] > 600:
        history = await db.watch_sessions.find({}, {"_id": 0, "counts": 1, "seconds": 1}
                                               ).sort("created_at", -1).limit(30).to_list(30)
        _speed_cache.update(at=time.time(), speed=progress.rates(history))
    return _speed_cache["speed"]


async def _progress(q: Dict[str, Any]) -> Dict[str, Any]:
    try:
        worker = await db.watch_worker.find_one({"_id": "pc"}, {"_id": 0})
        ahead = 0
        if q.get("status") == "queued":
            # Rows the worker takes first: running ones, then pressed before ours (presses go first).
            mine_pressed = q.get("source") == "pressed"
            ahead = await db.watch_queue.count_documents({"$or": [
                {"status": "running"},
                {"status": "queued", "source": "pressed", "pressed_at": {"$lt": q.get("pressed_at") or ""}},
                *([] if mine_pressed else [{"status": "queued", "source": {"$ne": "pressed"},
                                            "created_at": {"$lt": q.get("created_at") or ""}}]),
            ]})
        return progress.estimate(q, worker, await _speed(), ahead)
    except Exception:  # noqa: BLE001 - the card falls back to the plain "preparing" text
        logger.exception("watch progress for %s", q.get("game_id"))
        return {}


def _stale(doc: Dict[str, Any]) -> bool:
    """Built under older stop rules (2026-12-09: section 9.9 added both sides' mistakes)."""
    return int(doc.get("schema_version") or 0) < SCHEMA_VERSION


async def _state(game_id: str) -> Dict[str, Any]:
    doc = await db.watch_sessions.find_one({"game_id": game_id}, {"_id": 0})
    q = await db.watch_queue.find_one({"game_id": game_id}, {"_id": 0})
    status = (q or {}).get("status")
    # An old session being remade: show the progress, not the old session.
    if doc and not (_stale(doc) and status in ("queued", "running")):
        session = public_session(doc)
        # A game whose stops all had to be left out did have moments: never "no mistakes".
        state = "ready" if session["stops"] else ("no_lesson" if doc.get("stops") else "no_moment")
        return {"state": state, "session": session, "old_rules": _stale(doc)}
    if status in ("queued", "running"):
        out = {"state": "preparing", "progress": await _progress(q)}
        prepared = await db.watch_prepared.find_one({"game_id": game_id, "schema_version": SCHEMA_VERSION}, {"_id": 0})
        if prepared:
            out["session"] = partial_session(prepared)   # the game can start while the words are written
        return out
    if status == "failed":
        return {"state": "failed"}
    if status == "unsupported":
        return {"state": "unsupported"}
    return {"state": "not_started"}


@router.get("/availability")
async def watch_availability(user: User = Depends(get_current_user)):
    return {"available": await _enabled(user)}


def _plies(pgn: str) -> int:
    body = re.sub(r"\{[^}]*\}|\([^)]*\)|\[[^\]]*\]", " ", pgn or "")
    return len(SAN_TOKEN.findall(body))


def _result_for(game: Dict[str, Any]) -> str:
    r, color = game.get("result") or "", game.get("user_color")
    if r == "1/2-1/2":
        return "draw"
    if r in ("1-0", "0-1"):
        return "won" if (r == "1-0") == (color == "white") else "lost"
    return ""


async def _shown(sessions: Dict[str, Dict[str, Any]]) -> Dict[str, int]:
    """Stops each lesson really shows: those whose moves the board can play (section 18)."""
    saved = {g: int((d.get("counts") or {}).get("shown") or 0) for g, d in sessions.items()}
    known = {g: known_count(d) for g, d in sessions.items()}
    missing = [g for g, n in saved.items() if n and known[g] is None]
    if missing:
        try:
            rows = await db.watch_sessions.find({"game_id": {"$in": missing}}, COUNT_FIELDS).to_list(len(missing))
            worked = await asyncio.to_thread(lambda: {d["game_id"]: shown_count(d) for d in rows if "stops" in d})
            known.update(worked)
        except Exception:  # noqa: BLE001 - the list still opens, with the saved count
            logger.exception("watch: counting the stops shown")
    return {g: saved[g] if known[g] is None else known[g] for g in sessions}


@router.get("/games")
async def watch_games(user: User = Depends(get_current_user)):
    """The player's recent games for the Watch page: state, stops and about how long.

    Reads games (no pgn beyond counting its moves), watch_sessions and watch_queue for
    these ids only; never game_analyses."""
    if not await _enabled(user):
        raise HTTPException(status_code=404, detail="Not available")
    games = await db.games.find(
        {**user_scope_filter(user)},
        {"_id": 0, "game_id": 1, "user_color": 1, "opponent_name": 1, "opponent": 1, "opponent_rating": 1,
         "result": 1, "played_at_utc": 1, "date_played": 1, "time_control": 1, "platform": 1,
         "opening_name": 1, "imported_at": 1, "pgn": 1},
    ).sort("imported_at", -1).limit(GAMES_LIMIT).to_list(GAMES_LIMIT)
    games = without_variants(games)
    ids = [g["game_id"] for g in games]
    sessions = {d["game_id"]: d async for d in db.watch_sessions.find(
        {"game_id": {"$in": ids}}, {"_id": 0, "game_id": 1, "schema_version": 1, "counts": 1, "created_at": 1})}
    shown = await _shown(sessions)
    queue = {d["game_id"]: d async for d in db.watch_queue.find({"game_id": {"$in": ids}}, {"_id": 0})}
    worker = await db.watch_worker.find_one({"_id": "pc"}, {"_id": 0})
    speed = await _speed()
    busy = await db.watch_queue.count_documents({"status": {"$in": ["queued", "running"]}})
    out = []
    for g in games:
        gid, doc, q = g["game_id"], sessions.get(g["game_id"]), queue.get(g["game_id"]) or {}
        status = q.get("status")
        row = {"game_id": gid, "user_color": g.get("user_color"),
               "opponent": g.get("opponent_name") or g.get("opponent"), "opponent_rating": g.get("opponent_rating"),
               "result": _result_for(g), "played_at": g.get("played_at_utc") or g.get("date_played"),
               "time_control": g.get("time_control"), "opening": g.get("opening_name")}
        if status in ("queued", "running") and (not doc or _stale(doc)):
            row.update(state="preparing", progress=await _progress(q))
        elif doc:
            n, had = shown[gid], int((doc.get("counts") or {}).get("stops") or 0)
            row.update(state="ready" if n else ("no_lesson" if had else "no_moment"), stops=n, old_rules=_stale(doc))
        elif status in ("failed", "unsupported"):
            row.update(state=status)
        else:
            row.update(state="not_started")
        if row["state"] == "not_started" or row.get("old_rules"):
            # "prepared": the engine half is done, so pressing only waits for the words.
            ready_stops = q.get("ready_stops") if status == "prepared" else None
            row["predicted"] = progress.predict(_plies(g.get("pgn") or ""), worker, speed, busy,
                                                ready_stops=ready_stops)
            if status == "prepared" and row["state"] == "not_started":
                row["prepared"] = True
        out.append(row)
    return {"games": out}


# ---- Model games for an opening objective (scope section 16, T1 section 8) -----------------
# A master game from the Lichess masters database (approved 2026-12-09 through the coordinator)
# that reached the lesson's teaching position, told with board-proved words only, so it is built
# on the request in seconds and shared by every student. Open to every signed-in student.
# Cached in watch_model_sessions; a position with no fitting game is remembered for a week.

MODEL_BUILD_TIMEOUT_S = 40
MODEL_NONE_RETRY_S = 7 * 24 * 3600


def _masters_fetch(url: str, params: Dict[str, Any]) -> Any:
    import httpx
    from services.lichess_openings_local import explorer_headers
    headers = explorer_headers()
    if "/pgn/" in url:
        headers = {**headers, "Accept": "application/x-chess-pgn"}
    r = httpx.get(url, params=params or None, headers=headers, timeout=15)
    r.raise_for_status()
    return r.text if "/pgn/" in url else r.json()


def _model_args(fen: str, move: str | None, color: str) -> tuple:
    import chess
    color = (color or "").lower()
    if color not in ("white", "black"):
        raise HTTPException(status_code=400, detail="color must be white or black")
    try:
        board = chess.Board(fen)
        if move:
            board.parse_san(move)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="not a legal position or move") from exc
    return fen, (move or None), color


async def _model_session(fen: str, move: str | None, color: str, build: bool) -> Dict[str, Any] | None:
    """The cached model session row; built (or retried after a week) when build is True."""
    from services.watch_session.model_game import build_model_session, model_id
    mid = model_id(fen, move, color)
    doc = await db.watch_model_sessions.find_one({"game_id": mid}, {"_id": 0})
    fresh_none = doc and doc.get("status") == "none" and time.time() - doc.get("checked_at", 0) < MODEL_NONE_RETRY_S
    if (doc and doc.get("status") == "ready") or fresh_none or not build:
        return doc
    try:
        session = await asyncio.wait_for(
            asyncio.to_thread(build_model_session, fen, move, color, _masters_fetch), timeout=MODEL_BUILD_TIMEOUT_S)
    except Exception as exc:  # noqa: BLE001 - the source is down or slow: say so, cache nothing
        logger.warning("model game build failed for %s: %s", mid, str(exc)[:200])
        raise HTTPException(status_code=503, detail="The model games are not reachable right now") from exc
    row = ({"game_id": mid, "status": "ready", "session": session, "built_at": time.time()} if session
           else {"game_id": mid, "status": "none", "checked_at": time.time()})
    await db.watch_model_sessions.update_one({"game_id": mid}, {"$set": row}, upsert=True)
    return row


@router.get("/model/availability")
async def model_availability(fen: str, color: str, move: str | None = None,
                             user: User = Depends(get_current_user)):
    """Is there a model game for this teaching position? Builds it on first ask (seconds)."""
    fen, move, color = _model_args(fen, move, color)
    try:
        row = await _model_session(fen, move, color, build=True)
    except HTTPException:
        return {"available": False, "reason": "The model games are not reachable right now"}
    if row and row.get("status") == "ready":
        return {"available": True, "reason": None}
    return {"available": False, "reason": "No master game reached this position"}


@router.get("/model")
async def get_model(fen: str, color: str, move: str | None = None, user: User = Depends(get_current_user)):
    """The model-game session in the public Watch shape, plus who played it and the plan."""
    fen, move, color = _model_args(fen, move, color)
    row = await _model_session(fen, move, color, build=True)
    if not row or row.get("status") != "ready":
        raise HTTPException(status_code=404, detail="No master game reached this position")
    session = with_steps(row["session"])
    if not session["stops"]:
        raise HTTPException(status_code=404, detail="No master game reached this position")
    return {"state": "ready", "session": session}


@router.get("/{game_id}")
async def get_watch(game_id: str, user: User = Depends(get_current_user)):
    if not await _enabled(user):
        raise HTTPException(status_code=404, detail="Not available")
    await _owned_game(game_id, user)
    return await _state(game_id)


@router.post("/{game_id}")
async def request_watch(game_id: str, user: User = Depends(get_current_user)):
    if not await _enabled(user):
        raise HTTPException(status_code=404, detail="Not available")
    game = await _owned_game(game_id, user)
    current = await _state(game_id)
    now = datetime.now(timezone.utc).isoformat()
    if current.get("old_rules"):
        # Made under older stop rules: a press remakes it (the old one shows until the new one lands).
        await db.watch_queue.update_one(
            {"game_id": game_id, "status": {"$nin": ["queued", "running"]}},
            {"$set": {"status": "queued", "source": "pressed", "pressed_at": now, "lease_until": None,
                      "attempts": 0}})
        return await _state(game_id)
    if current["state"] == "preparing":
        # It is being prepared in the background. The student is here now, so it is written
        # too, and before anyone's background work.
        await db.watch_queue.update_one(
            {"game_id": game_id, "status": {"$in": ["queued", "running"]}, "source": {"$ne": "pressed"}},
            {"$set": {"source": "pressed", "pressed_at": now}})
        # The worker may have put it down as prepared in between: ask for the words.
        await db.watch_queue.update_one(
            {"game_id": game_id, "status": "prepared"},
            {"$set": {"status": "queued", "source": "pressed", "pressed_at": now, "lease_until": None}})
        return current
    if current["state"] in ("ready", "no_moment", "no_lesson", "unsupported"):
        return current
    await db.watch_queue.update_one(
        {"game_id": game_id},
        {"$setOnInsert": {"game_id": game_id, "user_id": game.get("user_id"), "attempts": 0, "created_at": now}},
        upsert=True)
    # A failed build is re-queued by a press, a few times only: a game that keeps
    # failing waits for a person.
    await db.watch_queue.update_one(
        {"game_id": game_id, "status": {"$nin": ["queued", "running", "done"]},
         "attempts": {"$lt": MAX_PRESSED_RETRIES}},
        {"$set": {"status": "queued", "source": "pressed", "pressed_at": now, "lease_until": None}})
    return await _state(game_id)


class TryMove(BaseModel):
    ply: int
    san: str


TRY_TIMEOUT_S = 25


def _judge_try_sync(fen: str, san: str, mover_is_user: bool, lines: Dict[str, Any]) -> Dict[str, Any]:
    import chess.engine

    from config import STOCKFISH_PATH
    from services.watch_session.try_move import judge_try
    with chess.engine.SimpleEngine.popen_uci(STOCKFISH_PATH) as eng:
        eng.configure({"Threads": 1, "Hash": 64})
        return judge_try(eng, fen, san, mover_is_user, lines)


@router.post("/{game_id}/try")
async def try_move(game_id: str, body: TryMove, user: User = Depends(get_current_user)):
    """The viewer moved a piece at a stop: how good the move is, and the line after it."""
    if game_id.startswith("model:"):
        # A model game's stops are already public-shaped, and open to every student (section 16).
        doc = await db.watch_model_sessions.find_one({"game_id": game_id, "status": "ready"}, {"_id": 0, "session": 1})
        stop = next((s for s in ((doc or {}).get("session") or {}).get("stops") or [] if s.get("ply") == body.ply), None)
        if not stop:
            raise HTTPException(status_code=404, detail="No stop at this move")
        lines = stop["lines"]
    else:
        if not await _enabled(user):
            raise HTTPException(status_code=404, detail="Not available")
        await _owned_game(game_id, user)
        doc = await db.watch_sessions.find_one({"game_id": game_id}, {"_id": 0, "stops": 1})
        # Or a stop already shown while the coach is still writing the later ones.
        part = await db.watch_prepared.find_one({"game_id": game_id}, {"_id": 0, "written": 1})
        stop = next((s for s in ((doc or {}).get("stops") or []) + ((part or {}).get("written") or [])
                     if s.get("ply") == body.ply and s.get("status") == "passed"), None)
        if not stop:
            raise HTTPException(status_code=404, detail="No stop at this move")
        from services.watch_session.view import public_stop
        lines = public_stop(stop)["lines"]
    try:
        judged = await asyncio.wait_for(
            asyncio.to_thread(_judge_try_sync, stop["fen"], body.san[:12], bool(stop.get("is_user")), lines),
            timeout=TRY_TIMEOUT_S)
        if not game_id.startswith("model:"):
            # He had a go at this moment: the one record that lets the
            # coaching story say we watched a game together. A model game's
            # session is shared by every student, so only his own games are
            # recorded, and `_owned_game` above has already established that
            # this game is his. Kept out of the session document on purpose
            # (services/watch_answers.py says why).
            from services import watch_answers
            await watch_answers.record_try(
                db, user.user_id, game_id, body.ply, body.san[:12], judged.get("tier"))
        return judged
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except asyncio.TimeoutError as exc:
        logger.warning("watch try timed out for %s ply %s", game_id, body.ply)
        raise HTTPException(status_code=504, detail="The coach took too long to read this move") from exc
