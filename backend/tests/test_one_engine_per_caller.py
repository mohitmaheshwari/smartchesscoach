"""One student's search must not land on another student's engine.

The move evaluator used to hand every caller the SAME module-global Stockfish.
Production runs `uvicorn server:app` with no --workers
(docker/supervisord.conf:15, Dockerfile.backend:56), so that was one engine for
every student at once, and `evaluate_unified_pending` hands `fast_eval` to a
thread executor -- students moving in the same second really did arrive
together. UCI takes one command at a time and python-chess funnels every
analyse() through one protocol loop, so they did not queue politely.

Measured locally on 6.Qg4 from game 90c6f085, where the queen hangs for ~880cp
(ab_pool.py / concurrency_table.py, 2026-12-14):

    callers   what the student was shown, OLD
    1         blunder, 893cp, "Best: f4"
    2         one blunder -- and one "good", cp_loss 0
    4         three "good" at cp_loss 0 in 16ms; one call never came back
    8         eight "good" at cp_loss 0

A 16ms answer is not a search. The grade came back carrying depth 8 and
nodes 80,000, so `eval_is_valid` passed it and the card printed it. That is the
exact failure `_timeout_result` was written to prevent -- "the player who hung a
queen got a green tick" -- arriving by a route that never raises, so the honest
"unknown" never fired.

These tests pin the mechanism that fixes it: an engine belongs to one caller
for the whole call, and an engine that misbehaved is thrown away rather than
handed to the next student.
"""
import threading

import pytest

from services import fast_eval_service


class _FakeEngine:
    """Records whether two callers were ever inside it at the same time."""

    def __init__(self, overlap_flag, inside, lock):
        self.overlap_flag = overlap_flag
        self.inside = inside
        self.lock = lock
        self.quit_calls = 0
        self.close_calls = 0

    def analyse(self, board, limit, **kw):
        with self.lock:
            self.inside.add(id(threading.current_thread()))
            if len(self.inside) > 1:
                self.overlap_flag.append(True)
        try:
            return {"score": None, "pv": []}
        finally:
            with self.lock:
                self.inside.discard(id(threading.current_thread()))

    def quit(self):
        self.quit_calls += 1

    def close(self):
        self.close_calls += 1


@pytest.fixture
def empty_pool(monkeypatch):
    """A pool with nothing in it, restored afterwards."""
    import queue
    import threading as _th

    monkeypatch.setattr(fast_eval_service, "_engine_pool", queue.LifoQueue())
    monkeypatch.setattr(fast_eval_service, "_engines_made", 0)
    # The re-entrancy record is a thread-local, so without this a test that
    # leaves an engine checked out hands it to the NEXT test on this thread.
    monkeypatch.setattr(fast_eval_service, "_held", _th.local())
    yield


def _borrow_from_another_thread(timeout=5.0):
    """Check an engine out as a DIFFERENT caller.

    Two `_get_engine()` calls on one thread deliberately return the same
    engine (a nested borrow must not queue behind itself), so a test about two
    CALLERS has to use two threads or it is testing the re-entrancy path by
    accident.
    """
    out = {}

    def go():
        try:
            out["engine"] = fast_eval_service._get_engine()
        except BaseException as exc:  # noqa: BLE001 - recorded for the caller
            out["error"] = exc

    t = threading.Thread(target=go, daemon=True)
    t.start()
    t.join(timeout)
    out["alive"] = t.is_alive()
    return out


def _pooled(**kw):
    engine = _FakeEngine([], set(), threading.Lock())
    setattr(engine, fast_eval_service._POOL_MARK, True)
    for k, v in kw.items():
        setattr(engine, k, v)
    return engine


def test_an_engine_is_handed_to_one_caller_at_a_time(empty_pool, monkeypatch):
    """Two checkouts never return the same engine."""
    made = []

    def spawn():
        e = _pooled()
        made.append(e)
        return e

    monkeypatch.setattr(fast_eval_service, "_spawn_engine", spawn)
    monkeypatch.setattr(fast_eval_service, "_POOL_SIZE", 2)

    first = fast_eval_service._get_engine()
    second = _borrow_from_another_thread()["engine"]

    assert first is not second, (
        "two callers were handed the same engine -- this is the old bug"
    )


def test_a_returned_engine_is_used_again(empty_pool, monkeypatch):
    """Handing one back means the next caller does not pay a spawn."""
    spawns = []
    monkeypatch.setattr(
        fast_eval_service, "_spawn_engine",
        lambda: (spawns.append(1), _pooled())[1])
    monkeypatch.setattr(fast_eval_service, "_POOL_SIZE", 4)

    one = fast_eval_service._get_engine()
    fast_eval_service._release_engine(one)
    two = fast_eval_service._get_engine()

    assert two is one
    assert len(spawns) == 1, "a handed-back engine was not reused"


def test_the_pool_never_grows_past_its_size(empty_pool, monkeypatch):
    """The cap is a cap: each engine is a Stockfish thread on a shared box."""
    monkeypatch.setattr(fast_eval_service, "_spawn_engine", _pooled)
    monkeypatch.setattr(fast_eval_service, "_POOL_SIZE", 2)

    # Two separate callers, so two threads -- see _borrow_from_another_thread.
    held = [_borrow_from_another_thread()["engine"] for _ in range(2)]
    assert all(held)
    assert held[0] is not held[1]
    assert fast_eval_service._engines_made == 2

    # A third caller must WAIT, not spawn a third engine.
    got = []
    waiter = threading.Thread(
        target=lambda: got.append(fast_eval_service._get_engine()), daemon=True)
    waiter.start()
    waiter.join(0.5)
    assert waiter.is_alive(), "a third caller spawned past the cap"
    assert fast_eval_service._engines_made == 2

    fast_eval_service._release_engine(held[0])
    waiter.join(2.0)
    assert not waiter.is_alive(), "the waiter was not woken by a hand-back"
    assert got and got[0] is held[0]


def test_a_broken_engine_is_not_handed_to_the_next_student(empty_pool, monkeypatch):
    """The old code returned everything but a TERMINATED engine to service.

    The corruption that concurrent callers caused raises plain
    InvalidStateError, not EngineTerminatedError, so the engine stayed in
    service and every later card came back unevaluated for the life of the
    process.
    """
    monkeypatch.setattr(fast_eval_service, "_spawn_engine", _pooled)
    monkeypatch.setattr(fast_eval_service, "_POOL_SIZE", 2)

    bad = fast_eval_service._get_engine()
    fast_eval_service._release_engine(bad, broken=True)

    assert fast_eval_service._engine_pool.qsize() == 0
    assert bad.quit_calls == 1, "a broken engine was left running"
    assert fast_eval_service._engines_made == 0, (
        "a discarded engine still counted against the cap, so the pool would "
        "shrink to nothing"
    )

    fresh = fast_eval_service._get_engine()
    assert fresh is not bad


def test_a_wedged_engine_that_will_not_quit_is_still_killed(empty_pool, monkeypatch):
    """quit() hangs on a wedged engine; close() kills the transport."""
    monkeypatch.setattr(fast_eval_service, "_spawn_engine", _pooled)
    monkeypatch.setattr(fast_eval_service, "_POOL_SIZE", 1)

    wedged = fast_eval_service._get_engine()

    def refuse():
        raise RuntimeError("wedged")

    wedged.quit = refuse
    fast_eval_service._release_engine(wedged, broken=True)

    assert wedged.close_calls == 1, "a wedged engine was orphaned"


def test_an_engine_this_module_did_not_make_is_never_pooled(empty_pool):
    """A test's scripted engine must not end up answering a real card.

    Every fast-eval test patches `_get_engine` to return a fake. If
    `_release_engine` pooled whatever it was handed, that fake would be sitting
    in the pool for the next real caller.
    """
    stranger = _FakeEngine([], set(), threading.Lock())  # no pool mark

    fast_eval_service._release_engine(stranger)

    assert fast_eval_service._engine_pool.qsize() == 0


def test_the_pool_size_is_at_least_one():
    """A zero or negative size would block the first caller for ever."""
    assert fast_eval_service._POOL_SIZE >= 1


def test_draining_the_pool_leaves_the_count_honest(empty_pool, monkeypatch):
    """_restart_engine drains; the count must fall with it, or the pool
    believes it is full of engines that no longer exist and every caller
    blocks."""
    monkeypatch.setattr(fast_eval_service, "_spawn_engine", _pooled)
    monkeypatch.setattr(fast_eval_service, "_POOL_SIZE", 3)

    # Three separate callers, so three threads -- two borrows on one thread
    # deliberately share an engine.
    engines = [_borrow_from_another_thread()["engine"] for _ in range(3)]
    assert len(set(map(id, engines))) == 3
    for e in engines:
        fast_eval_service._release_engine(e)
    assert fast_eval_service._engine_pool.qsize() == 3

    fast_eval_service._restart_engine()

    assert fast_eval_service._engine_pool.qsize() == 0
    assert fast_eval_service._engines_made == 0
    assert all(e.quit_calls == 1 for e in engines)


def test_the_evaluator_hands_its_engine_back_on_every_path(empty_pool, monkeypatch):
    """Including the failing paths. A leak here drains the pool to nothing and
    then every student waits for ever -- the worst outcome of the fix."""
    import chess

    monkeypatch.setattr(fast_eval_service, "_spawn_engine", _pooled)
    monkeypatch.setattr(fast_eval_service, "_POOL_SIZE", 1)

    fen = "rnb2bnr/pppqpkpp/3p4/8/3PP3/2N5/PPP2PPP/R1BQK1NR w KQ - 0 6"

    # The fake engine's analyse returns score None, which the real code cannot
    # use -- so this exercises the generic failure path.
    fast_eval_service.fast_eval(fen, "d1g4", user_rating=1200)
    # Broken means discarded, so nothing is idle but nothing is leaked either.
    assert fast_eval_service._engines_made == fast_eval_service._engine_pool.qsize()

    # An illegal move returns BEFORE an engine is checked out.
    before = fast_eval_service._engines_made
    fast_eval_service.fast_eval(fen, "a1a8", user_rating=1200)
    assert fast_eval_service._engines_made == before, (
        "a call that never borrowed an engine changed the pool"
    )
    assert chess  # keeps the import meaningful to a reader


def test_the_other_borrower_hands_its_engine_back_too(empty_pool, monkeypatch):
    """`engine_pool.warm_engine_scope` borrows from the SAME pool.

    It used to hold a lock around one shared engine and never return it. Under
    a pool that would leak one engine per coach reply until nothing was left.
    """
    from services import engine_pool

    monkeypatch.setattr(fast_eval_service, "_spawn_engine", _pooled)
    monkeypatch.setattr(fast_eval_service, "_POOL_SIZE", 1)

    with engine_pool.warm_engine_scope(full_strength=True) as engine:
        assert engine is not None
        assert fast_eval_service._engine_pool.qsize() == 0  # on loan

    assert fast_eval_service._engine_pool.qsize() == 1, (
        "the coach's borrower did not hand its engine back"
    )


def test_a_scope_that_raises_does_not_pool_the_engine(empty_pool, monkeypatch):
    from services import engine_pool

    monkeypatch.setattr(fast_eval_service, "_spawn_engine", _pooled)
    monkeypatch.setattr(fast_eval_service, "_POOL_SIZE", 1)

    with pytest.raises(ValueError):
        with engine_pool.warm_engine_scope(full_strength=True):
            raise ValueError("boom")

    assert fast_eval_service._engine_pool.qsize() == 0
    assert fast_eval_service._engines_made == 0


# ─── NOBODY WAITS FOR EVER ────────────────────────────────────────
#
# The first pool waited for ever when every engine was busy. No review of the
# borrowers can rule that hang out, because an engine that WEDGES is never
# handed back -- a hang raises nothing for broken=True to catch -- so the pool
# shrinks permanently and eventually every student blocks.


def test_a_busy_pool_gives_up_instead_of_waiting_for_ever(empty_pool, monkeypatch):
    monkeypatch.setattr(fast_eval_service, "_spawn_engine", _pooled)
    monkeypatch.setattr(fast_eval_service, "_POOL_SIZE", 1)
    monkeypatch.setattr(fast_eval_service, "_POOL_WAIT_S", 0.2)

    hog = fast_eval_service._get_engine()  # the only engine, never returned
    assert hog is not None

    done = []

    def other_student():
        try:
            fast_eval_service._get_engine()
            done.append("got one")
        except fast_eval_service.EnginePoolBusy:
            done.append("gave up")

    # A different THREAD, so the re-entrancy path cannot hand it the same
    # engine -- this is a second student, not a nested borrow.
    waiter = threading.Thread(target=other_student, daemon=True)
    waiter.start()
    waiter.join(5.0)

    assert not waiter.is_alive(), "a borrower hung on a busy pool"
    assert done == ["gave up"]


def test_the_evaluator_stubs_rather_than_hangs_when_the_pool_is_busy(
    empty_pool, monkeypatch
):
    """fast_eval must come back with its honest 'not evaluated', not block."""
    monkeypatch.setattr(fast_eval_service, "_spawn_engine", _pooled)
    monkeypatch.setattr(fast_eval_service, "_POOL_SIZE", 1)
    monkeypatch.setattr(fast_eval_service, "_POOL_WAIT_S", 0.2)

    fen = "rnb2bnr/pppqpkpp/3p4/8/3PP3/2N5/PPP2PPP/R1BQK1NR w KQ - 0 6"
    out = {}

    def student():
        out["result"] = fast_eval_service.fast_eval(fen, "d1g4", user_rating=1200)

    hog = fast_eval_service._get_engine()
    assert hog is not None
    t = threading.Thread(target=student, daemon=True)
    t.start()
    t.join(5.0)

    assert not t.is_alive(), "the evaluator hung waiting for an engine"
    assert out["result"]["move_quality"] == "unknown"
    assert out["result"]["depth"] == 0
    assert out["result"]["best_move"] == "", (
        "a card that could not be evaluated must name no better move"
    )


def test_the_verifier_goes_quiet_rather_than_hangs_when_the_pool_is_busy(
    empty_pool, monkeypatch
):
    """None is what both callers already read as 'cannot verify'."""
    from services import threat_verifier

    monkeypatch.setattr(fast_eval_service, "_spawn_engine", _pooled)
    monkeypatch.setattr(fast_eval_service, "_POOL_SIZE", 1)
    monkeypatch.setattr(fast_eval_service, "_POOL_WAIT_S", 0.2)

    seen = {}

    def student():
        with threat_verifier.verifier_engine() as engine:
            seen["engine"] = engine

    hog = fast_eval_service._get_engine()
    assert hog is not None
    t = threading.Thread(target=student, daemon=True)
    t.start()
    t.join(5.0)

    assert not t.is_alive(), "the mate verifier hung waiting for an engine"
    assert seen["engine"] is None


def test_one_thread_borrowing_twice_gets_the_same_engine(empty_pool, monkeypatch):
    """A nested borrow must not queue behind itself.

    No borrower nests today -- every `with warm_engine_scope` body was read,
    the only one that calls out (coach_blunder_guard.select_sound_coach_move)
    does not borrow, and none holds an engine across an `await`. But a future
    call site that nested would otherwise deadlock the whole site, and one
    thread cannot run two searches at once, so sharing within a thread is safe
    where sharing across threads is not.
    """
    monkeypatch.setattr(fast_eval_service, "_spawn_engine", _pooled)
    monkeypatch.setattr(fast_eval_service, "_POOL_SIZE", 1)
    monkeypatch.setattr(fast_eval_service, "_POOL_WAIT_S", 0.2)

    outer = fast_eval_service._get_engine()
    inner = fast_eval_service._get_engine()  # would have blocked before
    assert inner is outer

    # The inner release must NOT hand the engine away while the outer caller
    # is still using it.
    fast_eval_service._release_engine(inner)
    assert fast_eval_service._engine_pool.qsize() == 0, (
        "an inner borrower gave away the engine its caller was still using"
    )

    fast_eval_service._release_engine(outer)
    assert fast_eval_service._engine_pool.qsize() == 1


def test_a_nested_borrow_that_breaks_discards_the_engine_once(empty_pool, monkeypatch):
    """Broken at any depth kills it, and the count falls exactly once."""
    monkeypatch.setattr(fast_eval_service, "_spawn_engine", _pooled)
    monkeypatch.setattr(fast_eval_service, "_POOL_SIZE", 2)

    outer = fast_eval_service._get_engine()
    inner = fast_eval_service._get_engine()
    assert fast_eval_service._engines_made == 1

    fast_eval_service._release_engine(inner, broken=True)
    assert fast_eval_service._engines_made == 0
    assert outer.quit_calls == 1

    # The outer release must not decrement a second time, or the pool believes
    # it owes engines it never made and the cap drifts upward for ever.
    fast_eval_service._release_engine(outer)
    assert fast_eval_service._engines_made == 0
    assert fast_eval_service._engine_pool.qsize() == 0
    assert outer.quit_calls == 1


def test_no_scope_body_holds_an_engine_across_an_await():
    """An engine lent to a coroutine that then awaits is shared, not borrowed:
    another task on the same event-loop thread can run while it waits, and the
    re-entrancy above would hand it the very same engine."""
    import pathlib
    import re

    root = pathlib.Path(__file__).resolve().parent.parent
    offenders = []
    for folder in ("services", "routes", "coach_play"):
        for path in (root / folder).rglob("*.py"):
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            for i, line in enumerate(lines):
                stripped = line.lstrip()
                if not (stripped.startswith("with ")
                        and "warm_engine_scope(" in line):
                    continue
                indent = len(line) - len(stripped)
                for body_line in lines[i + 1:]:
                    if body_line.strip() and (
                        len(body_line) - len(body_line.lstrip())
                    ) <= indent:
                        break
                    if re.search(r"\bawait\b", body_line):
                        offenders.append(
                            f"{path.relative_to(root)}:{i + 1} -> "
                            f"{body_line.strip()[:60]}"
                        )
    assert offenders == [], (
        "these hold a pooled engine across an await: " + str(offenders)
    )


def test_no_module_keeps_its_own_long_lived_engine():
    """The pool is the ONE place a Stockfish outlives a request.

    `services/threat_verifier.py` kept its own `_engine_singleton` and ran
    three analyse() calls on it with no lock held -- the lock it carried,
    and the comment claiming it stopped "concurrent coaching requests
    trampling each other", covered only the engine's creation.
    `shared_coaching_v5.generate_move_coaching` reaches it on the live card
    path, so two students getting cards in one second drove one engine
    together. A module-level engine is the shape of the bug, so this test
    watches for the shape, not for that one module.
    """
    import pathlib
    import re

    root = pathlib.Path(__file__).resolve().parent.parent
    # A spawn assigned to a MODULE-level name (no leading indentation) keeps
    # the engine alive past the call that made it. A spawn inside a function,
    # or in a `with`, is per-call and fine.
    module_level_spawn = re.compile(
        r"^(?!\s)(?!.*\bwith\b)[A-Za-z_][A-Za-z_0-9]*\s*(?::[^=]+)?=\s*"
        r".*popen_uci\(",
        re.MULTILINE,
    )
    offenders = []
    for folder in ("services", "routes", "coach_play"):
        for path in (root / folder).rglob("*.py"):
            text = path.read_text(encoding="utf-8", errors="replace")
            if module_level_spawn.search(text):
                offenders.append(str(path.relative_to(root)))

    assert offenders == [], (
        "these modules spawn a Stockfish at import and keep it for the life "
        f"of the process: {offenders}. Borrow one from the pool instead "
        "(services.engine_pool.warm_engine_scope), or spawn per call with "
        "`with`."
    )


def test_the_verifier_borrows_and_hands_back(empty_pool, monkeypatch):
    """threat_verifier's replacement must return its engine, or the card path
    drains the pool one verification at a time."""
    from services import threat_verifier

    monkeypatch.setattr(fast_eval_service, "_spawn_engine", _pooled)
    monkeypatch.setattr(fast_eval_service, "_POOL_SIZE", 1)

    with threat_verifier.verifier_engine() as engine:
        assert engine is not None
        assert fast_eval_service._engine_pool.qsize() == 0  # on loan

    assert fast_eval_service._engine_pool.qsize() == 1, (
        "the mate verifier did not hand its engine back"
    )


def test_a_weakened_engine_never_goes_back_into_the_pool(empty_pool, monkeypatch):
    """The coach opponent plays deliberately badly by configuring the engine
    down. If the reset to full strength fails, that engine must not be handed
    to a card -- "the engine's best move" would become a 1200's move.
    """
    from services import engine_pool

    monkeypatch.setattr(fast_eval_service, "_spawn_engine", _pooled)
    monkeypatch.setattr(fast_eval_service, "_POOL_SIZE", 1)

    calls = []

    class _Weakenable(_FakeEngine):
        def configure(self, opts):
            calls.append(opts)
            if any(k == "Skill Level" and v == 20 for k, v in opts.items()):
                raise RuntimeError("reset refused")

    weak = _Weakenable([], set(), threading.Lock())
    setattr(weak, fast_eval_service._POOL_MARK, True)
    monkeypatch.setattr(fast_eval_service, "_spawn_engine", lambda: weak)

    with engine_pool.warm_engine_scope(uci_elo=1400):
        pass

    assert fast_eval_service._engine_pool.qsize() == 0, (
        "an engine whose strength reset failed went back into the pool"
    )
    assert weak.quit_calls == 1
