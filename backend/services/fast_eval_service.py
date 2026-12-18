"""
Fast Eval Service
==================

Ultra-fast Stockfish evaluation for pending move assessment.
Target: P95 < 400ms, P99 < 500ms.

Strategy:
  - Keep Stockfish warm (long-lived process)
  - 2-pass eval: Pass A (depth 8, ~100ms), Pass B only if risky (~150ms)
  - Cache eval_before from session
  - Hard timeout at 400ms
  - No LLM, no deep search, no opening lookups
"""

import chess
import chess.engine
import logging
import os
import queue
import time
import threading
from typing import Optional, Dict, Tuple
from config import STOCKFISH_PATH
from services.realtime_coaching_feedback import quality_for_loss

logger = logging.getLogger(__name__)

# ─── WARM ENGINE POOL ─────────────────────────────────────────────
#
# This used to be ONE module-global engine shared by every caller. The
# production backend runs `uvicorn server:app` with no --workers
# (docker/supervisord.conf:15, Dockerfile.backend:56), so that was one engine
# for every student at once, and evaluate_unified_pending hands fast_eval to a
# thread executor -- students moving at the same moment really did arrive at
# the same engine at the same moment. UCI is one command at a time, and
# python-chess funnels every analyse() through one protocol event loop, so
# concurrent callers did not merely queue. Measured locally
# (concurrency_table.py, 6.Qg4 from game 90c6f085, a real 883cp blunder):
#
#   1 caller  -- 1453ms, graded 1/1, named 1/1
#   2 callers --  235ms median, graded 2/2
#   4 callers --  one call never came back; the rest returned in 16ms
#   8 callers --  all eight returned in under 16ms, none graded
#
# A 16ms answer is not a search. Past two callers the protocol broke
# (asyncio InvalidStateError raised from inside chess/engine.py's own
# callbacks) and the engine never healed, because only EngineTerminatedError
# reached _restart_engine -- every other failure was swallowed into a result.
#
# One engine per in-flight caller, checked out for the whole call, is the fix.
# Each is Threads: 1, exactly as before, so the pool costs cores only while
# students are actually moving.

_engine_lock = threading.Lock()
# LIFO: the most recently used engine comes back first, so a quiet box keeps
# re-using one warm process instead of rotating coldly through all of them.
_engine_pool: "queue.LifoQueue" = queue.LifoQueue()
_engines_made = 0

# Sized from cores, overridable per deployment. The cap matters more than the
# exact number: each engine is one Stockfish thread, and the backend container
# shares its box with the website.
_POOL_SIZE = max(1, int(os.getenv("FAST_EVAL_ENGINES") or 0)
                 or min(4, max(1, (os.cpu_count() or 2) - 1)))

# Marks an engine this module made, so an engine handed in by a test's
# patched _get_engine is never pushed into the real pool.
_POOL_MARK = "_fast_eval_pooled"

# How long a caller waits for a busy pool before giving up. Waiting for ever
# was the first version, and it had one way to hang that no code review of the
# borrowers can rule out: an engine that WEDGES is never handed back, because a
# hang raises nothing for `broken=True` to catch. Enough wedges and every
# student waits for ever. Five seconds is longer than any legitimate single
# card (measured p50 2.7s at eight simultaneous callers) and short enough that a
# wedge surfaces as one honest "not evaluated" instead of a dead page.
_POOL_WAIT_S = float(os.getenv("FAST_EVAL_ENGINE_WAIT_S") or 5.0)


class EnginePoolBusy(RuntimeError):
    """No engine came free in time. Every caller already treats a failure here
    as 'cannot evaluate' -- an honest stub, a quiet verifier, or the coach's
    own private-engine fallback."""


# A thread that already holds an engine gets the SAME one back if it borrows
# again, instead of queueing behind itself. No borrower nests today -- every
# `with warm_engine_scope` body was read, the only one that calls out
# (coach_blunder_guard.select_sound_coach_move) does not borrow, and no body
# holds an engine across an `await` -- but a future call site that nests would
# otherwise deadlock the whole site, and one thread cannot run two searches at
# once, so sharing within a thread is safe where sharing across threads is not.
_held = threading.local()


def _spawn_engine() -> chess.engine.SimpleEngine:
    """Start one Stockfish, configured exactly as the single engine was."""
    try:
        engine = chess.engine.SimpleEngine.popen_uci(STOCKFISH_PATH)
        engine.configure({"Threads": 1, "Hash": 64})
    except Exception as e:
        logger.error(f"Fast eval: Failed to start Stockfish: {e}")
        raise
    try:
        setattr(engine, _POOL_MARK, True)
    except Exception:  # pragma: no cover - SimpleEngine takes attributes
        pass
    logger.info("Fast eval: Stockfish engine warmed up")
    return engine


def _get_engine() -> chess.engine.SimpleEngine:
    """Check out a warm engine. The caller MUST hand it back.

    Kept under its original name because it is the seam the tests patch and
    the one fast_eval_lines imports. What changed is that the answer is now
    one engine OUT OF A POOL rather than the single shared process, and that
    it is on loan until _release_engine takes it back.
    """
    global _engines_made

    # Already holding one on this thread? Lend it again rather than queue
    # behind ourselves. See the _held comment above.
    if getattr(_held, "engine", None) is not None:
        _held.depth += 1
        return _held.engine

    engine = None
    try:
        engine = _engine_pool.get_nowait()
    except queue.Empty:
        pass

    if engine is None:
        with _engine_lock:
            room = _engines_made < _POOL_SIZE
            if room:
                _engines_made += 1
        if room:
            try:
                engine = _spawn_engine()
            except Exception:
                with _engine_lock:
                    _engines_made -= 1
                raise
        else:
            # Every engine is busy. Waiting here is the honest cost: the caller
            # queues for a whole engine instead of interleaving commands into
            # one. It gives up rather than waiting for ever -- see _POOL_WAIT_S.
            try:
                engine = _engine_pool.get(timeout=_POOL_WAIT_S)
            except queue.Empty:
                raise EnginePoolBusy(
                    f"no Stockfish free after {_POOL_WAIT_S:.0f}s "
                    f"({_POOL_SIZE} in the pool)"
                ) from None

    _held.engine = engine
    _held.depth = 1
    return engine


def _release_engine(engine, broken: bool = False) -> None:
    """Hand a checked-out engine back, or throw it away if it misbehaved.

    `broken` covers ANY exception that escaped while this engine was on loan,
    not just EngineTerminatedError. That is deliberate: the old code only
    restarted on EngineTerminatedError, so a corrupted protocol -- which
    raises plain InvalidStateError -- was returned to service and poisoned
    every later call for the life of the process.

    A thread that borrowed the same engine more than once gives it back on the
    OUTERMOST release only, so an inner borrower cannot hand away an engine the
    outer one is still using. `broken` from any depth still discards it.
    """
    global _engines_made
    if not getattr(engine, _POOL_MARK, False):
        return  # not ours (a test's scripted engine); nothing to give back

    if getattr(_held, "engine", None) is engine:
        _held.depth = getattr(_held, "depth", 1) - 1
        if broken:
            _held.depth = 0  # nobody may keep using an engine we are killing
        if _held.depth > 0:
            return
        _held.engine = None

    if not broken:
        _engine_pool.put(engine)
        return

    # Unmark it BEFORE killing it, so any later release of the same object --
    # an outer borrower finishing after an inner one broke, or a plain double
    # release -- reads it as "not ours" and cannot put a dead engine back into
    # the pool for the next student.
    try:
        setattr(engine, _POOL_MARK, False)
    except Exception:  # pragma: no cover
        pass
    with _engine_lock:
        _engines_made -= 1
    try:
        engine.quit()
    except Exception:
        # Same leak as StockfishEngine.stop(): a wedged engine refuses to
        # quit and the process is orphaned. close() kills the transport so it
        # cannot outlive us.
        try:
            engine.close()
        except Exception:
            logger.warning("fast_eval engine would not close", exc_info=True)


def _restart_engine():
    """Throw away every idle pooled engine.

    Kept for the callers that import it. Under the pool a crashed engine is
    discarded by its own caller through _release_engine(broken=True), so this
    no longer has to be the crash path -- it only drains what is idle, and
    engines still on loan are discarded when their own calls finish.
    """
    global _engines_made
    while True:
        try:
            dead = _engine_pool.get_nowait()
        except queue.Empty:
            break
        try:
            setattr(dead, _POOL_MARK, False)  # cannot be re-pooled once killed
        except Exception:  # pragma: no cover
            pass
        with _engine_lock:
            _engines_made -= 1
        try:
            dead.quit()
        except Exception:
            try:
                dead.close()
            except Exception:
                logger.warning("fast_eval engine would not close", exc_info=True)


# ─── FAST EVAL ────────────────────────────────────────────────────

PASS_A_NODES = 80000   # ~200ms — deeper for accuracy
PASS_B_NODES = 150000  # ~350ms — confirm serious mistakes
# Measured on an idle box (load 2.6), three consecutive calls on one position:
# depth=0 at 999ms, then depth=10 at 1489ms and 1475ms. The two passes need
# ~1480ms together, so an 800ms budget bailed after PASS A on a cold engine
# and returned depth 0 -- which downstream had to treat as "no verdict".
# 1500 lets the search it already started actually finish. The client waits
# 3000ms (EVAL_TIMEOUT_MS in useCoachFlow.js), so this stays well inside what
# the browser is willing to wait for.
HARD_TIMEOUT_MS = 1500
# What we report when the search did not happen. Deliberately NOT "good" --
# see _timeout_result.
UNKNOWN_QUALITY = "unknown"


def fast_eval(
    fen_before: str,
    uci_move: str,
    cached_eval_before: Optional[float] = None,
    user_rating: int = 1200,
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
            "best_move": str,  # SAN; "" when the student played the top move
            "played_is_best": bool,  # the move IS this search's first choice
            "move_quality": str,  # good/inaccuracy/mistake/blunder
            "depth": int,
            "nodes": int,
            "elapsed_ms": float,
        }
    """
    start = time.monotonic()
    engine = None
    broke = False

    try:
        board_before = chess.Board(fen_before)
        move = chess.Move.from_uci(uci_move)

        if move not in board_before.legal_moves:
            return _timeout_result(cached_eval_before)

        side_to_move = board_before.turn  # WHITE or BLACK
        engine = _get_engine()

        # ─── EVAL BEFORE AND BEST MOVE: ONE SEARCH ─────
        # The cached score is not used when it would split the pair. A cached
        # eval_before with a separately searched best move is how the card came
        # to name a move its own numbers score worse.
        before_score, best_move_uci, best_move_san = _search_before(
            engine, board_before, PASS_A_NODES)
        eval_before = (before_score if before_score is not None
                       else (cached_eval_before if cached_eval_before is not None else 0.0))

        elapsed = (time.monotonic() - start) * 1000
        if elapsed > HARD_TIMEOUT_MS:
            # Out of budget BEFORE the move itself was searched. Passing
            # eval_before as eval_after made cp_loss 0, which classifies as
            # "good" -- a verdict on a move we never looked at.
            return _timeout_result(eval_before)

        # ─── EVAL AFTER (position after user's move) ─────
        board_after = board_before.copy()
        board_after.push(move)

        eval_after = _quick_eval(engine, board_after, PASS_A_NODES)

        elapsed = (time.monotonic() - start) * 1000
        if elapsed > HARD_TIMEOUT_MS:
            return _build_result(eval_before, eval_after, best_move_san, side_to_move,
                                 8, PASS_A_NODES, elapsed,
                                 played_is_best=(best_move_uci == uci_move),
                                 user_rating=user_rating)

        # ─── PASS B ─────
        cp_loss_raw = _compute_cp_loss(eval_before, eval_after, side_to_move)
        deep_pass_ran = False

        # Deeper whenever PASS A is about to make a CLAIM: the student did not
        # play its first choice, and its loss is big enough at this student's
        # rating to put a better move in front of them.
        #
        # PASS A is not steady enough to make that claim. Measured on the four
        # moves the tester reported (game 90c6f085, report_2026-12-14,
        # "Retest after releases 96-98"), 8 runs of each unchanged position:
        # at 80,000 nodes the engine's own first choice flips between runs --
        # Nc3/Nf3 on move 3, f4/Nf3 on move 6, Be3/Rb1/Rg3 on move 14 -- and
        # the card printed that flip as "Best:". All four had a PASS A loss
        # under 80, so none of them was ever looked at again.
        #
        # With this branch, over the same 8 runs: 3.Nc3, 6.f4 and 7.Nf3 name
        # a better move 0/8 at every band (before: three false "Best:" lines),
        # and 14.Be3 names Rb1 or nothing -- never e5, which was the move the
        # card actually showed and which a 1,000,000-node search scores WORSE
        # than the move played.
        #
        # The rating test is what keeps the cost down. A plain "not the top
        # move" would deepen a large share of all moves -- how large is not
        # measured, but a student at this level plays something other than the
        # engine's first choice often -- and PASS B is 150,000 nodes. A move
        # whose loss is under the student's own band is one the card says
        # nothing about anyway, so there is no claim to verify and no reason
        # to pay for the search. Same grader as the card's, so the two can
        # never disagree about what counts as cheap.
        _pass_a_would_name_a_move = (
            best_move_uci != uci_move
            and quality_for_loss(cp_loss_raw, user_rating)
            not in ("excellent", "good")
        )
        if cp_loss_raw >= 80 or _pass_a_would_name_a_move:
            eval_after_deep = _quick_eval(engine, board_after, PASS_B_NODES)
            eval_after = eval_after_deep

            # The position BEFORE is re-searched at the same depth, from the
            # same call that gives the deeper best move. Pass B used to deepen
            # only the after-score and the best move, so the loss compared a
            # shallow before with a deep after and the "better" move came from
            # a search the grade never saw.
            deep_score, deep_uci, deep_san = _search_before(
                engine, board_before, PASS_B_NODES)
            if deep_score is not None:
                eval_before = deep_score
            if deep_san:
                best_move_uci, best_move_san = deep_uci, deep_san
            deep_pass_ran = True

        # ─── THE GAP ─────
        # One search scoring the named move and the played move as roots, so
        # the two numbers can honestly be subtracted. Under MIN_NAMING_GAP_CP
        # the card says nothing and grades the move good -- the search cannot
        # tell those two moves apart, so there is no better move to name. See
        # MIN_NAMING_GAP_CP for the measurement.
        gap_cp = None
        if deep_pass_ran and best_move_uci and best_move_uci != uci_move:
            gap_cp = _gap_between(engine, board_before, best_move_uci,
                                  uci_move, PASS_B_NODES)

        elapsed = (time.monotonic() - start) * 1000
        return _build_result(eval_before, eval_after, best_move_san, side_to_move,
                             10 if deep_pass_ran else 8,
                             PASS_B_NODES if deep_pass_ran else PASS_A_NODES,
                             elapsed,
                             played_is_best=(best_move_uci == uci_move),
                             user_rating=user_rating,
                             deep_pass_ran=deep_pass_ran,
                             gap_cp=gap_cp)

    except chess.engine.EngineTerminatedError:
        logger.warning("Fast eval: engine crashed, discarding it")
        broke = True
        return _timeout_result(cached_eval_before)
    except Exception as e:
        logger.error(f"Fast eval failed: {e}")
        # Suspect, not just unlucky. Before the pool, only a terminated engine
        # was replaced, so a protocol that had started raising plain
        # InvalidStateError stayed in service and every later card came back
        # unevaluated for the life of the process.
        broke = True
        return _timeout_result(cached_eval_before)
    finally:
        if engine is not None:
            _release_engine(engine, broken=broke)


def _white_pawns(info: Dict) -> float:
    """An engine answer as pawns from White's perspective."""
    score = info["score"].white()
    if score.is_mate():
        # Compared, not `.mate() > 0`: a delivered checkmate is mate in 0, and
        # reading that as "not positive" graded White's mating move a blunder.
        return 100.0 if score > chess.engine.Cp(0) else -100.0
    cp = score.score()
    return cp / 100.0 if cp is not None else 0.0


def _fresh_search() -> dict:
    """Kwargs that make the next analyse start from an empty table.

    Engines come from a shared pool, so the one that grades this move has
    usually just searched a DIFFERENT position for another student, and
    Stockfish keeps that work in its transposition table. The next search
    then starts from someone else's hash and returns a different number.

    Measured on one position at PASS_B_NODES, the table dirtied by another
    position before each call: the gap came back 12, 6, 5, 10, 12 and -1
    centipawns. One run put the "better" move BELOW the played one. With the
    table cleared: 12 six times out of six. smartchesscoach-86 saw 16, 14 and
    then 71 on the tester's Qd5 vs Qd7, where 71 crosses MIN_NAMING_GAP_CP --
    so the same position could name a move on one request and stay quiet on
    the next, purely by who held the engine before.

    A fresh ``game`` object makes python-chess send ucinewgame and wait for
    isready. That is the portable UCI reset; Stockfish's "Clear Hash" button
    is equally stable (spread 0 both ways) but engine-specific, and measured
    slower -- 336ms against 314ms, with 293ms for no reset at all.

    One grade must not depend on who used the engine before, so every search
    behind a card takes this, not only the gap.
    """
    return {"game": object()}


def _quick_eval(engine: chess.engine.SimpleEngine, board: chess.Board, nodes: int) -> float:
    """Get eval in centipawns/100 (from White's perspective)."""
    try:
        return _white_pawns(engine.analyse(
            board, chess.engine.Limit(nodes=nodes), **_fresh_search()))
    except Exception:
        return 0.0


def _search_before(
    engine: chess.engine.SimpleEngine, board: chess.Board, nodes: int,
) -> Tuple[Optional[float], str, str]:
    """One search of the position: (score in pawns, best UCI, best SAN).

    The score and the best move MUST come from the same search. When they did
    not, the card could name a "better" move the card's own numbers score
    worse — the tester's 20.Qb5+ at -6.60 with "Best: Qc4" at -7.20
    (report_2026-12-14, R81-84 retest). The score is None when the search
    failed, so a caller can tell "no answer" from "zero".
    """
    try:
        info = engine.analyse(
            board, chess.engine.Limit(nodes=nodes), **_fresh_search())
    except Exception:
        return None, "", ""
    pv = info.get("pv") or []
    if not pv:
        return _white_pawns(info), "", ""
    return _white_pawns(info), pv[0].uci(), board.san(pv[0])


# Below this, the card names no better move and grades the move good.
#
# Measured on 14.Be3, the tester's own quiet move, the SAME unchanged position,
# multipv=5, three runs at each budget, root moves compared inside ONE search:
#
#   80,000 nodes    top = Rb1, Rb1, Rb1      Be3 outside the top 5 twice
#   150,000 nodes   top = Rg3, Be3, Rg3      Be3 +0cp, -8cp, -23cp
#   400,000 nodes   top = Rb1, Rg3, Rb1      Be3 -5cp, -16cp, -16cp
#   1,000,000       top = Rb1, Rb1, Rb1      Be3 outside the top 5 twice
#
# The engine's own first choice flips at EVERY budget, a million nodes
# included, and the top three candidates sit 10-40cp apart. So a "better move"
# inside that spread is not a finding, it is the search disagreeing with
# itself: on that position the card named Rb1, which a 1,000,000-node
# multipv search scores 11cp off the top against Be3's 8cp -- worse than the
# move the student actually played.
#
# 50 is the coordinator's number (2026-12-14), above the 40cp spread measured
# here. It is deliberately ONE number for every band, and it floors every band:
# the measured first non-good loss is 31cp at 600-800, 21 at 1000-1200, 11 at
# 1400-1600 and 6 at 1800+, so all nine bands get quieter, not just the strong
# ones. See report_2026-12-14 and
# memory/project_pass_a_cannot_name_a_best_move.md.
MIN_NAMING_GAP_CP = 50


def _gap_between(
    engine: chess.engine.SimpleEngine,
    board_before: chess.Board,
    best_uci: str,
    played_uci: str,
    nodes: int,
    depth: Optional[int] = None,
) -> Optional[int]:
    """How much better is `best_uci` than `played_uci`, in ONE search?

    `depth`, when given, searches to that depth instead of `nodes`.

    Both moves are scored as roots of the SAME search, which is the only frame
    in which the two numbers can be subtracted. cp_loss compares a search of
    the position BEFORE with a search of the position AFTER -- a ply deeper and
    from the other side -- and that frame inflates (see
    memory/project_eval_after_frame_is_inconsistent.md).

    Returns None when the engine could not answer, which a caller must read as
    "nobody knows", never as "the gap is small".
    """
    try:
        roots = [chess.Move.from_uci(best_uci), chess.Move.from_uci(played_uci)]
    except Exception:
        return None
    if roots[0] == roots[1]:
        return 0
    if any(m not in board_before.legal_moves for m in roots):
        return None
    try:
        infos = engine.analyse(
            board_before,
            chess.engine.Limit(depth=depth) if depth else chess.engine.Limit(nodes=nodes),
            multipv=2, root_moves=roots, **_fresh_search(),
        )
    except Exception:
        return None
    if not isinstance(infos, list):
        infos = [infos]

    scored = {}
    for info in infos:
        pv = info.get("pv") or []
        if not pv:
            continue
        # The score is read from the MOVER's side, so a gap is positive when
        # the first move really is the better one, for Black as for White.
        score = info.get("score")
        if score is None:
            continue
        pov = score.pov(board_before.turn)
        scored[pv[0].uci()] = pov.score(mate_score=10000)

    if best_uci not in scored or played_uci not in scored:
        return None
    if scored[best_uci] is None or scored[played_uci] is None:
        return None
    return int(scored[best_uci] - scored[played_uci])


def _compute_cp_loss(eval_before: float, eval_after: float, side_to_move: chess.Color) -> int:
    """Compute centipawn loss from side-to-move's perspective. Always positive."""
    if side_to_move == chess.WHITE:
        return max(0, int((eval_before - eval_after) * 100))
    else:
        return max(0, int((eval_after - eval_before) * 100))


def _build_result(
    eval_before: float, eval_after: float, best_move: str,
    side_to_move: chess.Color, depth: int, nodes: int, elapsed_ms: float,
    played_is_best: bool = False, user_rating: int = 1200,
    deep_pass_ran: bool = False, gap_cp: Optional[int] = None,
) -> Dict:
    if played_is_best:
        # The search that produced eval_before chose this very move, so
        # eval_before IS the engine's score for the position after it. Two
        # separate searches of the two positions disagree by a few centipawns,
        # and that noise is what graded the engine's own first choice an
        # "Inaccuracy" on the tester's 9.Qb3 (report_2026-12-14, R81-84).
        eval_after = eval_before
    cp_loss = _compute_cp_loss(eval_before, eval_after, side_to_move)
    # depth 0 means the search did not happen. A cp_loss of 0 then means
    # "we compared a position with itself", not "the move was fine".
    #
    # quality_for_loss, not a ladder of this file's own: a fixed 300/120/60
    # was a THIRD grader beside quality_for_change and postgame_analysis,
    # and it graded an 800 and an 1900 alike.
    quality = (quality_for_loss(cp_loss, user_rating) if depth > 0
               else UNKNOWN_QUALITY)

    # ─── THE GAP DECIDES BOTH, OR NEITHER ─────
    # `gap_cp` is the named move and the played move scored as roots of ONE
    # search (_gap_between). Under MIN_NAMING_GAP_CP the search cannot tell the
    # two moves apart, so there is nothing to name AND nothing to mark down:
    # the grade goes to "good" as well, because "Inaccuracy" with no reason
    # beside it is the worst of both. One quantity, one answer.
    #
    # It only ever makes a card QUIETER. A gap at or above the floor changes
    # nothing, and gap_cp None -- the engine could not answer -- changes
    # nothing either, because "nobody knows" must never read as "it was fine".
    gap_closed_the_card = (
        gap_cp is not None
        and gap_cp < MIN_NAMING_GAP_CP
        and quality not in ("excellent", "good", UNKNOWN_QUALITY)
    )
    if gap_closed_the_card:
        quality = "good"
        cp_loss = max(0, gap_cp)

    return {
        "eval_before": round(eval_before, 2),
        "eval_after": round(eval_after, 2),
        "cp_loss": cp_loss,
        # TWO fields, because two questions are being asked.
        #
        # best_move is what to put in front of the STUDENT, so it is blank
        # unless the move actually cost them something at their own rating.
        # On the tester's 10.Nxc3 the card said "Best: a3" over a move that
        # lost nothing: at this depth the engine simply preferred another
        # move by a few centipawns, and naming it tells the student their
        # good move was not good (report_2026-12-14, R81-84 retest).
        #
        # It is also blank unless the DEEPER pass is what named it. PASS A's
        # own first choice flips between runs of the same position, and that
        # flip is what the card printed as "Best:" on 3.Nc3, 6.f4 and 7.Nf3
        # (report_2026-12-14, "Retest after releases 96-98"). So when the
        # deeper pass did not run -- the budget went before it could -- the
        # card says nothing rather than repeating a guess. Silence is the
        # safe answer here; a named move is a claim.
        "best_move": (
            "" if (quality in ("excellent", "good") or not deep_pass_ran)
            else best_move
        ),
        # engine_top_move is the engine's first choice whatever the grade.
        # The deviation critique reads it (routes/coach_play.py:6711) to ask
        # whether a cheap move was still off-plan, and must keep working.
        "engine_top_move": best_move,
        "played_is_best": played_is_best,
        "move_quality": quality,
        "depth": depth,
        "nodes": nodes,
        "elapsed_ms": round(elapsed_ms, 1),
        # The one-search gap between the named move and the played move, or
        # None when it was not asked for or could not be answered. Reported so
        # a quiet card can be explained without re-running the search.
        "gap_cp": gap_cp,
    }


def _timeout_result(cached_eval: Optional[float] = None) -> Dict:
    """We did not evaluate the move. Say so; do not say it was fine.

    This used to report move_quality "good". A failed or timed-out search
    therefore asserted the move was a good one -- and CoachPlay paints that
    straight onto the board as an instant label. On a loaded box, the player
    who hung a queen got a green tick, because the one thing we knew was that
    we knew nothing.

    depth stays 0, which is what callers already test (`eval_is_valid`), so
    every existing guard behaves exactly as before. The difference is that the
    label is now honest for anything that reads the quality directly.
    """
    return {
        "eval_before": cached_eval or 0.0,
        "eval_after": cached_eval or 0.0,
        "cp_loss": 0,
        "best_move": "",
        "engine_top_move": "",
        "played_is_best": False,
        "move_quality": UNKNOWN_QUALITY,
        "depth": 0,
        "nodes": 0,
        "elapsed_ms": 999,
    }


# ─── SIGNAL DETECTION (fast, no chess engine needed) ──────────────

def detect_signals_fast(
    board_before: chess.Board,
    board_after: chess.Board,
    user_color: chess.Color,
    eval_result: Dict,
    session_evals: list = None,
) -> Dict:
    """
    Fast signal detection using only python-chess (no Stockfish).
    Must be < 5ms.
    """
    signals = {
        # Critical signals
        "hung_piece": None,
        "missed_threat": None,
        "ignored_capture": None,
        "is_first_major_swing": False,
        "lost_winning_position": False,
        # Reinforcement signals
        "is_strong_move": False,
        "is_non_obvious": False,
        # Advisory/ambient signals (NEW)
        "is_opening_phase": False,
        "is_early_middlegame": False,
        "development_incomplete": False,
        "king_unsafe": False,
        "center_under_pressure": False,
        "premature_attack": False,
        "loose_pieces_present": False,
        "opponent_created_threat": None,
        "opponent_improved_activity": False,
    }

    cp_loss = eval_result.get("cp_loss", 0)
    move_quality = eval_result.get("move_quality", "good")

    # Hung piece: user's piece attacked and undefended after the move
    # Skip pawns (too noisy). Skip pinned attackers (can't actually capture).
    opponent = not user_color
    for sq in chess.SQUARES:
        piece = board_after.piece_at(sq)
        if piece and piece.color == user_color and piece.piece_type not in (chess.KING, chess.PAWN):
            attackers = board_after.attackers(opponent, sq)
            defenders = board_after.attackers(user_color, sq)
            if attackers and not defenders:
                # Check if ANY attacker can actually capture (not pinned)
                real_attackers = [
                    atk_sq for atk_sq in attackers
                    if not board_after.is_pinned(opponent, atk_sq)
                ]
                if not real_attackers:
                    continue  # All attackers are pinned — piece is safe

                val = {2: 3, 3: 3, 4: 5, 5: 9}.get(piece.piece_type, 0)
                if val >= 3:  # Only major/minor pieces (pawns already excluded)
                    signals["hung_piece"] = {
                        "piece": {1: "pawn", 2: "knight", 3: "bishop", 4: "rook", 5: "queen"}.get(piece.piece_type, "piece"),
                        "square": chess.square_name(sq),
                        "value": val,
                    }
                    break  # One is enough

    # Missed threat: opponent was attacking user piece before move, still is after
    # Skip pawns and pinned attackers
    if not signals["hung_piece"]:
        for sq in chess.SQUARES:
            piece = board_before.piece_at(sq)
            if piece and piece.color == user_color and piece.piece_type not in (chess.KING, chess.PAWN):
                att_before = board_before.attackers(opponent, sq)
                def_before = board_before.attackers(user_color, sq)
                if att_before and not def_before:
                    # Check if attackers are pinned
                    real_att = [a for a in att_before if not board_before.is_pinned(opponent, a)]
                    if not real_att:
                        continue
                    # Was hanging before. Is it still hanging after?
                    piece_after = board_after.piece_at(sq)
                    if piece_after and piece_after.color == user_color:
                        att_after = board_after.attackers(opponent, sq)
                        def_after = board_after.attackers(user_color, sq)
                        if att_after and not def_after:
                            real_att_after = [a for a in att_after if not board_after.is_pinned(opponent, a)]
                            if not real_att_after:
                                continue
                            val = {1: 1, 2: 3, 3: 3, 4: 5, 5: 9}.get(piece.piece_type, 0)
                            if val >= 3:
                                signals["missed_threat"] = {
                                    "piece": {1: "pawn", 2: "knight", 3: "bishop", 4: "rook", 5: "queen"}.get(piece.piece_type, "piece"),
                                    "square": chess.square_name(sq),
                                }
                                break

    # Ignored capture: opponent piece hanging before move, user didn't take
    # Skip if user's attackers are all pinned
    for sq in chess.SQUARES:
        piece = board_before.piece_at(sq)
        if piece and piece.color == opponent and piece.piece_type != chess.KING:
            att = board_before.attackers(user_color, sq)
            defn = board_before.attackers(opponent, sq)
            if att and not defn:
                # Check if user's attackers are pinned
                real_att = [a for a in att if not board_before.is_pinned(user_color, a)]
                if not real_att:
                    continue
                val = {1: 1, 2: 3, 3: 3, 4: 5, 5: 9}.get(piece.piece_type, 0)
                if val >= 3:
                    signals["ignored_capture"] = {
                        "piece": {1: "pawn", 2: "knight", 3: "bishop", 4: "rook", 5: "queen"}.get(piece.piece_type, "piece"),
                        "square": chess.square_name(sq),
                        "value": val,
                    }
                    break

    # Game flow
    eval_before = eval_result.get("eval_before", 0)
    eval_after = eval_result.get("eval_after", 0)
    user_is_white = user_color == chess.WHITE

    # Lost winning position
    if user_is_white:
        was_winning = eval_before >= 1.5
        now_not = eval_after < 0.5
    else:
        was_winning = eval_before <= -1.5
        now_not = eval_after > -0.5
    signals["lost_winning_position"] = was_winning and now_not

    # First major swing
    if session_evals:
        if user_is_white:
            swing = eval_before - eval_after
        else:
            swing = eval_after - eval_before
        if swing >= 1.5:
            had_prior_swing = any(
                abs(e.get("eval_before", 0) - e.get("eval_after", 0)) >= 1.5
                for e in session_evals
            )
            signals["is_first_major_swing"] = not had_prior_swing

    # Strong non-obvious move
    #
    # `played_is_best` is the search's own answer. The SAN comparison below it
    # is kept for callers that pre-date the flag, but it can no longer be the
    # only test: fast_eval now blanks best_move exactly WHEN the student played
    # the top move, so a string compare would never match again.
    if move_quality in ("good", "excellent") and (
        eval_result.get("played_is_best") or eval_result.get("best_move")
    ):
        played_move = board_after.peek() if board_after.move_stack else None
        if played_move:
            try:
                best_san = eval_result.get("best_move") or ""
                played_san = board_before.san(played_move)
                if eval_result.get("played_is_best") or played_san == best_san:
                    signals["is_strong_move"] = True
                    is_recapture = (board_before.is_capture(played_move) and
                                    board_before.move_stack and
                                    board_before.peek().to_square == played_move.to_square)
                    board_check = board_before.copy()
                    board_check.push(played_move)
                    is_check = board_check.is_check()
                    signals["is_non_obvious"] = not is_recapture and not is_check
            except Exception:
                pass

    # ─── AMBIENT / ADVISORY SIGNALS ──────────────────────────────

    move_number = board_after.fullmove_number
    signals["is_opening_phase"] = move_number <= 12
    signals["is_early_middlegame"] = 10 <= move_number <= 20

    # Development incomplete: minor pieces still on back rank
    back_rank = 0 if user_color == chess.WHITE else 7
    undeveloped = 0
    for f in range(8):
        sq = chess.square(f, back_rank)
        p = board_after.piece_at(sq)
        if p and p.color == user_color and p.piece_type in (chess.KNIGHT, chess.BISHOP):
            undeveloped += 1
    signals["development_incomplete"] = undeveloped >= 2 and move_number >= 5

    # King unsafe: only if never castled AND still in opening/early middlegame
    # After move 25, king safety through castling is no longer relevant
    signals["king_unsafe"] = False
    if 8 <= move_number <= 25:
        king_sq = board_after.king(user_color)
        if king_sq is not None:
            castled_squares = (chess.G1, chess.C1) if user_color == chess.WHITE else (chess.G8, chess.C8)
            signals["king_unsafe"] = king_sq not in castled_squares

    # Center under pressure: opponent controls more center squares
    center_sqs = [chess.E4, chess.D4, chess.E5, chess.D5]
    our_center = sum(1 for sq in center_sqs if board_after.attackers(user_color, sq))
    opp_center = sum(1 for sq in center_sqs if board_after.attackers(opponent, sq))
    signals["center_under_pressure"] = opp_center > our_center + 2

    # Premature attack: user moved piece past rank 5 while development incomplete
    if signals["development_incomplete"] and move_quality in ("good", "inaccuracy"):
        played_move = board_after.peek() if board_after.move_stack else None
        if played_move:
            to_rank = chess.square_rank(played_move.to_square)
            attack_rank = 4 if user_color == chess.WHITE else 3  # rank 5 (0-indexed=4 for white)
            piece = board_after.piece_at(played_move.to_square)
            if piece and piece.color == user_color and piece.piece_type != chess.PAWN:
                if (user_color == chess.WHITE and to_rank >= attack_rank) or \
                   (user_color == chess.BLACK and to_rank <= attack_rank):
                    signals["premature_attack"] = True

    # Loose pieces: user has pieces attacked where attacker value < defender value
    loose_count = 0
    for sq in chess.SQUARES:
        p = board_after.piece_at(sq)
        if p and p.color == user_color and p.piece_type not in (chess.KING, chess.PAWN):
            atts = board_after.attackers(opponent, sq)
            defs = board_after.attackers(user_color, sq)
            if atts and len(list(defs)) <= 1:
                loose_count += 1
    signals["loose_pieces_present"] = loose_count >= 2

    # Opponent created threat: did opponent's last move attack something new?
    if board_before.move_stack:
        opp_last = board_before.peek()
        opp_to = opp_last.to_square
        # What does the opponent's piece now attack?
        opp_attacks = board_after.attacks(opp_to) if board_after.piece_at(opp_to) else chess.SquareSet()
        for sq in opp_attacks:
            target = board_after.piece_at(sq)
            if target and target.color == user_color and target.piece_type != chess.KING:
                val = {1: 1, 2: 3, 3: 3, 4: 5, 5: 9}.get(target.piece_type, 0)
                if val >= 3:
                    opp_piece = board_after.piece_at(opp_to)
                    signals["opponent_created_threat"] = {
                        "attacker": _piece_name_str(opp_piece.piece_type) if opp_piece else "piece",
                        "target": _piece_name_str(target.piece_type),
                        "target_square": chess.square_name(sq),
                    }
                    break

    # Opponent improved activity: moved a piece to a more central square
    if board_before.move_stack:
        opp_last = board_before.peek()
        from_central = _centrality(opp_last.from_square)
        to_central = _centrality(opp_last.to_square)
        if to_central > from_central + 2:
            signals["opponent_improved_activity"] = True

    return signals


def _piece_name_str(piece_type: int) -> str:
    return {1: "pawn", 2: "knight", 3: "bishop", 4: "rook", 5: "queen", 6: "king"}.get(piece_type, "piece")


def _centrality(sq: int) -> int:
    """How central is a square? 0-4 scale."""
    f, r = chess.square_file(sq), chess.square_rank(sq)
    return min(f, 7-f) + min(r, 7-r)
