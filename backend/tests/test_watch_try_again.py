"""A lesson is not lost because the PC was busy or the server was restarting.

2026-12-10, worker.log 09:16-09:31: four of six lessons failed. Three times Stockfish
took longer than 10 seconds to start; once the calls to the server hung and the
container was then replaced under them. None of it was the game's fault.
"""
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import chess.engine
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import watch_session_worker as w  # noqa: E402


@pytest.fixture(autouse=True)
def pauses(monkeypatch):
    slept = []
    monkeypatch.setattr(w.time, "sleep", slept.append)
    return slept


class FakeEngine:
    def __init__(self):
        self.closed, self.timeout = False, None

    def configure(self, options):
        self.options = options

    def close(self):
        self.closed = True

    quit = close


def starts(monkeypatch, outcomes):
    made, asked = [], []

    def popen(path, timeout=None):
        asked.append(timeout)
        out = outcomes[min(len(asked) - 1, len(outcomes) - 1)]
        if isinstance(out, Exception):
            raise out
        made.append(FakeEngine())
        return made[-1]

    monkeypatch.setattr(chess.engine.SimpleEngine, "popen_uci", popen)
    return made, asked


# ─── Stockfish is slow to start ───────────────────────────────────────────

def test_a_slow_engine_gets_a_minute_and_more_tries(monkeypatch, pauses):
    made, asked = starts(monkeypatch, [TimeoutError(), TimeoutError(), "ok"])
    e = w.start_engine("sf", 64)
    assert e is made[0] and e.options == {"Threads": 1, "Hash": 64}
    assert asked == [w.ENGINE_START_S] * 3
    assert pauses == list(w.ENGINE_PAUSES_S)
    assert e.timeout == 10.0


def test_an_engine_that_never_starts_is_not_the_games_fault(monkeypatch):
    _, asked = starts(monkeypatch, [TimeoutError()])
    with pytest.raises(w.TryAgainLater):
        w.start_engine("sf", 64)
    assert len(asked) == 3


def test_the_engines_that_did_start_are_closed_again(monkeypatch):
    made, _ = starts(monkeypatch, ["ok", "ok", TimeoutError()])
    tools = w.Tools.__new__(w.Tools)
    tools.engine_path, tools.eng, tools.pool = "sf", None, None
    with pytest.raises(w.TryAgainLater):
        tools.fresh_pool(4)
    assert len(made) == 2 and all(e.closed for e in made)


# ─── the server is restarting ─────────────────────────────────────────────

ANSWER = 'RESULT_JSON:{"choices": [{"message": {"content": "{\\"a\\": 1}"}}], "usage": {}}'
GONE = "Error response from daemon: container bd8f07 is not running"


def ssh(monkeypatch, answers, up):
    """subprocess.run: `docker exec C true` asks whether it is up, anything else is a real call."""
    calls = {"up": 0, "real": 0}

    def run(cmd, **_):
        if cmd[-1].endswith(" true"):
            calls["up"] += 1
            return SimpleNamespace(returncode=0 if up(calls["up"]) else 1, stdout="", stderr=GONE)
        calls["real"] += 1
        out = answers[min(calls["real"] - 1, len(answers) - 1)]
        if isinstance(out, Exception):
            raise out
        rc, stdout, stderr = out
        return SimpleNamespace(returncode=rc, stdout=stdout, stderr=stderr)

    monkeypatch.setattr(w.subprocess, "run", run)
    return calls


def test_a_restart_mid_call_is_waited_out(monkeypatch):
    calls = ssh(monkeypatch, [(137, "", ""), (1, "", GONE), (0, ANSWER, "")], up=lambda n: n >= 3)
    ans, _ = w.openai_ask("s", "t", {}, "gpt-6-luna")
    assert ans == {"a": 1}
    assert calls["real"] == 3


def test_a_server_that_stays_down_puts_the_lesson_back(monkeypatch):
    calls = ssh(monkeypatch, [subprocess.TimeoutExpired("ssh", 240)], up=lambda n: False)
    with pytest.raises(w.TryAgainLater):
        w.openai_ask("s", "t", {}, "gpt-6-luna")
    assert calls["real"] == 1, "no more four-minute calls into a server that is gone"
    assert calls["up"] == w.PROD_BACK_TRIES


@pytest.mark.parametrize("answer,later", [
    ((0, 'RESULT_JSON:{"relay_error": 503, "body": "busy"}', ""), True),
    ((0, 'RESULT_JSON:{"relay_error": "URLError", "body": "name resolution"}', ""), True),
    ((0, 'RESULT_JSON:{"relay_error": 400, "body": "bad request"}', ""), False),
    ((0, 'RESULT_JSON:{"choices": [{"message": {"refusal": "no"}}]}', ""), False),
    ((1, "", "SyntaxError"), False),
])
def test_only_passing_trouble_is_worth_another_go(monkeypatch, answer, later):
    ssh(monkeypatch, [answer], up=lambda n: True)
    with pytest.raises(RuntimeError) as got:
        w.openai_ask("s", "t", {}, "gpt-6-luna")
    assert isinstance(got.value, w.TryAgainLater) is later


@pytest.mark.parametrize("answer,later", [
    ((255, "", "Connection timed out"), True),
    ((1, "", GONE), True),
    (subprocess.TimeoutExpired("ssh", 300), True),
    ((1, "", "KeyError: 'game_id'"), False),
])
def test_a_call_to_the_server_says_which_kind_of_failure_it_was(monkeypatch, answer, later):
    ssh(monkeypatch, [answer], up=lambda n: True)
    with pytest.raises(RuntimeError) as got:
        w.remote("%(payload)r", {})
    assert isinstance(got.value, w.TryAgainLater) is later


# ─── what happens to the lesson ───────────────────────────────────────────

class Queue:
    """watch_queue, for the one row _REMOTE_RELEASE touches."""

    def __init__(self, **row):
        self.row = {"game_id": "g", "status": "running", "attempts": 1, **row}

    def update_one(self, q, change):
        cap = (q.get("requeues") or {}).get("$not", {}).get("$gte")
        hit = (self.row["game_id"] == q["game_id"] and self.row["status"] == q["status"]
               and (cap is None or self.row.get("requeues", 0) < cap))
        if hit:
            self.row.update(change.get("$set", {}))
            for k, v in change.get("$inc", {}).items():
                self.row[k] = self.row.get(k, 0) + v
        return SimpleNamespace(modified_count=int(hit))


def serve(monkeypatch, q):
    """Run the release snippet itself against the fake queue."""
    def remote(script, payload):
        if script is not w._REMOTE_RELEASE:
            return {}
        out = {}
        exec(script[len(w._REMOTE_PRELUDE):], {"db": SimpleNamespace(watch_queue=q), "PAYLOAD": payload,
                                               "now": lambda: "now", "emit": out.update})
        return out
    monkeypatch.setattr(w, "remote", remote)
    monkeypatch.setattr(w, "report_stage", lambda *a, **k: None)


def lesson(monkeypatch, exc):
    def prepare(*a, **k):
        raise exc
    monkeypatch.setattr(w, "prepare", prepare)
    w.process([{"queue": {"game_id": "g"}, "game": {"pgn": ""}}], None)


@pytest.mark.parametrize("exc,status", [
    (w.TryAgainLater("Stockfish did not start"), "queued"),
    (TimeoutError(), "queued"),
    (chess.engine.EngineTerminatedError("engine event loop dead"), "queued"),
    (ValueError("no rating for the player in the PGN"), "failed"),
    (RuntimeError("openai call failed 4 times: 400"), "failed"),
])
def test_passing_trouble_goes_back_in_the_queue_and_a_bad_game_does_not(monkeypatch, exc, status):
    q = Queue()
    serve(monkeypatch, q)
    lesson(monkeypatch, exc)
    assert q.row["status"] == status


def test_it_cannot_go_round_for_ever(monkeypatch):
    q = Queue()
    serve(monkeypatch, q)
    seen = []
    for _ in range(w.MAX_REQUEUES + 1):
        q.row.update(status="running", attempts=q.row["attempts"])
        lesson(monkeypatch, w.TryAgainLater("still busy"))
        seen.append(q.row["status"])
    assert seen == ["queued"] * w.MAX_REQUEUES + ["failed"]
    assert q.row["requeues"] == 0, "a student who presses again starts afresh"


def test_a_try_that_was_not_his_fault_is_not_counted_against_him(monkeypatch):
    q = Queue(attempts=1)
    serve(monkeypatch, q)
    lesson(monkeypatch, w.TryAgainLater("busy"))
    assert q.row["attempts"] == 0


def test_the_release_itself_waits_for_the_server(monkeypatch):
    calls = ssh(monkeypatch, [(1, "", GONE), (0, 'RESULT_JSON:{"ok": true, "again": true}', "")], up=lambda n: n >= 2)
    w.release("g", "queued", "busy")
    assert calls["real"] == 2


def test_a_release_that_cannot_be_made_does_not_stop_the_other_lessons(monkeypatch):
    ssh(monkeypatch, [(255, "", "Connection timed out")], up=lambda n: False)
    w.release("g", "queued", "busy")        # no exception: the lease gives the row back


def test_words_that_failed_are_tried_again_without_the_engine(monkeypatch):
    """The engine half is kept, so the next try pays for the words only."""
    q = Queue(source="pressed")
    serve(monkeypatch, q)
    monkeypatch.setattr(w, "prepare", lambda *a, **k: pytest.fail("the engine half was already done"))

    def write(prepared, on_stops=None):
        assert prepared == half
        raise w.TryAgainLater("the server went away")
    monkeypatch.setattr(w, "write", write)
    half = {"game_id": "g", "stops": [{"ply": 12}]}
    w.process([{"queue": q.row, "game": {"pgn": ""}, "prepared": half}], None)
    assert q.row["status"] == "queued"
