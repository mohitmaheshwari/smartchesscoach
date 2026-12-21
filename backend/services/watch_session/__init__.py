"""Watch the game with the coach: one session per game (docs/coach_session_engine_scope.md).

build_session() is the whole pipeline for one game: screen every position, pick
every stop, play their lines out, write and check the words. It takes its
engine, its natural-move source and its model call as arguments, so the worker
on Mohit's PC and (later) a server worker run the same code.
"""
from __future__ import annotations

import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional

import chess.engine

from services.watch_session.opening import note_of, opening_name, opening_slot, trap_to_know
from services.watch_session.selection import select_stops, selection_on
from services.watch_session.picker import (MIN_GAP, NaturalMoves, count_silent, game_moves, pick_stops,
                                          screen_game)
from services.watch_session.writer import Ask, write_stop

# Stops are written at the same time (2026-12-09: one after another, a game's words took
# about three minutes). Each stop is one writer call, the checker, and at most one retry.
WRITE_LANES = 8

SCHEMA_VERSION = 8      # 2: the opening name, one opening or known-trap stop, a trap to know (section 8)
                        # 3: stops are the viewer's costly moves and looks-free captures (section 9)
                        # 4: no cap: every costly move, unpunished ones and quiet ones included (2026-12-08)
                        # 5: both sides' costly moves; a trapped piece counts as an early loss (2026-12-09)
                        # 6: any capture that loses nothing on the exchange, judged by Stockfish (9.10, 2026-12-09)
                        # 7: why each line move is played, proved on the board (section 15, 2026-12-09)
                        # 8: a topic at most twice a game, good moves praised, quiet engine-only moves left
                        #    out; repeated ones listed at the end (Step 8, Mohit 2026-12-16)


def build_session(game: Dict[str, Any], viewer_elo: int, natural: NaturalMoves,
                  eng: Optional[chess.engine.SimpleEngine], ask: Ask,
                  on_stage: Optional[Callable[..., None]] = None, pool=None, *,
                  student: Optional[Dict[str, Any]] = None,
                  memory: Optional[Dict[str, str]] = None,
                  on_stops: Optional[Callable[[Dict[str, Any]], None]] = None) -> Dict[str, Any]:
    """game: a `games` row with game_id, pgn and user_color. Returns the watch_sessions row.

    on_stage(stage, **counts) is told when the engine part ends and the writing starts,
    so the waiting card can say which step the game is on. With pool (an EnginePool) the
    engine work runs on all its engines at once and eng is not needed.

    student is what the coach already understands about this player
    (player_coach_file.student_read), read once for the game and given to every stop,
    so the words can put the difficulty he is working on first where a stop shows it.
    With None, every stop is written exactly as it was before.

    memory is the student's coach memory by theme idea (answer_memory.watch_memory), read
    once for the game: it changes which moments are taught (picker.teach_once). With None
    the stops are the ones the game alone gives.

    on_stops(part) is told once the engine part ends, and again each time one more stop is
    written: the same row with the stops written so far, from the start of the game and with
    no gap, and next_ply, the move of the first one still being written. So a student who is
    waiting can watch the first stop while the later ones are still being written."""
    t0 = time.time()
    user_color = (game.get("user_color") or "white").lower()
    moves = game_moves(game.get("pgn") or "")
    rows = screen_game(moves, viewer_elo, user_color == "white", natural, eng, pool=pool)
    slot_job = pool.submit(lambda e: opening_slot(moves, user_color, e)) if pool else None
    selection = None
    if selection_on():
        # Phase 1 (docs/intelligent_watch_scope.md): every proved stop goes to select_stops,
        # which may choose, order and drop them but can return nothing it was not given.
        proved, dropped = pick_stops(rows, moves, eng, pool=pool, memory=memory, teach=False)
        stops, not_shown, selection = select_stops(proved, ask, game=moves, memory=memory, student=student)
        dropped += [{"ply": s["ply"], "move_number": s["move_number"], "kind": s["kinds"][0],
                     "is_user": s["is_user"], "topic": s.get("topic"), "why": "not chosen for this student"}
                    for s in not_shown]
    else:
        stops, dropped = pick_stops(rows, moves, eng, pool=pool, memory=memory)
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
    t1 = time.time()
    if on_stage:
        on_stage("writing", stops=len(stops))
    # Passed only when there is something to pass: with no student the call is the
    # one that shipped, argument for argument.
    kw = {"student": student} if student else {}
    game_row = {
        "schema_version": SCHEMA_VERSION,
        "game_id": game["game_id"],
        "user_id": game.get("user_id"),
        "user_color": user_color,
        "viewer_elo": int(viewer_elo),
        "moves_uci": [m.uci() for m in moves],
        "opening": opening,
        "opening_note": note,
        "trap_to_know": trap_to_know(moves, user_color, skip_keys=passed_traps),
        "dropped": dropped,
        **({"selection": selection} if selection is not None else {}),
    }
    done: List[Optional[Dict[str, Any]]] = [None] * len(stops)
    told = -1

    def tell() -> None:
        nonlocal told
        ready = next((i for i, s in enumerate(done) if s is None), len(done))
        if on_stops and told < ready < len(done):      # all written: the finished session says it
            told = ready
            on_stops({**game_row, "stops": done[:ready], "next_ply": stops[ready]["ply"]})

    tell()
    with ThreadPoolExecutor(max(1, min(WRITE_LANES, len(stops))), thread_name_prefix="watch-write") as ex:
        jobs = {ex.submit(write_stop, s, user_color, ask, **kw): i for i, s in enumerate(stops)}
        for job in as_completed(jobs):
            done[jobs[job]] = {**stops[jobs[job]], **job.result()}
            tell()
    written = [s for s in done if s is not None]
    shown = [s for s in written if s["status"] == "passed"]
    return {
        **game_row,
        "status": "ready",
        "stops": written,
        "memory": memory or {},
        "counts": {"positions": len(rows), "silent": count_silent(rows), "stops": len(written),
                   "shown": len(shown), "held": len(written) - len(shown)},
        "cost_usd": round(sum(s["cost_usd"] for s in written) + float((selection or {}).get("cost_usd") or 0), 4),
        "seconds": {"engine": round(t1 - t0, 1), "writer": round(time.time() - t1, 1)},
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
