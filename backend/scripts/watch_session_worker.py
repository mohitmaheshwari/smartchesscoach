"""The Watch worker: runs on Mohit's PC, builds "Watch with coach" sessions for prod.

    python backend/scripts/watch_session_worker.py              # one pass
    python backend/scripts/watch_session_worker.py --game G     # one game, whatever its queue state
    python backend/scripts/watch_session_worker.py --dry-run    # build and print; write nothing

Scope: docs/coach_session_engine_scope.md (signed 2026-12-03). Same pattern as
why_queue_worker.py: prod is reached only over ssh + docker exec; the engine,
Maia-2 and the model run here. Scheduled by Windows Task Scheduler.

One pass:
  1. on prod: queue the latest LATEST_N analysed games of every student active in the
     last ACTIVE_DAYS that have no session and no queue row yet, while today's
     automatic builds cost less than DAILY_CAP_USD (a pressed game is never capped);
  2. claim up to --limit queued rows (a lease, so two passes never build the
     same game), newest press first;
  3. for each: read what the coach already understands about that player (his
     player_coach_files habit, once per game), then build the session
     (services.watch_session.build_session) with the local Stockfish and local
     Maia-2. The writer (gpt-6-luna since 2026-12-09) is called through the prod
     container, whose OPENAI_API_KEY never leaves prod; the checker is headless
     Claude;
  4. write watch_sessions (one row per game), mark the queue row done, and add the
     game's cost to today's row in watch_spend (automatic and pressed apart).
A build failure releases the row as failed with the error; it is not retried
automatically (a person re-queues it). Trouble that is not the game's fault (a busy
PC, a server being restarted) is waited out, and if it lasts the row goes back in the
queue, MAX_REQUEUES times at most. A built session is kept on disk under
LOG_DIR/pending until prod has it: if the write over ssh fails (the shared box
is slow), the next pass sends it again instead of building it again.

Env (all optional):
  WATCH_SSH              root@72.60.204.176
  WATCH_CONTAINER        chess-coach-backend
  STOCKFISH_PATH         local engine binary (required unless --engine)
  MAIA2_MODEL_PATH       local rapid_model.pt (default: backend/maia2_models/rapid_model.pt)
  CLAUDE_BIN             claude
  WATCH_LOG_DIR          where the log and the lock live
  WATCH_DAILY_CAP_USD    automatic builds stop for the day past this (default 40; 0 = no cap)
  WATCH_ACTIVE_DAYS      a student is queued automatically if active this recently (default 7)
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import logging
import os
import queue
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
sys.path.insert(0, str(BACKEND))

from services.watch_session import SCHEMA_VERSION  # noqa: E402
from services.watch_session.picker import UnsupportedGame  # noqa: E402

SSH = os.environ.get("WATCH_SSH", "root@72.60.204.176")
# A dead connection is noticed in about 30 seconds. 2026-12-10: the line to the server dropped
# for a moment, and calls already under way hung for four minutes each, a whole lesson with them.
SSH_OPTS = ["-o", "ConnectTimeout=20", "-o", "BatchMode=yes", "-o", "ServerAliveInterval=10",
            "-o", "ServerAliveCountMax=3"]
CONTAINER = os.environ.get("WATCH_CONTAINER", "chess-coach-backend")
CLAUDE_BIN = os.environ.get("CLAUDE_BIN", "claude")
MAIA_PATH = os.environ.get("MAIA2_MODEL_PATH") or str(BACKEND / "maia2_models" / "rapid_model.pt")
LOG_DIR = Path(os.environ.get("WATCH_LOG_DIR") or (Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
                                                    / "ChessGuru" / "watch_session"))
PENDING_DIR = LOG_DIR / "pending"
LATEST_N = 5
# 2026-12-09, Watch open to every student (Mohit: no per-user gates; the coordinator set the
# bounds). Automatic builds are for students active in the last week, and stop for the day
# once they have cost DAILY_CAP_USD (about $0.23-0.62 a game measured 2026-12-09, so roughly
# 65-170 games). A game a student presses is always built and never counts against the cap.
DAILY_CAP_USD = float(os.environ.get("WATCH_DAILY_CAP_USD") or 40)
ACTIVE_DAYS = int(os.environ.get("WATCH_ACTIVE_DAYS") or 7)
# 2026-12-10, Mohit: the engine half runs in the background, the words only when the student
# opens Watch. So an automatic build stops at "prepared" and costs no AI. Set to 1 to write
# the words of automatic games ahead of time as well, as it was before.
WORDS_AHEAD = (os.environ.get("WATCH_WORDS_AHEAD") or "0") == "1"
LEASE_MINUTES = 60
EVERY_S = int(os.environ.get("WATCH_EVERY_S") or 300)   # the Task Scheduler interval, for the waiting card's estimate
MODEL_TRIES = 4
# 2026-12-09, Mohit: a press should be ready in about a minute. Was: Task Scheduler ran a
# pass every 5 min (up to 5 min before a press was even seen), one engine, stops written
# one by one: about 4-9 min. Now --loop stays up, the watcher sees a press within a
# second, a game runs on ENGINES engines and its stops are written at the same time.
ENGINES = int(os.environ.get("WATCH_ENGINES") or 8)
POLL_S = 1                 # how often the watcher looks at the queue on prod (what the waiting card is told)
LATEST_EVERY_S = 60        # how often --loop queues the latest games of flagged users
LOCK_STALE_S = 120         # the lock is touched every 15 s; older than this, its process is gone
WATCHER_LIFE_S = 3600      # the remote watcher ends itself after an hour; the worker starts a new one

log = logging.getLogger("watch_session_worker")

# 2026-12-10: four of six lessons failed, none because of the game. Three times a busy PC took
# longer than python-chess's 10 s to start Stockfish; once the calls to the server hung.
ENGINE_START_S = 60
ENGINE_PAUSES_S = (5, 15)      # so three tries
PROD_BACK_TRIES = 20           # every 10 s: a release restarting the container is back well inside this
PROD_BACK_EVERY_S = 10
RELEASE_TRIES = 3
MAX_REQUEUES = 2               # each one may pay for the words again
LOGIN_CHECK_S = 300            # while Claude is signed out: how often to see if it works again


class TryAgainLater(RuntimeError):
    """This PC or the server, not the game: the lesson goes back in the queue."""


class LoginExpired(TryAgainLater):
    """Claude is signed out on this PC, so nothing can be checked until a person signs in.

    2026-12-10, 9:40 to 16:00: 28 lessons were taken and failed one after another this way."""


def signed_out(output: str) -> bool:
    return any(s in (output or "") for s in ("Failed to authenticate", "OAuth session expired", "Please run /login",
                                             "Invalid API key"))


def temporary(exc: BaseException) -> bool:
    import chess.engine
    return isinstance(exc, (TryAgainLater, TimeoutError, subprocess.TimeoutExpired,
                            chess.engine.EngineTerminatedError))


def server_down(returncode: Any, stderr: str) -> bool:
    """ssh itself failed (255), the container was stopped under the call (137, 143) or is not up."""
    return returncode in (255, 137, 143) or any(
        s in (stderr or "") for s in ("is not running", "is restarting", "No such container",
                                      "Cannot connect to the Docker daemon"))


def wait_for_server() -> bool:
    """True once the container answers again; False if it never does."""
    for n in range(PROD_BACK_TRIES):
        try:
            if subprocess.run(["ssh", *SSH_OPTS, SSH, f"docker exec {CONTAINER} true"], text=True,
                              capture_output=True, timeout=60).returncode == 0:
                return True
        except subprocess.TimeoutExpired:
            pass
        if n == 0:
            log.warning("the server is not answering; waiting for it")
        time.sleep(PROD_BACK_EVERY_S)
    return False


def start_engine(path: str, hash_mb: int):
    """A Stockfish that answered. A busy PC gets time and three tries."""
    import chess.engine
    for n in range(len(ENGINE_PAUSES_S) + 1):
        e = None
        try:
            e = chess.engine.SimpleEngine.popen_uci(path, timeout=ENGINE_START_S)
            e.configure({"Threads": 1, "Hash": hash_mb})
            e.timeout = 10.0        # the long wait is for starting only
            return e
        except (TimeoutError, OSError, chess.engine.EngineError) as exc:
            why = f"{type(exc).__name__}: {str(exc)[:200]}"
            log.warning("Stockfish did not start (try %d): %s", n + 1, why)
            if e is not None:
                e.close()
        if n < len(ENGINE_PAUSES_S):
            time.sleep(ENGINE_PAUSES_S[n])
    raise TryAgainLater(f"Stockfish did not start in {len(ENGINE_PAUSES_S) + 1} tries: {why}")


# --- prod, over ssh ------------------------------------------------------------

_REMOTE_PRELUDE = r'''
import base64, json, os, sys
from datetime import datetime, timedelta, timezone
from pymongo import MongoClient
PAYLOAD = json.loads(base64.b64decode(%(payload)r).decode("utf-8"))
db = MongoClient(os.environ["MONGO_URL"])[os.environ.get("DB_NAME", "chess_coach")]
def now(): return datetime.now(timezone.utc).isoformat()
def emit(obj): print("RESULT_JSON:" + json.dumps(obj, default=str))
'''

_REMOTE_CLAIM = _REMOTE_PRELUDE + r'''
limit = int(PAYLOAD.get("limit") or 2)
gid = PAYLOAD.get("game_id")
cap = float(PAYLOAD.get("daily_cap_usd") or 0)
today = datetime.now(timezone.utc).date().isoformat()
spent = float((db.watch_spend.find_one({"_id": today}, {"_id": 0, "latest_usd": 1}) or {}).get("latest_usd") or 0)
auto_open = cap <= 0 or spent < cap
db.watch_queue.create_index("game_id", unique=True)
db.watch_sessions.create_index("game_id", unique=True)
# The waiting card reads this to say whether anyone is building games right now.
db.watch_worker.update_one({"_id": "pc"}, {"$set": {"last_pass_at": now(), "every_s": int(PAYLOAD["every_s"])}},
                           upsert=True)
queued_latest = 0
active = []
if not gid and auto_open:
    # 1. the latest analysed games of each student active in the last week (the worker's list)
    active = list(PAYLOAD.get("active_ids") or [])
    for uid in active:
        for g in db.games.find({"user_id": uid, "is_analyzed": True}, {"_id": 0, "game_id": 1}
                               ).sort("imported_at", -1).limit(int(PAYLOAD["latest_n"])):
            if db.watch_sessions.find_one({"game_id": g["game_id"]}, {"_id": 1}):
                continue
            res = db.watch_queue.update_one({"game_id": g["game_id"]},
                                            {"$setOnInsert": {"game_id": g["game_id"], "user_id": uid,
                                                              "status": "queued", "source": "latest",
                                                              "attempts": 0, "created_at": now()}},
                                            upsert=True)
            queued_latest += 1 if res.upserted_id else 0
# 2. claim: a pressed game first, then oldest first
lease = (datetime.now(timezone.utc) + timedelta(minutes=int(PAYLOAD["lease_minutes"]))).isoformat()
q = {"game_id": gid} if gid else {"$or": [{"status": "queued"}, {"status": "running", "lease_until": {"$lt": now()}}]}
if not gid and not auto_open:
    q = {"$and": [q, {"source": {"$ne": "latest"}}]}   # past today's cap: pressed games only
if gid:
    cands = list(db.watch_queue.find(q, {"_id": 0}).limit(1))
else:
    # Pressed rows are read on their own: with every student queued, they must never sit
    # beyond the first rows read behind a backlog of automatic ones.
    cands = list(db.watch_queue.find({"$and": [q, {"source": "pressed"}]}, {"_id": 0}).limit(50))
    cands += list(db.watch_queue.find({"$and": [q, {"source": {"$ne": "pressed"}}]}, {"_id": 0}
                                      ).sort("created_at", 1).limit(200))
cands.sort(key=lambda r: (r.get("source") != "pressed", r.get("created_at") or ""))
rows = []
for row in cands[:limit] if not gid else cands[:1]:
    res = db.watch_queue.update_one({"game_id": row["game_id"], "status": row.get("status")},
                                    {"$set": {"status": "running", "lease_until": lease, "started_at": now(),
                                              "stage": "reading", "stage_at": now(), "plies": None, "stops": None},
                                     "$inc": {"attempts": 1}})
    if res.modified_count != 1 and not gid:
        continue
    # The engine half, when it is already done under the current stop rules.
    prepared = db.watch_prepared.find_one({"game_id": row["game_id"], "schema_version": PAYLOAD["schema_version"]},
                                          {"_id": 0, "written": 0})
    game = db.games.find_one({"game_id": row["game_id"]},
                             {"_id": 0, "game_id": 1, "user_id": 1, "pgn": 1, "user_color": 1})
    rows.append({"queue": row, "game": game, "prepared": prepared})
emit({"rows": rows, "queued_latest": queued_latest, "active": len(active), "spent_today": round(spent, 2),
      "auto_open": auto_open})
'''

# Students active in the last ACTIVE_DAYS: a game of theirs imported, or a login. Dates are
# stored both as ISO text and as datetimes across the codebase, so both are compared (Mongo
# compares a string only with a string). Run once an hour, not on every pass: it reads games.
_REMOTE_ACTIVE = _REMOTE_PRELUDE + r'''
since = datetime.now(timezone.utc) - timedelta(days=int(PAYLOAD["active_days"]))
iso = since.isoformat()
ids = set(db.games.distinct("user_id", {"$or": [{"imported_at": {"$gte": iso}}, {"imported_at": {"$gte": since}}]}))
for u in db.users.find({"$or": [{"last_login": {"$gte": iso}}, {"last_login": {"$gte": since}}]},
                       {"_id": 0, "user_id": 1}):
    ids.add(u.get("user_id"))
emit({"ids": sorted(i for i in ids if i)})
'''

_REMOTE_FETCH = _REMOTE_PRELUDE + r'''
game = db.games.find_one({"game_id": PAYLOAD["game_id"]},
                         {"_id": 0, "game_id": 1, "user_id": 1, "pgn": 1, "user_color": 1})
emit({"rows": [{"queue": {"game_id": PAYLOAD["game_id"]}, "game": game}] if game else []})
'''

# What the coach already understands about this player, for the words (2026-12-09).
# Only the habit is read: the one difficulty his file is tracking, and the rule
# written for it. The reading itself is services.player_coach_file.student_read,
# run on the worker, because this snippet has pymongo and nothing else.
_REMOTE_STUDENT = _REMOTE_PRELUDE + r'''
doc = db[PAYLOAD["collection"]].find_one({"user_id": PAYLOAD["user_id"]}, {"_id": 0, "habit": 1})
emit({"doc": doc})
'''

# The engine half is done. A game nobody has opened stops here ("prepared"); one the student
# pressed, even while it was being read, goes straight on to the words.
_REMOTE_PREPARED = _REMOTE_PRELUDE + r'''
p = PAYLOAD["prepared"]
db.watch_prepared.create_index("game_id", unique=True)
db.watch_prepared.replace_one({"game_id": p["game_id"]}, p, upsert=True)
waits = False
if PAYLOAD["may_wait"]:
    waits = db.watch_queue.update_one(
        {"game_id": p["game_id"], "status": "running", "source": "latest"},
        {"$set": {"status": "prepared", "finished_at": now(), "lease_until": None, "last_error": None,
                  "attempts": 0, "ready_stops": len(p["stops"])}}).modified_count == 1
emit({"waits": waits})
'''

# The stops written so far, for a student already watching. Never creates the row: the
# finished session removes it, and a late report must not bring it back.
_REMOTE_STOPS = _REMOTE_PRELUDE + r'''
db.watch_prepared.update_one({"game_id": PAYLOAD["game_id"]}, {"$set": {"written": PAYLOAD["written"]}})
emit({"ok": True})
'''

_REMOTE_WRITE = _REMOTE_PRELUDE + r'''
s = PAYLOAD["session"]
s["written_at"] = now()
db.watch_sessions.replace_one({"game_id": s["game_id"]}, s, upsert=True)
db.watch_prepared.delete_one({"game_id": s["game_id"]})
row = db.watch_queue.find_one_and_update(
    {"game_id": s["game_id"], "status": {"$ne": "done"}},
    {"$set": {"status": "done", "finished_at": now(), "lease_until": None, "last_error": None}},
    projection={"_id": 0, "source": 1})
# The spend log: what Watch cost today, automatic and pressed apart. Counted once per
# finished queue row, so a session sent again after a lost reply is not counted twice.
if row is not None:
    kind = "latest" if row.get("source") == "latest" else "pressed"
    db.watch_spend.update_one({"_id": datetime.now(timezone.utc).date().isoformat()},
                              {"$inc": {kind + "_usd": float(s.get("cost_usd") or 0), kind + "_games": 1},
                               "$set": {"updated_at": now()}}, upsert=True)
emit({"ok": True, "game_id": s["game_id"]})
'''

_REMOTE_STAGE = _REMOTE_PRELUDE + r'''
fields = {"stage": PAYLOAD["stage"], "stage_at": now()}
for k in ("plies", "stops"):
    if PAYLOAD.get(k) is not None:
        fields[k] = int(PAYLOAD[k])
db.watch_queue.update_one({"game_id": PAYLOAD["game_id"], "status": "running"}, {"$set": fields})
db.watch_worker.update_one({"_id": "pc"}, {"$set": {"last_pass_at": now()}}, upsert=True)
emit({"ok": True})
'''

_REMOTE_RELEASE = _REMOTE_PRELUDE + r'''
mine = {"game_id": PAYLOAD["game_id"], "status": "running"}
error = str(PAYLOAD.get("error") or "")[:2000]
status = PAYLOAD.get("status", "failed")
again = False
if status == "queued":
    # Back in the queue, a few times only. "attempts" counts a student's presses against a
    # limit, so a try that was not the game's fault is taken off it again.
    # "free" is trouble that stopped the whole worker: it does not use a go up.
    free = bool(PAYLOAD.get("free"))
    again = db.watch_queue.update_one(
        mine if free else {**mine, "requeues": {"$not": {"$gte": int(PAYLOAD["max_requeues"])}}},
        {"$set": {"status": "queued", "lease_until": None, "last_error": error},
         "$inc": {"attempts": -1} if free else {"requeues": 1, "attempts": -1}}).modified_count == 1
    status = "failed"
if not again:
    db.watch_queue.update_one(mine, {"$set": {"status": status, "lease_until": None, "last_error": error,
                                              "finished_at": now(), "requeues": 0}})
emit({"ok": True, "again": again})
'''


# The OpenAI key lives only in the prod backend container. The call is relayed through it so the
# key never leaves prod; urllib's own timeout ends a stuck call there (2026-12-09 trial: one call
# hung past 400 s in a throwaway container and kept running after ssh gave up).
OPENAI_TIMEOUT_S = 180

_REMOTE_OPENAI = r'''
import base64, json, os, urllib.request, urllib.error
body = base64.b64decode(%(payload)r)
req = urllib.request.Request("https://api.openai.com/v1/chat/completions", data=body,
                             headers={"Authorization": "Bearer " + os.environ["OPENAI_API_KEY"],
                                      "Content-Type": "application/json"})
try:
    out = json.loads(urllib.request.urlopen(req, timeout=%(timeout)d).read().decode("utf-8"))
except urllib.error.HTTPError as e:
    out = {"relay_error": e.code, "body": e.read().decode("utf-8", "replace")[:400]}
except Exception as e:
    out = {"relay_error": type(e).__name__, "body": str(e)[:400]}
print("RESULT_JSON:" + json.dumps(out))
'''


# Runs on prod for as long as the worker is up: one ssh session instead of an ssh call every
# second. Prints WAKE while anything is queued, and keeps the waiting card's "worker online"
# fresh. It ends when its stdin closes (the worker or ssh went away) or after WATCHER_LIFE_S.
_REMOTE_WATCH = r'''
import os, sys, threading, time
from datetime import datetime, timezone
from pymongo import MongoClient
threading.Thread(target=lambda: (sys.stdin.read(), os._exit(0)), daemon=True).start()
db = MongoClient(os.environ["MONGO_URL"])[os.environ.get("DB_NAME", "chess_coach")]
def now(): return datetime.now(timezone.utc).isoformat()
t0 = time.time(); beat = 0.0
while time.time() - t0 < %(life)d:
    q = {"$or": [{"status": "queued"}, {"status": "running", "lease_until": {"$lt": now()}}]}
    if db.watch_queue.find_one(q, {"_id": 1}):
        print("WAKE", flush=True)
    if time.time() - beat >= 20:
        db.watch_worker.update_one({"_id": "pc"}, {"$set": {"last_pass_at": now(), "every_s": %(poll)d}},
                                   upsert=True)
        print("BEAT", flush=True)
        beat = time.time()
    time.sleep(%(poll)d)
'''


class Watcher:
    """The worker's side of _REMOTE_WATCH: wait() returns True when prod has work."""

    def __init__(self):
        self.proc = None
        self.lines: "queue.Queue[str]" = queue.Queue()
        self.started = 0.0

    def _start(self) -> None:
        code = base64.b64encode((_REMOTE_WATCH % {"life": WATCHER_LIFE_S, "poll": POLL_S}).encode()).decode()
        cmd = ["ssh", *SSH_OPTS, SSH,
               f"docker exec -i {CONTAINER} python3 -u -c \"import base64;exec(base64.b64decode('{code}'))\""]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     text=True)
        self.started = time.time()
        proc = self.proc
        threading.Thread(target=lambda: [self.lines.put(ln.strip()) for ln in proc.stdout], daemon=True).start()

    def wait(self, timeout: float) -> bool:
        if self.proc is None or self.proc.poll() is not None:
            if self.proc is not None:
                log.warning("queue watcher ended (code %s); starting a new one", self.proc.returncode)
                time.sleep(5)
            self._start()
            return True          # claim once while the watcher comes up, so nothing waits on it
        woke = False
        try:
            line = self.lines.get(timeout=timeout)
            woke = line == "WAKE"
            while True:          # drain: a busy build leaves many WAKE lines behind
                woke = self.lines.get_nowait() == "WAKE" or woke
        except queue.Empty:
            pass
        return woke

    def close(self) -> None:
        if self.proc and self.proc.poll() is None:
            try:
                self.proc.stdin.close()
                self.proc.wait(timeout=10)
            except Exception:  # noqa: BLE001
                self.proc.kill()


def remote(script: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Run a python snippet inside the prod container with a JSON payload; return its JSON."""
    encoded = base64.b64encode(json.dumps(payload, default=str).encode("utf-8")).decode("ascii")
    cmd = ["ssh", *SSH_OPTS, SSH, f"docker exec -i {CONTAINER} python3 -"]
    try:
        proc = subprocess.run(cmd, input=script % {"payload": encoded}, text=True, capture_output=True, timeout=300)
    except subprocess.TimeoutExpired as exc:
        raise TryAgainLater("remote failed: no answer in 300 s") from exc
    if proc.returncode != 0:
        kind = TryAgainLater if server_down(proc.returncode, proc.stderr) else RuntimeError
        raise kind(f"remote failed ({proc.returncode}): {proc.stderr.strip()[-800:]}")
    for line in reversed(proc.stdout.splitlines()):
        if line.startswith("RESULT_JSON:"):
            return json.loads(line[len("RESULT_JSON:"):])
    raise RuntimeError(f"remote printed no result: {proc.stdout[-800:]}")


# --- the model, headless --------------------------------------------------------

def claude_binary() -> str:
    """On Windows the npm shim is a .cmd; run the real exe so the schema skips cmd.exe quoting."""
    import shutil
    found = shutil.which(CLAUDE_BIN) or CLAUDE_BIN
    if found.lower().endswith(".cmd"):
        exe = Path(found).parent / "node_modules" / "@anthropic-ai" / "claude-code" / "bin" / "claude.exe"
        if exe.exists():
            return str(exe)
    return found


def ask(system: str, user_text: str, schema: Dict[str, Any], model: str) -> Tuple[Dict[str, Any], Optional[float]]:
    """One model call: OpenAI models through the prod relay, Claude models through headless Claude."""
    if model.startswith("gpt"):
        return openai_ask(system, user_text, schema, model)
    return claude_ask(system, user_text, schema, model)


def strict_schema(x: Any) -> Any:
    """OpenAI strict mode: every object closes its properties and requires all of them.

    Without strict mode gpt-6-luna sometimes sent back the schema itself instead of an answer
    (2026-12-08 trial, caught as no_beats)."""
    if isinstance(x, dict):
        x = {k: strict_schema(v) for k, v in x.items()}
        if x.get("type") == "object" and "properties" in x:
            x["additionalProperties"] = False
            x["required"] = list(x["properties"])
        return x
    if isinstance(x, list):
        return [strict_schema(v) for v in x]
    return x


def openai_ask(system: str, user_text: str, schema: Dict[str, Any], model: str
               ) -> Tuple[Dict[str, Any], Optional[float]]:
    """One OpenAI chat call in strict JSON mode, relayed through the prod container's key."""
    from services.llm_usage import cost_usd
    body = {"model": model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user_text}],
            "response_format": {"type": "json_schema",
                                "json_schema": {"name": "answer", "schema": strict_schema(schema), "strict": True}}}
    encoded = base64.b64encode(json.dumps(body).encode("utf-8")).decode("ascii")
    script = _REMOTE_OPENAI % {"payload": encoded, "timeout": OPENAI_TIMEOUT_S}
    cmd = ["ssh", *SSH_OPTS, SSH, f"docker exec -i {CONTAINER} python3 -"]
    err, later = "", False
    for attempt in range(MODEL_TRIES):
        down = False
        try:
            proc = subprocess.run(cmd, input=script, text=True, encoding="utf-8", capture_output=True,
                                  timeout=OPENAI_TIMEOUT_S + 60)
            line = next((ln for ln in reversed(proc.stdout.splitlines()) if ln.startswith("RESULT_JSON:")), None)
            out = json.loads(line[len("RESULT_JSON:"):]) if line else {"relay_error": proc.returncode,
                                                                       "body": proc.stderr[-400:]}
            if "relay_error" not in out:
                msg = out["choices"][0]["message"]
                if msg.get("refusal") or not msg.get("content"):
                    raise RuntimeError(f"no content: {str(msg.get('refusal'))[:200]}")
                ans = json.loads(msg["content"])
                if not isinstance(ans, dict):
                    raise RuntimeError("model answer is not an object")
                u = out.get("usage") or {}
                cached = (u.get("prompt_tokens_details") or {}).get("cached_tokens") or 0
                return ans, cost_usd(model, u.get("prompt_tokens", 0), u.get("completion_tokens", 0), cached)
            code = out.get("relay_error")
            err = f"{code}: {out.get('body')}"
            down = line is None and server_down(code, proc.stderr)
            # A name is the relay's own network trouble; 429 and up is OpenAI too busy to answer.
            later = down or isinstance(code, str) or (line is not None and (code == 429 or code >= 500))
        except subprocess.TimeoutExpired as e:
            err, down, later = f"TimeoutExpired: {str(e)[:300]}", True, True
        except (RuntimeError, ValueError, KeyError, IndexError) as e:
            err, later = f"{type(e).__name__}: {str(e)[:300]}", False
        log.warning("openai call failed (attempt %d): %s", attempt + 1, err.replace("\n", " ")[:300])
        if attempt + 1 == MODEL_TRIES:
            break
        if not down:
            time.sleep(20 * (attempt + 1))
        elif not wait_for_server():
            break
    raise (TryAgainLater if later else RuntimeError)(f"openai call failed {MODEL_TRIES} times: {err[:500]}")


# Every `claude -p` reads and rewrites the shared ~/.claude.json at start. 2026-12-09: eight
# checker calls started together and one read it half-written ("JSON Parse error: Unexpected
# EOF"); the CLI restored a backup itself, and the call waited 60 s to retry. So: at most
# CLAUDE_LANES at once, starts spaced CLAUDE_START_GAP_S apart, and a config clash retries fast.
# 2026-12-09: with both sides' stops a game has twice the stops, and 2 lanes made a 16-stop game
# spend 162 s writing. The clash came from simultaneous STARTS, which the gap below spaces out.
CLAUDE_LANES = int(os.environ.get("WATCH_CLAUDE_LANES") or 2)
CLAUDE_START_GAP_S = 1.5
_claude_gate = threading.Semaphore(CLAUDE_LANES)
_claude_start_lock = threading.Lock()
_claude_last_start = [0.0]


def _run_claude(cmd: List[str], user_text: str, env: Dict[str, str]) -> subprocess.CompletedProcess:
    with _claude_gate:
        with _claude_start_lock:
            wait = _claude_last_start[0] + CLAUDE_START_GAP_S - time.time()
            if wait > 0:
                time.sleep(wait)
            _claude_last_start[0] = time.time()
        return subprocess.run(cmd, input=user_text, text=True, encoding="utf-8", capture_output=True,
                              timeout=900, env=env, cwd=str(LOG_DIR))


def login_works() -> bool:
    """One tiny Claude call."""
    cmd = [claude_binary(), "-p", "--output-format", "json", "--max-turns", "1", "--tools", "",
           "--no-session-persistence", "--model", "haiku"]
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
    try:
        return _run_claude(cmd, "Reply with OK.", env).returncode == 0
    except Exception:  # noqa: BLE001
        return False


def wait_for_login(code_at_start: float) -> bool:
    """Take no lessons until Claude answers again. False when the worker's code changed meanwhile."""
    log.error("CLAUDE IS SIGNED OUT ON THIS PC. No Watch lessons are being made. To fix: run `claude`, then /login. "
              "Checking every %d s; lessons start again by themselves.", LOGIN_CHECK_S)
    t0 = time.time()
    while not login_works():
        time.sleep(LOGIN_CHECK_S)
        if _code_stamp() != code_at_start:
            return False
        log.error("Claude is still signed out (%.0f min): no Watch lessons", (time.time() - t0) / 60)
    log.info("Claude is signed in again; taking lessons")
    return True


def claude_ask(system: str, user_text: str, schema: Dict[str, Any], model: str
               ) -> Tuple[Dict[str, Any], Optional[float]]:
    """One model call, no tools, one turn. Retries with backoff (Round 2: parallel lanes hit limits)."""
    cmd = [claude_binary(), "-p", "--output-format", "json", "--max-turns", "1", "--tools", "",
           "--no-session-persistence", "--system-prompt", system, "--json-schema", json.dumps(schema),
           "--model", model]
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    proc = None
    for attempt in range(MODEL_TRIES):
        proc = _run_claude(cmd, user_text, env)
        if proc.returncode == 0:
            break
        out = proc.stderr or proc.stdout
        if signed_out(out):
            raise LoginExpired("Claude's login on this PC has expired")
        log.warning("model call failed (attempt %d): %s", attempt + 1, out[-300:].replace("\n", " "))
        time.sleep(3 if "Configuration error" in out else 60 * (attempt + 1))
    else:
        raise RuntimeError(f"model call failed {MODEL_TRIES} times: {(proc.stderr or proc.stdout)[-500:]}")
    envelope = None
    for line in reversed(proc.stdout.splitlines()):
        if line.strip().startswith("{"):
            envelope = json.loads(line)
            break
    if envelope is None:
        raise RuntimeError(f"model printed no JSON envelope: {proc.stdout[-500:]}")
    ans = envelope.get("structured_output")
    if ans is None:
        raw = envelope.get("result")
        ans = json.loads(raw[raw.find("{"):raw.rfind("}") + 1]) if isinstance(raw, str) else raw
    if not isinstance(ans, dict):
        raise RuntimeError("model answer is not an object")
    return ans, envelope.get("total_cost_usd")


# --- one game -------------------------------------------------------------------

def viewer_elo(pgn: str, user_color: str) -> Optional[int]:
    """The player's rating in this game, from the PGN (what the probes used)."""
    import chess.pgn
    game = chess.pgn.read_game(io.StringIO(pgn or ""))
    if game is None:
        return None
    raw = game.headers.get("WhiteElo" if user_color == "white" else "BlackElo", "")
    return int(raw) if raw.isdigit() else None


class Tools:
    """The engine and Maia, loaded once per pass (Maia is ~1 GB in memory: one copy only)."""

    def __init__(self, engine_path: str):
        import chess.engine
        from services.human_behavior_engine import Maia2Provider
        from services.watch_session.picker import maia_natural_moves
        self.engine_path = engine_path
        self.eng = None
        self.pool = None
        self.natural = maia_natural_moves(Maia2Provider(model_type="rapid", device="cpu", model_path=MAIA_PATH))

    def fresh_engine(self):
        """A new Stockfish per game: one that dies on a bad position never takes the next game with it."""
        self.close()
        self.eng = start_engine(self.engine_path, 128)
        return self.eng

    def fresh_pool(self, n: int = 0):
        """ENGINES new Stockfish processes per game, Threads=1 each, as fresh_engine was."""
        from services.watch_session.pool import EnginePool
        self.close()
        engines = []
        try:
            for _ in range(n or ENGINES):
                engines.append(start_engine(self.engine_path, 64))
        except TryAgainLater:
            for e in engines:
                e.close()
            raise
        self.pool = EnginePool(engines)
        return self.pool

    def close(self) -> None:
        if self.pool is not None:
            self.pool.close()
            self.pool = None
        if self.eng is None:
            return
        try:
            self.eng.quit()
        except Exception:  # noqa: BLE001
            pass
        self.eng = None


_stage_lane = ThreadPoolExecutor(1, thread_name_prefix="watch-stage")   # one lane keeps the stages in order


def report_stage(game_id: str, stage: str, **counts: Any) -> None:
    """Tell prod which step this game is on, for the waiting card. Never fails or slows the build:
    the ssh call takes a second or two, so it runs beside the build."""
    def send() -> None:
        try:
            remote(_REMOTE_STAGE, {"game_id": game_id, "stage": stage, **counts})
        except Exception as exc:  # noqa: BLE001
            log.warning("stage %s for %s not reported: %s", stage, game_id, str(exc)[:200])
    _stage_lane.submit(send)


def report_stops(game_id: str, written: List[Dict[str, Any]]) -> None:
    """The stops written so far, for a student already watching. Beside the build, like report_stage."""
    def send() -> None:
        try:
            remote(_REMOTE_STOPS, {"game_id": game_id, "written": written})
        except Exception as exc:  # noqa: BLE001
            log.warning("written stops for %s not reported: %s", game_id, str(exc)[:200])
    _stage_lane.submit(send)


def student_slice(user_id: Optional[str]) -> Optional[Dict[str, Any]]:
    """What the coach understands about this player: read ONCE per game, not per stop.

    Never fails a build. Watch without the student is what shipped before, so a read
    that cannot be done is logged and the game is written the old, generic way."""
    if not user_id:
        return None
    try:
        from services.player_coach_file import COLLECTION, student_read
        out = remote(_REMOTE_STUDENT, {"user_id": user_id, "collection": COLLECTION})
        return student_read(out.get("doc")) or None
    except Exception as exc:  # noqa: BLE001
        log.warning("no student context for %s: %s", user_id, str(exc)[:200])
        return None


def prepare(game: Dict[str, Any], tools: Tools) -> Dict[str, Any]:
    """The engine half of one game. No AI."""
    from services.watch_session import prepare_session
    color = (game.get("user_color") or "").lower()
    if color not in ("white", "black"):
        raise ValueError("game has no user_color")
    elo = viewer_elo(game.get("pgn") or "", color)
    if elo is None:
        raise ValueError("no rating for the player in the PGN")
    return prepare_session(game, elo, tools.natural, None, pool=tools.fresh_pool())


def write(prepared: Dict[str, Any], on_stops=None) -> Dict[str, Any]:
    """The words of a prepared game. No engine."""
    from services.watch_session import write_session
    return write_session(prepared, ask, student=student_slice(prepared.get("user_id")), on_stops=on_stops)


def send_one(path: Path) -> bool:
    """Write one built session to prod; the file stays for the next pass if that fails."""
    try:
        session = json.loads(path.read_text(encoding="utf-8"))
        remote(_REMOTE_WRITE, {"session": session})
    except Exception:  # noqa: BLE001
        log.exception("write to prod failed for %s; kept at %s for the next pass", path.stem, path)
        return False
    path.unlink()
    log.info("%s written to prod", path.stem)
    return True


def send_pending() -> None:
    """Send sessions a previous pass built but could not write."""
    for path in sorted(PENDING_DIR.glob("*.json")) if PENDING_DIR.exists() else []:
        send_one(path)


def main(argv: Optional[List[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--limit", type=int, default=2)
    ap.add_argument("--game", default=None, help="build one game by game_id, whatever its queue state")
    ap.add_argument("--engine", default=os.environ.get("STOCKFISH_PATH"))
    ap.add_argument("--maia", default=None, help="the rapid_model.pt to load (default: MAIA2_MODEL_PATH)")
    ap.add_argument("--loop", action="store_true",
                    help="stay up with Maia loaded and build a pressed game within seconds (Task Scheduler restarts it)")
    ap.add_argument("--dry-run", action="store_true",
                    help="with --game: read the game, build, save locally; nothing on prod changes")
    args = ap.parse_args(argv)
    if args.dry_run and not args.game:
        print("--dry-run needs --game (a pass would claim queue rows)", file=sys.stderr)
        return 2
    if args.maia:
        global MAIA_PATH
        MAIA_PATH = args.maia
    if not Path(MAIA_PATH).exists():
        print(f"Maia model not found: {MAIA_PATH}", file=sys.stderr)
        return 2
    if not args.engine:
        print("set STOCKFISH_PATH or pass --engine", file=sys.stderr)
        return 2

    LOG_DIR.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s",
                        handlers=[logging.FileHandler(LOG_DIR / "worker.log", encoding="utf-8"),
                                  logging.StreamHandler(sys.stdout)])
    lock = LOG_DIR / "worker.lock"
    if lock.exists() and time.time() - lock.stat().st_mtime < LOCK_STALE_S:
        log.info("another pass is running (lock %s); leaving", lock)
        return 0
    lock.write_text(str(os.getpid()))
    stop_beat = threading.Event()
    threading.Thread(target=_heartbeat, args=(lock, stop_beat), daemon=True).start()
    tools = None
    watcher = None
    try:
        if args.dry_run:
            rows = remote(_REMOTE_FETCH, {"game_id": args.game}).get("rows") or []
            tools = Tools(args.engine)
            process(rows, tools, dry_run=True)
            return 0
        if not args.loop:
            send_pending()
            rows = claim(args.limit, args.game, EVERY_S)
            if rows:
                tools = Tools(args.engine)
                process(rows, tools)
            return 0
        # --loop: stay up with Maia loaded; the watcher wakes us within about a second of a press.
        tools = Tools(args.engine)
        watcher = Watcher()
        log.info("watching the queue (Maia loaded, %d engines per game)", ENGINES)
        last_claim = 0.0
        code_at_start = _code_stamp()
        while True:
            if _code_stamp() != code_at_start:
                log.info("worker code changed on disk; exiting so Task Scheduler starts the new code")
                return 0
            woke = watcher.wait(timeout=5.0)
            if not woke and time.time() - last_claim < LATEST_EVERY_S:
                continue
            last_claim = time.time()
            try:
                send_pending()
                rows = claim(args.limit, None, POLL_S)
                if rows:
                    process(rows, tools)
            except LoginExpired:
                # The watcher tells prod a worker is ready, which is not true until the login works.
                watcher.close()
                if not wait_for_login(code_at_start):
                    log.info("worker code changed on disk; exiting so Task Scheduler starts the new code")
                    return 0
                watcher, last_claim = Watcher(), 0.0
            except Exception:  # noqa: BLE001 - a slow ssh call must not end the loop; try again shortly
                log.exception("loop step failed; trying again in 10 s")
                time.sleep(10)
    except Exception:  # noqa: BLE001 - Task Scheduler drops stderr; the log is the only record
        log.exception("pass failed")
        return 1
    finally:
        stop_beat.set()
        if watcher:
            watcher.close()
        if tools:
            tools.close()
        try:
            lock.unlink()
        except OSError:
            pass


def _code_stamp() -> float:
    """Newest change time of the worker and the Watch package: --loop leaves when it moves,
    so moving the _watch_worker checkout is the whole update (no process to kill)."""
    files = [Path(__file__)] + list((BACKEND / "services" / "watch_session").glob("*.py"))
    return max((f.stat().st_mtime for f in files if f.exists()), default=0.0)


def _heartbeat(lock: Path, stop: threading.Event) -> None:
    """Keep the lock fresh while this process lives, so a dead worker's lock goes stale fast."""
    while not stop.wait(15):
        try:
            os.utime(lock, None)
        except OSError:
            pass


ACTIVE_EVERY_S = 3600
_active: Dict[str, Any] = {"at": 0.0, "ids": []}


def active_students() -> List[str]:
    """Students active in the last ACTIVE_DAYS, read from prod at most once an hour.
    A failed read keeps the last list (empty at start: then only pressed games are built)."""
    if time.time() - _active["at"] > ACTIVE_EVERY_S:
        try:
            ids = remote(_REMOTE_ACTIVE, {"active_days": ACTIVE_DAYS}).get("ids") or []
            _active.update(at=time.time(), ids=ids)
            log.info("%d student(s) active in the last %d days", len(ids), ACTIVE_DAYS)
        except Exception:  # noqa: BLE001 - a slow ssh call; pressed games still go through
            log.exception("reading the active students failed; keeping the last list")
    return _active["ids"]


def claim(limit: int, game_id: Optional[str], every_s: int) -> List[Dict[str, Any]]:
    claimed = remote(_REMOTE_CLAIM, {"limit": limit, "game_id": game_id, "daily_cap_usd": DAILY_CAP_USD,
                                     "active_ids": [] if game_id else active_students(), "latest_n": LATEST_N,
                                     "lease_minutes": LEASE_MINUTES, "every_s": every_s,
                                     "schema_version": SCHEMA_VERSION})
    rows = claimed.get("rows") or []
    if rows or claimed.get("queued_latest"):
        log.info("queued %s latest game(s) of %s active student(s); claimed %d; automatic builds today $%.2f of $%.0f%s",
                 claimed.get("queued_latest"), claimed.get("active"), len(rows), claimed.get("spent_today") or 0,
                 DAILY_CAP_USD, "" if claimed.get("auto_open", True) else " (capped: pressed games only)")
    return rows


def release(game_id: str, status: str, error: str, free: bool = False) -> None:
    """Give a claimed row back. If the server cannot be told, the row's lease runs out and the
    queue takes it back by itself; it never stops the other rows."""
    for _ in range(RELEASE_TRIES):
        try:
            out = remote(_REMOTE_RELEASE, {"game_id": game_id, "status": status, "error": error,
                                           "max_requeues": MAX_REQUEUES, "free": free})
            if status == "queued":
                log.info("%s %s", game_id, "is back in the queue" if out.get("again")
                         else "failed: it has been queued again enough times")
            return
        except TryAgainLater as exc:
            log.warning("could not release %s: %s", game_id, str(exc)[:200])
            wait_for_server()
        except Exception:  # noqa: BLE001
            log.exception("could not release %s", game_id)
            return


def process(rows: List[Dict[str, Any]], tools: "Tools", dry_run: bool = False) -> None:
    """Build and send each claimed row. A failed build releases its row; it never stops the others,
    unless Claude is signed out: then every row not built goes back, at no cost to it."""
    for n, row in enumerate(rows):
        game = row.get("game") or {}
        gid = row["queue"]["game_id"]
        t0 = time.time()
        try:
            if not game:
                raise ValueError("game not found")
            prepared = row.get("prepared")
            if not prepared:
                if not dry_run:
                    from services.watch_session.picker import game_moves
                    report_stage(gid, "reading", plies=len(game_moves(game.get("pgn") or "")))
                prepared = prepare(game, tools)
                if not dry_run:
                    # A game with no stops has no words to wait for: it is finished below.
                    may_wait = bool(prepared["stops"]) and not WORDS_AHEAD
                    if remote(_REMOTE_PREPARED, {"prepared": prepared, "may_wait": may_wait}).get("waits"):
                        log.info("%s prepared: %d stops, %ss engine, words when it is opened", gid,
                                 len(prepared["stops"]), prepared["seconds"]["engine"])
                        continue
            if not dry_run:
                report_stage(gid, "writing", stops=len(prepared["stops"]))
            session = write(prepared, on_stops=None if dry_run else lambda done: report_stops(gid, done))
        except LoginExpired as exc:
            if not dry_run:
                for r in rows[n:]:
                    release(r["queue"]["game_id"], "queued", str(exc), free=True)
            raise
        except UnsupportedGame as exc:
            log.info("%s unsupported: %s", gid, exc)
            if not dry_run:
                release(gid, "unsupported", str(exc))
            continue
        except Exception as exc:  # noqa: BLE001
            log.exception("build failed for %s", gid)
            if not dry_run:
                release(gid, "queued" if temporary(exc) else "failed", f"{type(exc).__name__}: {exc}")
            continue
        log.info("%s -> %s stops, %s shown, $%.2f, %ss engine, %ss writer", gid, session["counts"]["stops"],
                 session["counts"]["shown"], session["cost_usd"], session["seconds"]["engine"],
                 session["seconds"]["writer"])
        if dry_run:
            out = LOG_DIR / f"dry_{gid}.json"
            out.write_text(json.dumps(session, indent=1, default=str), encoding="utf-8")
            print(f"written to {out}")
            continue
        PENDING_DIR.mkdir(parents=True, exist_ok=True)
        pending = PENDING_DIR / f"{gid}.json"
        pending.write_text(json.dumps(session, default=str), encoding="utf-8")
        report_stage(gid, "saving")
        send_one(pending)
        log.info("%s ready %.0fs after it was claimed", gid, time.time() - t0)


if __name__ == "__main__":
    sys.exit(main())
