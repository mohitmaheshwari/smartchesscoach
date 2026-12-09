"""The Watch worker: runs on Mohit's PC, builds "Watch with coach" sessions for prod.

    python backend/scripts/watch_session_worker.py              # one pass
    python backend/scripts/watch_session_worker.py --game G     # one game, whatever its queue state
    python backend/scripts/watch_session_worker.py --dry-run    # build and print; write nothing

Scope: docs/coach_session_engine_scope.md (signed 2026-12-03). Same pattern as
why_queue_worker.py: prod is reached only over ssh + docker exec; the engine,
Maia-2 and the model run here. Scheduled by Windows Task Scheduler.

One pass:
  1. on prod: queue the latest LATEST_N analysed games of every user with the
     `watch_with_coach` flag that have no session and no queue row yet;
  2. claim up to --limit queued rows (a lease, so two passes never build the
     same game), newest press first;
  3. for each: build the session (services.watch_session.build_session) with
     the local Stockfish and local Maia-2. The writer (gpt-6-luna since
     2026-12-09) is called through the prod container, whose OPENAI_API_KEY
     never leaves prod; the checker is headless Claude;
  4. write watch_sessions (one row per game) and mark the queue row done.
A build failure releases the row as failed with the error; it is not retried
automatically (a person re-queues it). A built session is kept on disk under
LOG_DIR/pending until prod has it: if the write over ssh fails (the shared box
is slow), the next pass sends it again instead of building it again.

Env (all optional):
  WATCH_SSH              root@72.60.204.176
  WATCH_CONTAINER        chess-coach-backend
  STOCKFISH_PATH         local engine binary (required unless --engine)
  MAIA2_MODEL_PATH       local rapid_model.pt (default: backend/maia2_models/rapid_model.pt)
  CLAUDE_BIN             claude
  WATCH_LOG_DIR          where the log and the lock live
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import logging
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
BACKEND = HERE.parent
sys.path.insert(0, str(BACKEND))

from services.watch_session.picker import UnsupportedGame  # noqa: E402

SSH = os.environ.get("WATCH_SSH", "root@72.60.204.176")
CONTAINER = os.environ.get("WATCH_CONTAINER", "chess-coach-backend")
CLAUDE_BIN = os.environ.get("CLAUDE_BIN", "claude")
MAIA_PATH = os.environ.get("MAIA2_MODEL_PATH") or str(BACKEND / "maia2_models" / "rapid_model.pt")
LOG_DIR = Path(os.environ.get("WATCH_LOG_DIR") or (Path(os.environ.get("LOCALAPPDATA", str(Path.home())))
                                                    / "ChessGuru" / "watch_session"))
PENDING_DIR = LOG_DIR / "pending"
USER_FLAG = "watch_with_coach"
LATEST_N = 5
LEASE_MINUTES = 60
EVERY_S = int(os.environ.get("WATCH_EVERY_S") or 300)   # the Task Scheduler interval, for the waiting card's estimate
MODEL_TRIES = 4

log = logging.getLogger("watch_session_worker")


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
flag = PAYLOAD["flag"]
db.watch_queue.create_index("game_id", unique=True)
db.watch_sessions.create_index("game_id", unique=True)
# The waiting card reads this to say whether anyone is building games right now.
db.watch_worker.update_one({"_id": "pc"}, {"$set": {"last_pass_at": now(), "every_s": int(PAYLOAD["every_s"])}},
                           upsert=True)
queued_latest = 0
if not gid:
    # 1. the latest analysed games of each flagged user (user_id only is read from users)
    for u in db.users.find({"feature_flags." + flag + ".enabled": True}, {"_id": 0, "user_id": 1}):
        uid = u.get("user_id")
        if not uid:
            continue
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
cands = list(db.watch_queue.find(q, {"_id": 0}).limit(200))
cands.sort(key=lambda r: (r.get("source") != "pressed", r.get("created_at") or ""))
rows = []
for row in cands[:limit] if not gid else cands[:1]:
    res = db.watch_queue.update_one({"game_id": row["game_id"], "status": row.get("status")},
                                    {"$set": {"status": "running", "lease_until": lease, "started_at": now(),
                                              "stage": "reading", "stage_at": now(), "plies": None, "stops": None},
                                     "$inc": {"attempts": 1}})
    if res.modified_count != 1 and not gid:
        continue
    game = db.games.find_one({"game_id": row["game_id"]},
                             {"_id": 0, "game_id": 1, "user_id": 1, "pgn": 1, "user_color": 1})
    rows.append({"queue": row, "game": game})
emit({"rows": rows, "queued_latest": queued_latest})
'''

_REMOTE_FETCH = _REMOTE_PRELUDE + r'''
game = db.games.find_one({"game_id": PAYLOAD["game_id"]},
                         {"_id": 0, "game_id": 1, "user_id": 1, "pgn": 1, "user_color": 1})
emit({"rows": [{"queue": {"game_id": PAYLOAD["game_id"]}, "game": game}] if game else []})
'''

_REMOTE_WRITE = _REMOTE_PRELUDE + r'''
s = PAYLOAD["session"]
s["written_at"] = now()
db.watch_sessions.replace_one({"game_id": s["game_id"]}, s, upsert=True)
db.watch_queue.update_one({"game_id": s["game_id"]},
                          {"$set": {"status": "done", "finished_at": now(), "lease_until": None, "last_error": None}})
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
db.watch_queue.update_one({"game_id": PAYLOAD["game_id"], "status": "running"},
                          {"$set": {"status": PAYLOAD.get("status", "failed"), "lease_until": None,
                                    "last_error": str(PAYLOAD.get("error") or "")[:2000], "finished_at": now()}})
emit({"ok": True})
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


def remote(script: str, payload: Dict[str, Any]) -> Dict[str, Any]:
    """Run a python snippet inside the prod container with a JSON payload; return its JSON."""
    encoded = base64.b64encode(json.dumps(payload, default=str).encode("utf-8")).decode("ascii")
    cmd = ["ssh", "-o", "ConnectTimeout=20", "-o", "BatchMode=yes", SSH, f"docker exec -i {CONTAINER} python3 -"]
    proc = subprocess.run(cmd, input=script % {"payload": encoded}, text=True, capture_output=True, timeout=300)
    if proc.returncode != 0:
        raise RuntimeError(f"remote failed ({proc.returncode}): {proc.stderr.strip()[-800:]}")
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
    cmd = ["ssh", "-o", "ConnectTimeout=20", "-o", "BatchMode=yes", SSH, f"docker exec -i {CONTAINER} python3 -"]
    err = ""
    for attempt in range(MODEL_TRIES):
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
            err = f"{out.get('relay_error')}: {out.get('body')}"
        except (subprocess.TimeoutExpired, RuntimeError, ValueError, KeyError, IndexError) as e:
            err = f"{type(e).__name__}: {str(e)[:300]}"
        log.warning("openai call failed (attempt %d): %s", attempt + 1, err.replace("\n", " ")[:300])
        time.sleep(20 * (attempt + 1))
    raise RuntimeError(f"openai call failed {MODEL_TRIES} times: {err[:500]}")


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
        proc = subprocess.run(cmd, input=user_text, text=True, encoding="utf-8", capture_output=True,
                              timeout=900, env=env, cwd=str(LOG_DIR))
        if proc.returncode == 0:
            break
        log.warning("model call failed (attempt %d): %s", attempt + 1,
                    (proc.stderr or proc.stdout)[-300:].replace("\n", " "))
        time.sleep(60 * (attempt + 1))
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
        self.natural = maia_natural_moves(Maia2Provider(model_type="rapid", device="cpu", model_path=MAIA_PATH))

    def fresh_engine(self):
        """A new Stockfish per game: one that dies on a bad position never takes the next game with it."""
        import chess.engine
        self.close()
        self.eng = chess.engine.SimpleEngine.popen_uci(self.engine_path)
        self.eng.configure({"Threads": 1, "Hash": 128})
        return self.eng

    def close(self) -> None:
        if self.eng is None:
            return
        try:
            self.eng.quit()
        except Exception:  # noqa: BLE001
            pass
        self.eng = None


def report_stage(game_id: str, stage: str, **counts: Any) -> None:
    """Tell prod which step this game is on, for the waiting card. Never fails the build."""
    try:
        remote(_REMOTE_STAGE, {"game_id": game_id, "stage": stage, **counts})
    except Exception as exc:  # noqa: BLE001
        log.warning("stage %s for %s not reported: %s", stage, game_id, str(exc)[:200])


def build(game: Dict[str, Any], tools: Tools, on_stage=None) -> Dict[str, Any]:
    from services.watch_session import build_session
    color = (game.get("user_color") or "").lower()
    if color not in ("white", "black"):
        raise ValueError("game has no user_color")
    elo = viewer_elo(game.get("pgn") or "", color)
    if elo is None:
        raise ValueError("no rating for the player in the PGN")
    return build_session(game, elo, tools.natural, tools.fresh_engine(), ask, on_stage=on_stage)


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
    if lock.exists() and time.time() - lock.stat().st_mtime < 3 * 3600:
        log.info("another pass is running (lock %s); leaving", lock)
        return 0
    lock.write_text(str(os.getpid()))
    tools = None
    try:
        if not args.dry_run:
            send_pending()
        claimed = remote(_REMOTE_FETCH, {"game_id": args.game}) if args.dry_run else remote(_REMOTE_CLAIM, {"limit": args.limit, "game_id": args.game, "flag": USER_FLAG,
                                         "latest_n": LATEST_N, "lease_minutes": LEASE_MINUTES,
                                         "every_s": EVERY_S})
        rows = claimed.get("rows") or []
        log.info("queued %s latest game(s); claimed %d", claimed.get("queued_latest"), len(rows))
        if rows:
            tools = Tools(args.engine)
        for row in rows:
            game = row.get("game") or {}
            gid = row["queue"]["game_id"]
            try:
                if not game:
                    raise ValueError("game not found")
                on_stage = None
                if not args.dry_run:
                    from services.watch_session.picker import game_moves
                    report_stage(gid, "reading", plies=len(game_moves(game.get("pgn") or "")))
                    on_stage = lambda stage, **c: report_stage(gid, stage, **c)  # noqa: E731
                session = build(game, tools, on_stage=on_stage)
            except UnsupportedGame as exc:
                log.info("%s unsupported: %s", gid, exc)
                if not args.dry_run:
                    remote(_REMOTE_RELEASE, {"game_id": gid, "status": "unsupported", "error": str(exc)})
                continue
            except Exception as exc:  # noqa: BLE001
                log.exception("build failed for %s", gid)
                if not args.dry_run:
                    remote(_REMOTE_RELEASE, {"game_id": gid, "status": "failed",
                                             "error": f"{type(exc).__name__}: {exc}"})
                continue
            log.info("%s -> %s stops, %s shown, $%.2f, %ss engine, %ss writer", gid, session["counts"]["stops"],
                     session["counts"]["shown"], session["cost_usd"], session["seconds"]["engine"],
                     session["seconds"]["writer"])
            if args.dry_run:
                out = LOG_DIR / f"dry_{gid}.json"
                out.write_text(json.dumps(session, indent=1, default=str), encoding="utf-8")
                print(f"written to {out}")
                continue
            PENDING_DIR.mkdir(parents=True, exist_ok=True)
            pending = PENDING_DIR / f"{gid}.json"
            pending.write_text(json.dumps(session, default=str), encoding="utf-8")
            report_stage(gid, "saving")
            send_one(pending)
        return 0
    except Exception:  # noqa: BLE001 - Task Scheduler drops stderr; the log is the only record
        log.exception("pass failed")
        return 1
    finally:
        if tools:
            tools.close()
        try:
            lock.unlink()
        except OSError:
            pass


if __name__ == "__main__":
    sys.exit(main())
