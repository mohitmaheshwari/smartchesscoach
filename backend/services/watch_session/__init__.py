"""Watch the game with the coach: one session per game (docs/coach_session_engine_scope.md).

build_session() is the whole pipeline for one game, in two halves (2026-12-10, Mohit:
"part 2 only runs when the student opens it"):

    prepare_session()  screen every position, pick every stop, play their lines out.
                       Engine and Maia only, no AI. Runs in the background.
    write_session()    write and check the words. No engine. Runs when Watch is opened.

What prepare_session returns is plain JSON, so it is saved between the two. They take
their engine, natural-move source and model call as arguments, so the worker on Mohit's
PC and (later) a server worker run the same code.
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

import chess.engine

from services.watch_session.opening import note_of, opening_name, opening_slot, trap_to_know
from services.watch_session.picker import (MIN_GAP, NaturalMoves, count_silent, game_moves, pick_stops,
                                          screen_game)
from services.watch_session.writer import Ask, write_stop

# Stops are written at the same time (2026-12-09: one after another, a game's words took
# about three minutes). Each stop is one writer call, the checker, and at most one retry.
WRITE_LANES = 8

SCHEMA_VERSION = 7      # 2: the opening name, one opening or known-trap stop, a trap to know (section 8)
                        # 3: stops are the viewer's costly moves and looks-free captures (section 9)
                        # 4: no cap: every costly move, unpunished ones and quiet ones included (2026-12-08)
                        # 5: both sides' costly moves; a trapped piece counts as an early loss (2026-12-09)
                        # 6: any capture that loses nothing on the exchange, judged by Stockfish (9.10, 2026-12-09)
                        # 7: why each line move is played, proved on the board (section 15, 2026-12-09)


def build_session(game: Dict[str, Any], viewer_elo: int, natural: NaturalMoves,
                  eng: Optional[chess.engine.SimpleEngine], ask: Ask,
                  on_stage: Optional[Callable[..., None]] = None, pool=None, *,
                  student: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    """Both halves in one go: the finished watch_sessions row for a `games` row."""
    prepared = prepare_session(game, viewer_elo, natural, eng, pool=pool)
    if on_stage:
        on_stage("writing", stops=len(prepared["stops"]))
    return write_session(prepared, ask, student=student)


def prepare_session(game: Dict[str, Any], viewer_elo: int, natural: NaturalMoves,
                    eng: Optional[chess.engine.SimpleEngine], pool=None) -> Dict[str, Any]:
    """The engine half. game: a `games` row with game_id, pgn and user_color.

    Returns everything but the words: the stops are picked and their lines played out,
    and none of them carries a script yet. With pool (an EnginePool) the engine work
    runs on all its engines at once and eng is not needed."""
    t0 = time.time()
    user_color = (game.get("user_color") or "white").lower()
    moves = game_moves(game.get("pgn") or "")
    rows = screen_game(moves, viewer_elo, user_color == "white", natural, eng, pool=pool)
    slot_job = pool.submit(lambda e: opening_slot(moves, user_color, e)) if pool else None
    stops, dropped = pick_stops(rows, moves, eng, pool=pool)
    # Section 8: one opening-slot stop on top of the game stops. A bigger game stop
    # close to it wins, so it never pushes out a middlegame moment.
    slot = slot_job.result() if slot_job else opening_slot(moves, user_color, eng)
    extra, note = slot["stop"], slot["note"]
    if extra and all(abs(extra["ply"] - s["ply"]) >= MIN_GAP for s in stops):
        stops = sorted(stops + [extra], key=lambda s: s["ply"])
    elif extra:
        dropped.append({"ply": extra["ply"], "why": "opening stop too close to a game stop"})
        if "opening" in extra["kinds"]:
            note = note_of(extra)
    opening = opening_name(moves)
    passed_traps = [s["known_trap"]["key"] for s in stops if s.get("known_trap")]
    return {
        "schema_version": SCHEMA_VERSION,
        "game_id": game["game_id"],
        "user_id": game.get("user_id"),
        "user_color": user_color,
        "viewer_elo": int(viewer_elo),
        "moves_uci": [m.uci() for m in moves],
        "opening": opening,
        "opening_note": note,
        "trap_to_know": trap_to_know(moves, user_color, skip_keys=passed_traps),
        "status": "prepared",
        "stops": stops,
        "dropped": dropped,
        "counts": {"positions": len(rows), "silent": count_silent(rows), "stops": len(stops)},
        "seconds": {"engine": round(time.time() - t0, 1)},
        "prepared_at": datetime.now(timezone.utc).isoformat(),
    }


def write_session(prepared: Dict[str, Any], ask: Ask, *, student: Optional[Dict[str, Any]] = None,
                  on_stops: Optional[Callable[[List[Dict[str, Any]]], None]] = None) -> Dict[str, Any]:
    """The words half: a prepared session in, the watch_sessions row out. Never runs an engine.

    student is what the coach already understands about this player
    (player_coach_file.student_read), read once for the game and given to every stop,
    so the words can put the difficulty he is working on first where a stop shows it.
    With None, every stop is written exactly as it was before.

    on_stops(stops) is given the stops written so far, counted from the start of the game
    with no gap, each time there is one more: a viewer who has opened Watch can see the
    first stop while the later ones are still being written."""
    t0 = time.time()
    stops, user_color = prepared["stops"], prepared["user_color"]
    # Passed only when there is something to pass: with no student the call is the
    # one that shipped, argument for argument.
    kw = {"student": student} if student else {}
    done: List[Optional[Dict[str, Any]]] = [None] * len(stops)
    told = 0
    with ThreadPoolExecutor(max(1, min(WRITE_LANES, len(stops))), thread_name_prefix="watch-write") as ex:
        jobs = {ex.submit(write_stop, s, user_color, ask, **kw): i for i, s in enumerate(stops)}
        for job in as_completed(jobs):
            i = jobs[job]
            done[i] = {**stops[i], **job.result()}
            ready = next((k for k, s in enumerate(done) if s is None), len(done))
            if on_stops and told < ready < len(done):
                told = ready
                on_stops(done[:ready])
    written = [s for s in done if s is not None]
    shown = [s for s in written if s["status"] == "passed"]
    row = {k: v for k, v in prepared.items() if k != "prepared_at"}
    return {
        **row,
        "status": "ready",
        "stops": written,
        "counts": {**prepared["counts"], "stops": len(written),
                   "shown": len(shown), "held": len(written) - len(shown)},
        "cost_usd": round(sum(s["cost_usd"] for s in written), 4),
        "seconds": {**prepared["seconds"], "writer": round(time.time() - t0, 1)},
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
