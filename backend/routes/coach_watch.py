"""Watch the game with the coach (docs/coach_session_engine_scope.md).

GET  /api/coach/watch/availability   is Watch on for this user (the per-user flag)
GET  /api/coach/watch/games          the player's recent games, each with its Watch state and ETA
GET  /api/coach/watch/{game_id}      the session, or where it is: preparing / not_started / failed
                                     (preparing carries the stops written so far, once there are any to wait for)
POST /api/coach/watch/{game_id}      ask for a session (queues the game; the worker builds it)
POST /api/coach/watch/{game_id}/try  the viewer's own move at a stop: Stockfish reads it (scope section 12)
GET  /api/coach/watch/{game_id}/same-idea?ply=  another of the student's games with the same chance
                                     (mate in one only; WATCH_SAME_IDEA=1)

Sessions are built off the request path by backend/scripts/watch_session_worker.py.
These handlers only read watch_sessions and write one watch_queue row.
"""
from __future__ import annotations

import logging
import re
import time
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import asyncio
import chess
import os

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from routes.auth import User, get_current_user
from services.access_scope import user_scope_filter
from services.standard_chess import without_variants
from services.watch_session import SCHEMA_VERSION, progress
from services.watch_session.view import (COUNT_FIELDS, known_count, partial_session, public_session, shown_count,
                                         with_steps)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/coach/watch", tags=["watch"])

db = None

MAX_PRESSED_RETRIES = 3
GAMES_LIMIT = 30
SAN_TOKEN = re.compile(r"(?<![.\w])(?:O-O(?:-O)?|[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?)[+#]?")


def set_db(database):
    global db
    db = database


WATCH_EXPLORE_ENV = "WATCH_EXPLORE"


def watch_explore_on() -> bool:
    """Pause and try your own idea in Watch (docs/watch_explore_and_other_games_scope.md, phase 2
    of docs/intelligent_watch_scope.md). Off unless WATCH_EXPLORE=1 (passed by both compose files)."""
    return os.environ.get(WATCH_EXPLORE_ENV, "0").strip() == "1"


WATCH_SAME_IDEA_ENV = "WATCH_SAME_IDEA"
# What the card says. No numbers, dates, names or links (docs/watch_explore_and_other_games_scope.md, B).
SAME_IDEA_TEXT = "You had the same kind of chance in another game."
# The student's newest missed-mate rows read for one offer. Each is re-checked on the board.
SAME_IDEA_ROWS = 20


def watch_same_idea_on() -> bool:
    """"Another game with this idea" at a Watch stop (scope part B; coordinator decision (a),
    2026-12-22: only mate in one, from the prover). Off unless WATCH_SAME_IDEA=1."""
    return os.environ.get(WATCH_SAME_IDEA_ENV, "0").strip() == "1"


def _san_mates(fen: str, san: str) -> Optional[chess.Move]:
    """The move, when it is legal here and gives checkmate at once; else None."""
    try:
        board = chess.Board(fen)
        move = board.parse_san(san)
    except ValueError:
        return None
    board.push(move)
    return move if board.is_checkmate() else None


def missed_mate_stop(stop: Dict[str, Any]) -> bool:
    """The stop is the student's own move, and the better move there mates at once.

    Same direction as the offer (scope open question 2): "you had the chance". A good move
    the student found, or a mate the opponent was given, is not offered."""
    kind = (stop.get("kinds") or [""])[0]
    branches = stop.get("branches") or []
    if not stop.get("is_user") or kind not in ("played_vs_stronger", "their_gift") or len(branches) < 2:
        return False
    if "mate_in_one" not in (stop.get("ideas") or []):
        return False
    # The better lines: every line from the stop that is not the move played in the game.
    better = [b for b in branches if b and b.get("label") != "played" and not b.get("happened")]
    return bool(stop.get("fen")) and any(_san_mates(stop["fen"], b.get("san") or "") for b in better)


def missed_mate_row(row: Dict[str, Any]) -> bool:
    """The prover's missed mate in one, checked again on the board: the student's colour is to
    move, the chance is legal and mates, and the move played was something else."""
    chances = (((row.get("tactic_opportunity") or {}).get("mate_in_one") or {}).get("chances") or [])
    try:
        board = chess.Board(row.get("fen_before") or "")
        chance = chess.Move.from_uci(str(chances[0]))
    except (ValueError, IndexError):
        return False
    if ("white" if board.turn else "black") != row.get("color") or chance not in board.legal_moves:
        return False
    if row.get("move_uci") == chance.uci():
        return False
    # Another mating move was played: nothing was missed.
    try:
        played = chess.Move.from_uci(str(row.get("move_uci") or ""))
    except ValueError:
        played = None
    if played in board.legal_moves:
        after = board.copy(stack=False)
        after.push(played)
        if after.is_checkmate():
            return False
    board.push(chance)
    return board.is_checkmate()


async def _enabled(user: User) -> bool:
    """Watch is open to every signed-in student (Mohit, 2026-12-09: no per-user gates).

    Was: only users with feature_flags.watch_with_coach.enabled. Since 2026-12-14 the
    worker builds only games a student presses (no automatic builds), which bounds the cost."""
    return user is not None


async def _owned_game(game_id: str, user: User) -> Dict[str, Any]:
    game = await db.games.find_one({"game_id": game_id, **user_scope_filter(user)},
                                   {"_id": 0, "game_id": 1, "user_id": 1})
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    return game


_KEY = re.compile(r"^[a-z0-9]+(?:_[a-z0-9]+)+$")


def _opening(g: Dict[str, Any]) -> str:
    """The opening's name for a student to read, never a code key.

    A Play with Coach game stores the curriculum KEY in opening_name, and the list
    showed "italian_game" and "italian_game_black" (report_2026-12-14). The
    curriculum's own name is used for a key; a key it does not know shows nothing."""
    from services.opening_unified_source import display_name
    raw = str(g.get("opening_name") or "").strip()
    named = display_name(g.get("opening_key") or "") or display_name(raw)
    if named:
        return named
    return "" if _KEY.match(raw) else raw


def _pgn_rating(pgn: str, color: str) -> bool:
    """Whether the PGN carries the player's own rating (what the worker reads first)."""
    tag = "WhiteElo" if color == "white" else "BlackElo"
    return bool(re.search(r'\[' + tag + r'\s+"\d+"\]', pgn or ""))


async def _rating_for(game_id: str) -> Dict[str, Any]:
    """The student's rating for a game whose PGN has none, to store on its queue row.

    A Play with Coach game's PGN is moves only, and the worker stopped at "no rating
    for the player in the PGN": every coach game failed that way in the PC worker's
    log (8 of 8 since 2026-12-03, report_2026-12-14 counted 7 on screen), and 29
    other games too. The worker still reads the PGN's own rating first; this is used
    only when there is none. {} when the PGN has one or no rating can be found."""
    try:
        g = await db.games.find_one({"game_id": game_id}, {"_id": 0, "user_id": 1, "pgn": 1, "user_color": 1})
        if not g or _pgn_rating(g.get("pgn") or "", (g.get("user_color") or "").lower()):
            return {}
        from services.rating_resolver import resolve_coaching_rating
        rating = (await resolve_coaching_rating(db, g.get("user_id"))).get("rating")
        return {"viewer_rating": int(rating)} if rating else {}
    except Exception:  # noqa: BLE001 - the press still queues; the worker says why it failed
        logger.exception("watch: rating for %s", game_id)
        return {}


_speed_cache: Dict[str, Any] = {"at": 0.0, "speed": None}


async def _speed() -> Dict[str, float]:
    """Seconds per position and per stop over the last builds; re-read every ten minutes."""
    if _speed_cache["speed"] is None or time.time() - _speed_cache["at"] > 600:
        history = await db.watch_sessions.find({}, {"_id": 0, "counts": 1, "seconds": 1}
                                               ).sort("created_at", -1).limit(30).to_list(30)
        _speed_cache.update(at=time.time(), speed=progress.rates(history))
    return _speed_cache["speed"]


# Mohit 2026-12-14: "games should be moved in watch only when user asks for it".
# The worker builds only rows a student pressed. Rows it queued by itself before
# that day (source "latest") are never built, so they must not show as "preparing"
# or count as games ahead; one already running when the change went live is still
# shown until its lease runs out.


def _waiting(q: Dict[str, Any] | None) -> bool:
    """Is this queue row going to be built: asked for, or being built right now."""
    q = q or {}
    status = q.get("status")
    if q.get("source") == "pressed":
        return status in ("queued", "running")
    if status == "running":
        return (q.get("lease_until") or "") > datetime.now(timezone.utc).isoformat()
    return False


def _pressed_order(q: Dict[str, Any]) -> str:
    return q.get("pressed_at") or q.get("created_at") or ""


def _ahead_query(q: Dict[str, Any]) -> Dict[str, Any]:
    """Rows the worker takes before this one, in the worker's own order.

    scripts/watch_session_worker.py claims only pressed rows, earliest press
    first; a running row is ahead of everything waiting.
    """
    now = datetime.now(timezone.utc).isoformat()
    return {"$or": [{"status": "running", "source": "pressed"},
                    {"status": "running", "lease_until": {"$gt": now}},
                    {"status": "queued", "source": "pressed", "pressed_at": {"$lt": _pressed_order(q)}}]}


async def _busy() -> int:
    """Games being built or asked for: what a new press would wait behind."""
    now = datetime.now(timezone.utc).isoformat()
    return await db.watch_queue.count_documents(
        {"$or": [{"status": {"$in": ["queued", "running"]}, "source": "pressed"},
                 {"status": "running", "lease_until": {"$gt": now}}]})


async def _press(game_id: str, now: str, extra: Dict[str, Any] | None = None) -> bool:
    """A row the worker queued by itself becomes the student's own when they press.

    Was (2026-12-14 morning): opening the page also did this. Opening is not
    asking; only the press counts."""
    res = await db.watch_queue.update_one(
        {"game_id": game_id, "source": {"$ne": "pressed"},
         # an automatic build that died half-way (its lease ran out) is taken too
         "$or": [{"status": "queued"}, {"status": "running", "lease_until": {"$lt": now}}]},
        {"$set": {"status": "queued", "source": "pressed", "pressed_at": now, "lease_until": None,
                  **(extra or {})}})
    return bool(getattr(res, "modified_count", 0))


async def _progress(q: Dict[str, Any]) -> Dict[str, Any]:
    try:
        worker = await db.watch_worker.find_one({"_id": "pc"}, {"_id": 0})
        ahead = 0
        if q.get("status") == "queued":
            ahead = await db.watch_queue.count_documents(_ahead_query(q))
        return progress.estimate(q, worker, await _speed(), ahead)
    except Exception:  # noqa: BLE001 - the card falls back to the plain "preparing" text
        logger.exception("watch progress for %s", q.get("game_id"))
        return {}


def _stale(doc: Dict[str, Any]) -> bool:
    """Built under older stop rules (2026-12-09: section 9.9 added both sides' mistakes)."""
    return int(doc.get("schema_version") or 0) < SCHEMA_VERSION


def _part(q: Dict[str, Any] | None) -> Dict[str, Any] | None:
    """The stops written so far of a game being built right now (the worker's _REMOTE_STOPS)."""
    part = (q or {}).get("part")
    return part if part and q.get("status") == "running" and not _stale(part) else None


async def _stop_at(game_id: str, ply: int) -> Dict[str, Any]:
    """The stop the student is looking at: of the finished lesson, or one already shown while
    the coach is still writing the later ones."""
    q = await db.watch_queue.find_one({"game_id": game_id, "status": "running"}, {"_id": 0, "status": 1, "part": 1})
    doc = await db.watch_sessions.find_one({"game_id": game_id}, {"_id": 0, "stops": 1})
    stop = next((s for s in ((_part(q) or {}).get("stops") or []) + ((doc or {}).get("stops") or [])
                 if s.get("ply") == ply and s.get("status") == "passed"), None)
    if not stop:
        raise HTTPException(status_code=404, detail="No stop at this move")
    return stop


async def _state(game_id: str) -> Dict[str, Any]:
    doc = await db.watch_sessions.find_one({"game_id": game_id}, {"_id": 0})
    q = await db.watch_queue.find_one({"game_id": game_id}, {"_id": 0})
    status = (q or {}).get("status")
    waiting = _waiting(q)
    # An old session being remade: show the progress, not the old session.
    if doc and not (_stale(doc) and waiting):
        session = public_session(doc)
        session["explore"] = watch_explore_on()
        session["same_idea"] = watch_same_idea_on()
        # A game whose stops all had to be left out did have moments: never "no mistakes".
        # partial: old stops still being checked (trade_check.py); the page asks again.
        state = "ready" if session["stops"] or session.get("partial") else ("no_lesson" if doc.get("stops") else "no_moment")
        return {"state": state, "session": session, "old_rules": _stale(doc)}
    if waiting:
        out = {"state": "preparing", "progress": await _progress(q)}
        part = _part(q)
        if part:
            out["session"] = {**partial_session(part), "explore": watch_explore_on(),
                              "same_idea": watch_same_idea_on()}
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
         "opening_name": 1, "opening_key": 1, "imported_at": 1, "pgn": 1},
    ).sort("imported_at", -1).limit(GAMES_LIMIT).to_list(GAMES_LIMIT)
    games = without_variants(games)
    ids = [g["game_id"] for g in games]
    sessions = {d["game_id"]: d async for d in db.watch_sessions.find(
        {"game_id": {"$in": ids}}, {"_id": 0, "game_id": 1, "schema_version": 1, "counts": 1, "created_at": 1})}
    shown = await _shown(sessions)
    queue = {d["game_id"]: d async for d in db.watch_queue.find({"game_id": {"$in": ids}}, {"_id": 0, "part": 0})}
    worker = await db.watch_worker.find_one({"_id": "pc"}, {"_id": 0})
    speed = await _speed()
    busy = await _busy()
    out = []
    for g in games:
        gid, doc, q = g["game_id"], sessions.get(g["game_id"]), queue.get(g["game_id"]) or {}
        status = q.get("status")
        row = {"game_id": gid, "user_color": g.get("user_color"),
               "opponent": g.get("opponent_name") or g.get("opponent"), "opponent_rating": g.get("opponent_rating"),
               "result": _result_for(g), "played_at": g.get("played_at_utc") or g.get("date_played"),
               "time_control": g.get("time_control"), "opening": _opening(g)}
        if _waiting(q) and (not doc or _stale(doc)):
            row.update(state="preparing", progress=await _progress(q))
        elif doc:
            n, had = shown[gid], int((doc.get("counts") or {}).get("stops") or 0)
            row.update(state="ready" if n else ("no_lesson" if had else "no_moment"), stops=n, old_rules=_stale(doc))
        elif status in ("failed", "unsupported"):
            row.update(state=status)
        else:
            row.update(state="not_started")
        if row["state"] == "not_started" or row.get("old_rules"):
            row["predicted"] = progress.predict(_plies(g.get("pgn") or ""), worker, speed, busy)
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


async def _with_follow_up(state: Dict[str, Any], game: Dict[str, Any], game_id: str) -> Dict[str, Any]:
    """"Try one like it" on the closing card: only ideas the student's own stops
    proved (answer_memory.watch_follow_ups). Step 6, F2. On GET and POST alike:
    the page opens a session with the POST (WatchWithCoach.jsx WatchOverlay)."""
    if state.get("state") == "ready":
        from services.answer_memory import watch_follow_ups
        state["follow_up"] = await watch_follow_ups(
            db, game.get("user_id"), game_id, state["session"].get("stops") or [])
    return state


@router.get("/{game_id}")
async def get_watch(game_id: str, user: User = Depends(get_current_user)):
    if not await _enabled(user):
        raise HTTPException(status_code=404, detail="Not available")
    game = await _owned_game(game_id, user)
    return await _with_follow_up(await _state(game_id), game, game_id)


@router.post("/{game_id}")
async def request_watch(game_id: str, user: User = Depends(get_current_user)):
    if not await _enabled(user):
        raise HTTPException(status_code=404, detail="Not available")
    game = await _owned_game(game_id, user)
    return await _with_follow_up(await _request(game_id, game), game, game_id)


async def _request(game_id: str, game: Dict[str, Any]) -> Dict[str, Any]:
    """The press: queue the game unless its session is ready or on its way."""
    now = datetime.now(timezone.utc).isoformat()
    current = await _state(game_id)
    if current["state"] in ("ready", "no_moment", "no_lesson", "unsupported") and not current.get("old_rules"):
        return current
    rating = await _rating_for(game_id)
    # A row the worker queued by itself before 2026-12-14: the press makes it the student's.
    if await _press(game_id, now, rating):
        return await _state(game_id)
    if current.get("old_rules"):
        # Made under older stop rules: a press remakes it (the old one shows until the new one lands).
        await db.watch_queue.update_one(
            {"game_id": game_id, "status": {"$nin": ["queued", "running"]}},
            {"$set": {"status": "queued", "source": "pressed", "pressed_at": now, "lease_until": None,
                      "attempts": 0, **rating}})
        return await _state(game_id)
    if current["state"] == "preparing":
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
        {"$set": {"status": "queued", "source": "pressed", "pressed_at": now, "lease_until": None, **rating}})
    return await _state(game_id)


class TryMove(BaseModel):
    ply: int
    san: str
    # The help the page showed before the move (answer_memory.WATCH_HELP_ORDER).
    help: Optional[str] = None
    # 2: the second try at this stop in the same visit, after the coach's hint.
    attempt: int = 1


TRY_TIMEOUT_S = 25


def _judge_try_sync(fen: str, san: str, mover_is_user: bool, lines: Dict[str, Any],
                    best_san: Optional[str] = None) -> Dict[str, Any]:
    import chess.engine

    from config import STOCKFISH_PATH
    from services.watch_session.try_move import judge_try
    with chess.engine.SimpleEngine.popen_uci(STOCKFISH_PATH) as eng:
        eng.configure({"Threads": 1, "Hash": 64})
        return judge_try(eng, fen, san, mover_is_user, lines, best_move_san=best_san)


class LineShown(BaseModel):
    ply: int


@router.post("/{game_id}/line-shown")
async def line_shown(game_id: str, body: LineShown, user: User = Depends(get_current_user)):
    """The student pressed "Show me" at a stop of his own game before trying a move.
    Kept so a later try there is recorded as having seen the answer (Step 6b)."""
    if game_id.startswith("model:") or not await _enabled(user):
        return {"kept": False}
    owner = (await _owned_game(game_id, user)).get("user_id")
    stop = await _stop_at(game_id, body.ply)
    if not (stop.get("is_user") and owner and owner == user.user_id):
        return {"kept": False}
    from services.answer_memory import watch_line_shown
    kept = await watch_line_shown(db, user.user_id, game_id, body.ply, stop["fen"])
    return {"kept": any(kept.values())}


@router.get("/{game_id}/same-idea")
async def same_idea(game_id: str, ply: int, exclude: Optional[str] = None, user: User = Depends(get_current_user)):
    """At a stop where the student missed a mate in one: another of their games where they
    missed one too (docs/watch_explore_and_other_games_scope.md, part B).

    Reads the stop, at most SAME_IDEA_ROWS move_observations rows of this student (newest
    first, on the user_id + derived_at index), and the chosen game. Every row is checked
    again on the board before it is offered. {"offer": None} when there is nothing to offer."""
    none = {"offer": None}
    if game_id.startswith("model:") or not watch_same_idea_on() or not await _enabled(user):
        return none
    owner = (await _owned_game(game_id, user)).get("user_id")
    if not owner or owner != user.user_id:
        return none
    if not missed_mate_stop(await _stop_at(game_id, ply)):
        return none
    skip = {game_id, *[g for g in (exclude or "").split(",") if g]}
    rows = await db.move_observations.find(
        {"user_id": owner, "tactic_opportunity.mate_in_one.fires": True},
        {"_id": 0, "game_id": 1, "move_number": 1, "color": 1, "fen_before": 1, "move_uci": 1,
         "tactic_opportunity.mate_in_one.chances": 1},
    ).sort("derived_at", -1).limit(SAME_IDEA_ROWS).to_list(SAME_IDEA_ROWS)
    for row in rows:
        gid = row.get("game_id")
        if not gid or gid in skip or not isinstance(row.get("move_number"), int) or not missed_mate_row(row):
            continue
        game = await db.games.find_one({"game_id": gid, "user_id": owner},
                                       {"_id": 0, "game_id": 1, "pgn": 1, "opening": 1})
        if game and without_variants([game]):
            return {"offer": {"game_id": gid, "move": row["move_number"], "text": SAME_IDEA_TEXT}}
    return none


@router.post("/{game_id}/try")
async def try_move(game_id: str, body: TryMove, user: User = Depends(get_current_user)):
    """The viewer moved a piece at a stop: how good the move is, and the line after it."""
    owner = None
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
        owner = (await _owned_game(game_id, user)).get("user_id")
        stop = await _stop_at(game_id, body.ply)
        from services.watch_session.view import public_stop
        lines = public_stop(stop)["lines"]
    try:
        judged = await asyncio.wait_for(
            asyncio.to_thread(_judge_try_sync, stop["fen"], body.san[:12], bool(stop.get("is_user")), lines,
                              stop.get("best_san")),
            timeout=TRY_TIMEOUT_S)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except asyncio.TimeoutError as exc:
        logger.warning("watch try timed out for %s ply %s", game_id, body.ply)
        raise HTTPException(status_code=504, detail="The coach took too long to read this move") from exc
    if stop.get("is_user") and owner and owner == user.user_id:
        # Step 6 F1, 6b: the move is kept in coach memory with the help the stop gave
        # (answer_memory.watch_help). Only the student's own try: an admin viewing as him is not
        # his answer. Never raises, and the page's answer is unchanged.
        from services.answer_memory import watch_answered
        await watch_answered(db, user.user_id, game_id, body.ply, stop["fen"], judged.get("tier"),
                             kinds=stop.get("kinds") or (), shown=body.help,
                             hinted_retry=body.attempt >= 2 and body.help == "hint")
    return judged
