"""A press on Watch should be ready in about a minute (Mohit, 2026-12-09).

What these pin: the engine pool hands each job its own engine and keeps the order;
stops written at the same time come back in game order; the watcher wakes the worker
on WAKE lines only, and claims once when it has to start (so nothing waits on it).
"""
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import watch_session_worker as w  # noqa: E402
from services.watch_session.pool import EnginePool  # noqa: E402


class FakeEngine:
    def __init__(self, name):
        self.name, self.busy, self.quit_called = name, False, False

    def quit(self):
        self.quit_called = True


def test_pool_gives_each_job_its_own_engine_and_keeps_order():
    engines = [FakeEngine(i) for i in range(4)]
    pool = EnginePool(engines)
    clash = []

    def job(e, x):
        if e.busy:
            clash.append(x)
        e.busy = True
        time.sleep(0.01 * (5 - x % 5))
        e.busy = False
        return x * 10

    assert pool.map(job, range(20)) == [x * 10 for x in range(20)]
    assert clash == []
    pool.close()
    assert all(e.quit_called for e in engines)


def test_stops_written_together_come_back_in_game_order(monkeypatch):
    import services.watch_session as ws
    seen = set()

    def fake_write(stop, color, ask):
        seen.add(threading.current_thread().name)
        time.sleep(0.05 * (5 - stop["ply"] % 5))       # later stops finish first
        return {"script": {"beats": [], "remember": str(stop["ply"])}, "status": "passed", "cost_usd": 0.01}

    stops = [{"ply": p, "kinds": ["played_vs_stronger"]} for p in (20, 21, 22, 23, 24)]
    monkeypatch.setattr(ws, "write_stop", fake_write)
    monkeypatch.setattr(ws, "game_moves", lambda pgn: [])
    monkeypatch.setattr(ws, "screen_game", lambda *a, **k: [])
    monkeypatch.setattr(ws, "pick_stops", lambda *a, **k: (list(stops), []))
    monkeypatch.setattr(ws, "opening_slot", lambda *a, **k: {"stop": None, "note": None})
    monkeypatch.setattr(ws, "opening_name", lambda moves: None)
    monkeypatch.setattr(ws, "trap_to_know", lambda *a, **k: None)
    monkeypatch.setattr(ws, "count_silent", lambda rows: 0)
    t = time.time()
    out = ws.build_session({"game_id": "g", "pgn": "", "user_color": "white"}, 1200, None, None, None)
    assert [s["script"]["remember"] for s in out["stops"]] == ["20", "21", "22", "23", "24"]
    assert len(seen) > 1 and time.time() - t < 0.5       # at the same time, not 0.75 s one after another

    # The two halves: the first writes nothing, and its result survives being saved between them.
    import json
    seen.clear()
    prepared = ws.prepare_session({"game_id": "g", "pgn": "", "user_color": "white"}, 1200, None, None)
    assert not seen and prepared["status"] == "prepared" and all("script" not in s for s in prepared["stops"])
    told = []
    two = ws.write_session(json.loads(json.dumps(prepared)), None, on_stops=told.append)
    same = [k for k in out if k not in ("seconds", "created_at")]
    assert {k: two[k] for k in same} == {k: out[k] for k in same} and set(two) == set(out)
    # What a viewer already watching is told: the stops from the start, never a gap, never all of them.
    assert all([s["ply"] for s in t] == [20, 21, 22, 23, 24][:len(t)] for t in told)
    assert [len(t) for t in told] == sorted({len(t) for t in told}) and all(len(t) < 5 for t in told)


class FakeWatcherProc:
    def __init__(self, alive=True):
        self.alive, self.returncode = alive, None

    def poll(self):
        return None if self.alive else 1


def test_watcher_wakes_on_wake_lines_only():
    wt = w.Watcher()
    wt.proc = FakeWatcherProc()
    wt.lines.put("BEAT")
    assert wt.wait(timeout=0.05) is False
    for line in ("BEAT", "WAKE", "BEAT"):
        wt.lines.put(line)
    assert wt.wait(timeout=0.05) is True
    assert wt.wait(timeout=0.05) is False                 # drained


def test_watcher_claims_once_when_it_has_to_start(monkeypatch):
    wt = w.Watcher()
    started = []
    monkeypatch.setattr(wt, "_start", lambda: started.append(1))
    assert wt.wait(timeout=0.05) is True and started == [1]


def test_claude_calls_are_capped_and_spaced(monkeypatch):
    live, peak, starts = [0], [0], []
    lock = threading.Lock()

    def fake_run(cmd, **kw):
        with lock:
            live[0] += 1
            peak[0] = max(peak[0], live[0])
            starts.append(time.time())
        time.sleep(0.3)
        with lock:
            live[0] -= 1
        return None

    monkeypatch.setattr(w.subprocess, "run", fake_run)
    monkeypatch.setattr(w, "CLAUDE_START_GAP_S", 0.05)
    threads = [threading.Thread(target=w._run_claude, args=(["x"], "", {})) for _ in range(6)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    gaps = [b - a for a, b in zip(sorted(starts), sorted(starts)[1:])]
    assert peak[0] <= w.CLAUDE_LANES and min(gaps) >= 0.045
