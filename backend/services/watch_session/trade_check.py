"""Old Watch lessons whose lines stop inside a trade: checked by the engine before they are shown.

Lessons saved before 20 Dec 2026 could cut a line in the middle of a trade (lines.trade_left).
Their piece counts then read the half-trade: s30, "you give a queen for a rook", where the
next move, Rxg6, takes the queen back. R155 measured 20 such lessons a student could open,
of 180 (R155\\watch\\m2_*.json). The fix happens when a lesson is shown. Nothing saved is
rewritten.

A stop is checked when one of its lines is old (no trade_done) and its words count pieces.
On first open such a stop is held, and the check runs in the background, one stop at a time,
on the backend's shared engine pool (engine_pool.warm_engine_scope). The pool is borrowed for
one search at a time, so the website's own searches are never queued behind a whole stop.
Depth 18, cleared hash, Threads=1 (the pool's), as the Watch writer does.

The check, per old line: if the engine's next move changes the material, the line stopped in
a trade. That line is made again with lines.branch, as a new lesson would make it. Then the
words are checked against the lines with writer.code_checks (the piece checks only).
  - No line stopped in a trade: the stop is shown as saved (the usual checks still run).
  - The words pass: the stop is shown, with its finished lines.
  - The words fail: the stop stays held.
  - The engine fails or times out: the stop stays held (fail closed). It is tried again
    after RETRY_AFTER_S.
Results are kept in memory, by session (game_id + created_at) and stop (ply).
"""
from __future__ import annotations

import copy
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Dict, List, Optional, Tuple

import chess
import chess.engine

logger = logging.getLogger(__name__)

DEPTH = 18
# One stop's check may take this long before it counts as failed (the stop stays held).
STOP_TIMEOUT_S = 120.0
# A failed check is tried again after this long.
RETRY_AFTER_S = 600.0
MAX_KEPT = 20000

PASS, HOLD, PENDING = "pass", "hold", "pending"

# The checks that read a line's piece count.
PIECE_CHECKS = frozenset({
    "pieces_not_the_lines", "nothing_back_but_took", "nothing_back_not_proved",
    "nothing_back_but_takes_back", "nothing_back_but_better",
    "count_on_a_trade_that_cost_nothing", "trade_told_as_lost"})

_lock = threading.Lock()
# key -> (state, stop with its finished lines or None, when)
_results: Dict[Tuple[Any, Any, Any], Tuple[str, Optional[Dict[str, Any]], float]] = {}
# Keys whose check failed (engine error or timeout), so they are tried again later.
_failed: set = set()
_executor = ThreadPoolExecutor(1, thread_name_prefix="watch-trade-check")


def _key(doc: Dict[str, Any], stop: Dict[str, Any]) -> Tuple[Any, Any, Any]:
    return (doc.get("game_id"), doc.get("created_at"), stop.get("ply"))


def _old(branch: Dict[str, Any]) -> bool:
    """A line saved before lines were played to the end of a trade. The game's own line is
    left alone: the game's later moves are not in the saved stop."""
    return bool(branch.get("line_san")) and not branch.get("happened") and not branch.get("trade_done")


def _counts_pieces(script: Dict[str, Any]) -> bool:
    """Do the words say what each side loses, gets or takes? (The words the piece checks read.)"""
    from services.watch_session import writer
    from services.watch_session.false_claims import _TAKES_YOUR
    from services.watch_session.lesson_checks import _COUNT
    from services.watch_session.same_piece import _NOTHING

    for where, text in writer._texts(script or {}):
        text = text or ""
        if (writer._BALANCE.search(text) or writer._NOTHING_BACK.search(text) or _NOTHING.search(text)
                or _TAKES_YOUR.search(text) or (where == "remember" and _COUNT.search(text))):
            return True
    return False


def needs_check(stop: Dict[str, Any]) -> bool:
    return any(_old(b) for b in stop.get("branches") or []) and _counts_pieces(stop.get("script") or {})


class _PoolEngine:
    """lines.branch's engine, borrowing one engine from the shared pool for each search."""

    def __init__(self, borrow: Callable[[], Any], deadline: float):
        self.borrow, self.deadline = borrow, deadline

    def analyse(self, board: chess.Board, limit: chess.engine.Limit, **kw: Any) -> Any:
        if time.monotonic() > self.deadline:
            raise TimeoutError("trade check took too long")
        with self.borrow() as eng:
            try:
                eng.configure({"Clear Hash": None})
            except Exception:  # noqa: BLE001 - an engine without the button still answers
                pass
            return eng.analyse(board, limit, **kw)


def _pool_borrow():
    from services.engine_pool import warm_engine_scope
    return warm_engine_scope(full_strength=True)


def _user_color(doc: Dict[str, Any], stop: Dict[str, Any]) -> str:
    if doc.get("user_color") in ("white", "black"):
        return doc["user_color"]
    mover = stop.get("mover")
    return mover if stop.get("is_user") else {"white": "black", "black": "white"}.get(mover, "white")


def check_stop(stop: Dict[str, Any], user_color: str, eng: Any) -> Tuple[str, Optional[Dict[str, Any]]]:
    """(PASS, the stop with its finished lines) or (HOLD, None). Raises when the engine fails."""
    from services.watch_session import lines as L
    from services.watch_session import writer

    out = copy.deepcopy(stop)
    start = chess.Board(stop["fen"])
    changed = False
    for br in out.get("branches") or []:
        if not _old(br):
            continue
        end = start.copy()
        try:
            for san in br["line_san"]:
                end.push_san(san)
        except ValueError:
            continue
        if end.is_game_over():
            continue
        pv = (eng.analyse(end, chess.engine.Limit(depth=DEPTH)).get("pv") or [])[:2]
        bal = L._balance(end, pv)
        if not bal or bal[0] == 0:
            continue                      # the next move takes nothing: the trade was over
        took_on = chess.parse_square(br["takes_back_on"]) if br.get("takes_back_on") else None
        made = L.branch(eng, start.copy(), chess.Move.from_uci(br["uci"]), br["label"], DEPTH, took_on=took_on)
        br.update({k: v for k, v in made.items() if k not in ("label", "happened")})
        changed = True
    if not changed:
        return PASS, stop                 # no line stopped in a trade: the usual checks decide
    script = writer.finish_script(copy.deepcopy(out.get("script") or {}), out)
    if any(p["check"] in PIECE_CHECKS for p in writer.code_checks(script, out, user_color)):
        return HOLD, None
    return PASS, out


def _run(key: Tuple[Any, Any, Any], stop: Dict[str, Any], user_color: str,
         borrow: Callable[[], Any]) -> None:
    try:
        state, shown = check_stop(stop, user_color, _PoolEngine(borrow, time.monotonic() + STOP_TIMEOUT_S))
    except Exception as exc:  # noqa: BLE001 - fail closed: the stop stays held
        logger.warning("watch_trade_check failed game=%s ply=%s: %r", key[0], key[2], exc)
        with _lock:
            _results[key] = (HOLD, None, time.monotonic())
            _failed.add(key)
        return
    with _lock:
        _results[key] = (state, shown, time.monotonic())
        _failed.discard(key)


def verdict(doc: Dict[str, Any], stop: Dict[str, Any], *, start: bool = True,
            borrow: Optional[Callable[[], Any]] = None) -> Tuple[str, Dict[str, Any]]:
    """What to do with one passed stop now: (PASS, stop to show), (HOLD, stop) or (PENDING, stop).

    A stop that needs no check passes as saved. start=False only reads: it never starts a check
    (for counts across many lessons)."""
    if not needs_check(stop):
        return PASS, stop
    key = _key(doc, stop)
    now = time.monotonic()
    with _lock:
        got = _results.get(key)
        if got and got[0] == HOLD and key in _failed and now - got[2] >= RETRY_AFTER_S:
            got = None                    # a failed check is tried again
        if got:
            state, shown, _ = got
            return state, (shown if state == PASS and shown is not None else stop)
        if not start:
            return PENDING, stop
        if len(_results) > MAX_KEPT:
            _results.clear()
            _failed.clear()
        _results[key] = (PENDING, None, now)
        _failed.discard(key)
    _executor.submit(_run, key, copy.deepcopy(stop), _user_color(doc, stop), borrow or _pool_borrow)
    with _lock:
        state, shown, _ = _results.get(key) or (PENDING, None, now)
    return state, (shown if state == PASS and shown is not None else stop)


def _forget() -> None:
    """Tests: drop every kept result."""
    with _lock:
        _results.clear()
        _failed.clear()
