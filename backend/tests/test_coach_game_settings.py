"""A coach game comes out the same whichever process goes through it.

The website is given settings an analysis worker is not. The two must never
read a finished coach game differently because of it, so the website's settings
travel with the game (services/coach_game_queue.py). This fails when that work
starts to read a setting that neither travels nor is given to both alike.
"""
import ast
import asyncio
import json
import os
import re
import subprocess
import sys
import threading
from pathlib import Path

import chess
import yaml

import config
from routes import coach_play
from services import coach_game_queue as queue

BACKEND = Path(__file__).resolve().parents[1]
COMPOSE = BACKEND.parent / "docker-compose.yml"
SETTING = re.compile(r"^[A-Z][A-Z0-9_]+$")


# --------------------------------------------------------------- going through

class _Rows:
    """A collection with a few rows in it: enough to go through one game."""

    def __init__(self, rows=()):
        self.rows = [dict(row) for row in rows]

    def _first(self, query):
        wanted = {k: v for k, v in (query or {}).items() if not isinstance(v, dict)}
        return next((row for row in self.rows
                     if all(row.get(k) == v for k, v in wanted.items())), None)

    async def find_one(self, query=None, *_a, **_k):
        row = self._first(query)
        return dict(row) if row else None

    async def update_one(self, query, update, upsert=False):
        row = self._first(query)
        if row is None and upsert:
            row = {k: v for k, v in query.items() if not isinstance(v, dict)}
            self.rows.append(row)
            if isinstance(update, dict):
                row.update(update.get("$setOnInsert") or {})
        if row is not None and isinstance(update, dict):
            row.update(update.get("$set") or {})

    async def replace_one(self, _query, row, **_k):
        self.rows.append(dict(row))

    def find(self, *_a, **_k):
        rows = [dict(row) for row in self.rows]

        class Cursor:
            def sort(self, *_a, **_k): return self
            def limit(self, *_a): return self
            async def to_list(self, *_a, **_k): return rows

            async def _each(self):
                for row in rows:
                    yield row

            def __aiter__(self): return self._each()

        return Cursor()

    aggregate = find


class _Db:
    def __init__(self, **collections):
        self._all = {name: _Rows(rows) for name, rows in collections.items()}

    def __getitem__(self, name):
        return self._all.setdefault(name, _Rows())

    def __getattr__(self, name):
        return self[name]


def _game(color):
    """A game with a lost queen, a lost piece and a checkmate in it."""
    moves = ["e4", "e5", "Nf3", "Nc6", "Bc4", "Nd4", "Nxe5", "Qg5", "Nxf7",
             "Qxg2", "Rf1", "Qxe4+", "Be2", "Nf3#"]
    board, history = chess.Board(), []
    for i, san in enumerate(moves):
        move, before = board.parse_san(san), board.fen()
        mine = (board.turn == chess.WHITE) == (color == "white")
        board.push(move)
        history.append({
            "move": san, "uci": move.uci(), "by": "player" if mine else "coach",
            "fen_before": before, "fen_after": board.fen(),
            **({"eval_before": 0.5, "eval_after": -3.0 if i in (6, 7, 8) else 0.4,
                "best_move": "d4", "evaluation": "blunder"} if mine else {}),
        })
    return {
        "session_id": "session-1234567890", "user_id": "user-1",
        "user_color": color, "status": "completed", "game_mode": "coach",
        "result": "loss" if color == "white" else "win",
        "experience_version": "unified_v1", "pwc2": True, "user_rating": 1200,
        "opening_key": "italian_game", "opening_name": "Italian Game",
        "evidence_mode": "practice_assisted", "move_history": history,
        "coaching_context": {"primary_focus": {
            "focus_id": "f", "instruction_id": "i",
            "detector_quality_id": "gap:piece_safety:destination_safety_exact",
        }},
    }


def _go_through():
    """(settings read while it ran, the functions that ran)."""
    read, ran = set(), set()
    environ = type(os.environ)
    get, item = environ.get, environ.__getitem__

    def note(name):
        caller = sys._getframe(2).f_code.co_filename
        if isinstance(name, str) and _ours(caller):
            read.add(name)

    def noting_item(self, name):
        note(name)
        return item(self, name)

    def noting_get(self, name, default=None):
        note(name)
        try:
            return item(self, name)
        except KeyError:
            return default

    def noting_getenv(name, default=None):
        note(name)
        return get(os.environ, name, default)

    def profile(frame, event, _arg):
        code = frame.f_code
        if event == "call" and _ours(code.co_filename):
            ran.add((code.co_filename, code.co_firstlineno))

    getenv = os.getenv
    environ.get, environ.__getitem__, os.getenv = noting_get, noting_item, noting_getenv
    sys.setprofile(profile)
    threading.setprofile(profile)
    try:
        for color, enrich in (("white", True), ("black", True), ("white", False)):
            game = _game(color)
            config.PWC_GAP_ENRICHMENT, was = enrich, config.PWC_GAP_ENRICHMENT
            try:
                asyncio.run(coach_play._promote_session_to_game(
                    _Db(coach_sessions=[game],
                        users=[{"user_id": "user-1", "rating": 1200}]),
                    game["session_id"], "user-1", go_through=True))
            finally:
                config.PWC_GAP_ENRICHMENT = was
    finally:
        sys.setprofile(None)
        threading.setprofile(None)
        environ.get, environ.__getitem__, os.getenv = get, item, getenv
    return read, ran


def _ours(filename):
    path = filename.replace("\\", "/")
    return (path.startswith(BACKEND.as_posix()) and "/.venv/" not in path
            and "/tests/" not in path)


# ------------------------------------------------- what that code could have read

def _read_in(node):
    """Settings named in a piece of code, whether or not it got that far."""
    names = set()
    for part in ast.walk(node):
        name = None
        if isinstance(part, ast.Call) and part.args:
            called = ast.unparse(part.func).lower()
            if called.endswith("environ.get") or "getenv" in called or (
                    re.search(r"(^|[._])env|flag", called)):
                name = part.args[0]
        elif isinstance(part, ast.Subscript) and (
                ast.unparse(part.value).endswith("environ")):
            name = part.slice
        if isinstance(name, ast.Constant) and isinstance(name.value, str) and (
                SETTING.match(name.value)):
            names.add(name.value)
    return names


def _could_read(ran):
    trees = {name: ast.parse(Path(name).read_text(encoding="utf-8"))
             for name in {name for name, _ in ran} | {config.__file__}}
    # Read once, when a file is loaded, and kept under a name of its own.
    kept = {}
    for tree in trees.values():
        for line in ast.walk(tree):
            if isinstance(line, (ast.Assign, ast.AnnAssign)) and line.value:
                for target in getattr(line, "targets", [getattr(line, "target", None)]):
                    name = getattr(target, "id", "")
                    if SETTING.match(name.lstrip("_")) and _read_in(line.value):
                        kept.setdefault(name, set()).update(_read_in(line.value))
    names = set()
    for filename, tree in trees.items():
        lines = {line for name, line in ran if name == filename}
        for part in ast.walk(tree):
            if isinstance(part, (ast.FunctionDef, ast.AsyncFunctionDef)) and lines & (
                    {part.lineno} | {d.lineno for d in part.decorator_list}):
                names |= _read_in(part)
                for word in ast.walk(part):
                    names |= kept.get(getattr(word, "id", getattr(word, "attr", "")), set())
    return names


def _given(service):
    compose = yaml.safe_load(COMPOSE.read_text(encoding="utf-8"))
    return dict(line.split("=", 1) for line in
                compose["services"][service]["environment"] if "=" in line)


def _go_through_afresh():
    """In a process of its own: what other tests loaded, replaced or left
    behind must not decide which code this one sees run."""
    done = subprocess.run(
        [sys.executable, str(Path(__file__).resolve())], cwd=BACKEND,
        env={**os.environ, "PYTHONPATH": str(BACKEND)},
        capture_output=True, text=True, encoding="utf-8", errors="replace",
        timeout=240,
    )
    assert done.returncode == 0, done.stderr[-2000:]
    read, ran = json.loads(done.stdout.splitlines()[-1])
    return set(read), {tuple(where) for where in ran}


def test_both_read_a_finished_coach_game_with_the_same_settings():
    read, ran = _go_through_afresh()
    read |= _could_read(ran)
    website, worker = _given("backend"), _given("analysis-worker")
    alike = {name for name in worker if worker[name] == website.get(name)}
    assert len(ran) > 100, "the game was not really gone through"
    # The finding of it works: these are known to be read.
    assert {"COMPLETE_COACHING_SYSTEM_V1_ENABLED", "PWC_GAP_ENRICHMENT",
            "DETECTOR_BUS"} <= read
    missing = read - alike - set(queue.WEBSITE_SETTINGS)
    assert not missing, (
        f"going through a coach game reads {sorted(missing)}, which an analysis "
        "worker is not given as the website is: add it to WEBSITE_SETTINGS in "
        "services/coach_game_queue.py")


def test_nothing_secret_travels_with_a_game():
    for name in queue.WEBSITE_SETTINGS:
        assert not re.search(r"KEY|SECRET|TOKEN|PASSWORD|URL|URI", name)


# --------------------------------------------------------------- they do travel

def test_the_websites_settings_travel_with_the_game(monkeypatch):
    for name in queue.WEBSITE_SETTINGS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("COMPLETE_COACHING_SYSTEM_V1_ENABLED", "true")
    monkeypatch.setenv("SOME_PASSWORD", "x")
    db = _Db()
    asyncio.run(queue.leave_for_worker(db, "s1", "u1"))
    assert db.coach_game_queue.rows[0]["settings"] == {
        "COMPLETE_COACHING_SYSTEM_V1_ENABLED": "true"}


def test_the_worker_uses_them_for_that_game_and_no_other(monkeypatch):
    monkeypatch.delenv("COMPLETE_COACHING_SYSTEM_V1_ENABLED", raising=False)
    monkeypatch.setenv("PWC_GAP_ENRICHMENT", "the worker's own")
    monkeypatch.setenv("LLM_CAPTIONS_ENABLED", "1")
    started = {}
    monkeypatch.setattr(queue.subprocess, "run",
                        lambda command, **how: started.update(how))
    before = dict(os.environ)
    queue._run({"_id": "s1", "user_id": "u1", "settings": {
        "COMPLETE_COACHING_SYSTEM_V1_ENABLED": "true", "PATH": "elsewhere"}})
    assert started["env"]["COMPLETE_COACHING_SYSTEM_V1_ENABLED"] == "true"
    assert "PWC_GAP_ENRICHMENT" not in started["env"]     # the website has none
    assert started["env"]["LLM_CAPTIONS_ENABLED"] == "1"
    assert started["env"]["PATH"] == os.environ["PATH"]
    assert started["timeout"] < queue.LEASE.total_seconds()
    # An imported game, read next by the same worker, is read as before.
    assert dict(os.environ) == before


if __name__ == "__main__":
    print(json.dumps([sorted(part) for part in _go_through()]))
