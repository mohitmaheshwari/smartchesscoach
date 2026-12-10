"""The test copy: the whole site on one address on this PC, with made-up students.

    . C:/Users/MIISCO/scc-test-tools/env.sh
    cd backend && $PY -m uvicorn app:app --app-dir ../testcopy --host 127.0.0.1 --port 8210

Adds to the real app: the built website, a start page at /, sign-in as a made-up student,
and buttons that put a feature back to "not seen yet". Never part of a release.
"""
import asyncio, copy, json, logging, os, sys, threading, time, uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
for p in (str(ROOT / "backend"), str(HERE)):
    if p not in sys.path:
        sys.path.insert(0, p)
assert os.environ.get("MONGO_URL") == "mongodb://127.0.0.1:27117", "only ever the test copy's own database"
assert os.environ.get("SCC_TEST_COPY") == "1", "the block on outside connections must be on"

from fastapi import Request                                         # noqa: E402
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, JSONResponse  # noqa: E402
import server                                                       # noqa: E402
from services.watch_session import SCHEMA_VERSION                   # noqa: E402

(ROOT.parent / "scc-test-tools" / "log" / "app.pid").write_text(str(os.getpid()))
app, db = server.app, server.db
BUILD = ROOT / "frontend" / "build"
CONF = HERE / "features.json"          # which games the buttons use
log = logging.getLogger("testcopy")
ASHA, RAVI = "test_asha", "test_ravi"


def conf():
    return json.loads(CONF.read_text(encoding="utf-8")) if CONF.exists() else {}


async def signed_in(uid: str, to: str):
    token = uuid.uuid4().hex
    await db.user_sessions.insert_one({"session_token": token, "user_id": uid,
                                       "created_at": datetime.now(timezone.utc).isoformat(),
                                       "expires_at": (datetime.now(timezone.utc) + timedelta(days=60)).isoformat()})
    r = RedirectResponse(to, status_code=303)
    r.set_cookie("session_token", token, httponly=True, samesite="lax", path="/", max_age=60 * 86400)
    return r


def here(path: str) -> str:
    return path if path.startswith("/") and not path.startswith("//") else "/home"


@app.get("/test/as/{uid}")
async def test_as(uid: str, to: str = "/home"):
    if uid not in (ASHA, RAVI):
        return JSONResponse({"detail": "no such test student"}, 404)
    return await signed_in(uid, here(to))


@app.get("/test/play")
async def play(to: str = "/play-with-coach"):
    """A fresh game: any game Asha left unfinished is put aside."""
    await db.coach_sessions.delete_many({"user_id": ASHA, "status": "active"})
    return await signed_in(ASHA, here(to))


@app.get("/test/home")
async def home_talk(talk: str = "practice_a"):
    """Home with one of the two practice talks (services/home_talk.py)."""
    os.environ["HOME_TALK_PRACTICE"] = talk if talk in ("practice_a", "practice_b") else ""
    return await signed_in(ASHA, "/home")


@app.get("/test/review-first-time")
async def review_first_time():
    """A game that has been read, but whose cards nobody has opened yet."""
    gid = conf()["review_game"]
    await db.game_analyses.update_one({"game_id": gid}, {"$unset": {k: "" for k in (
        "decryption_v5_data", "decryption_v5_version", "decryption_v5_generated_at", "review_cards_job",
        "review_cards_built_for", "game_teaching_plan")}})
    return await signed_in(ASHA, f"/game/{gid}")


@app.get("/test/new-game")
async def new_game():
    """A game Asha has just finished: imported now, read in the background."""
    from seed import STUDENTS, add_game
    rows = [g for g in json.loads((HERE / "games.json").read_text(encoding="utf-8")) if g["student"] == "asha"]
    old = await db.games.find_one({"user_id": ASHA, "url": "made-up-game-asha-12"}, {"_id": 0, "game_id": 1})
    if old:
        for c in ("games", "game_analyses", "analysis_queue", "move_observations", "watch_sessions", "watch_queue",
                  "watch_prepared"):
            await db[c].delete_many({"game_id": old["game_id"]})
    gid = await add_game(db, "asha", 12, rows[11], priority=100)
    return await signed_in(ASHA, f"/game/{gid}")


@app.get("/test/lesson")
async def lesson(who: str = ASHA):
    """The idea behind the focus, not met yet."""
    if who not in (ASHA, RAVI):
        who = ASHA
    await db.user_active_focus.update_many({"user_id": who, "status": "active"},
                                           {"$unset": {"teaching.lesson_status": "", "teaching.lesson_done_at": ""}})
    await db.training_solve_attempts.delete_many({"user_id": who})
    return await signed_in(who, "/training?weakness=current")


@app.get("/test/watch")
async def watch():
    """One lesson ready, one the coach has read but not written up yet."""
    await reset_watch()
    return await signed_in(ASHA, "/watch")


# ---- Watch: the lessons are already written (testcopy/watch/*.json). Nothing calls an AI. ----

def lessons():
    return {d["game_id"]: d for d in (json.loads(p.read_text(encoding="utf-8"))
                                      for p in sorted((HERE / "watch").glob("*.json")))}


async def reset_watch():
    c, all_ = conf(), lessons()
    await db.watch_worker.update_one({"_id": "pc"}, {"$set": {
        "last_pass_at": datetime.now(timezone.utc).isoformat(), "every_s": 1}}, upsert=True)
    for gid, doc in all_.items():
        await db.watch_queue.delete_many({"game_id": gid})
        await db.watch_sessions.delete_many({"game_id": gid})
        await db.watch_prepared.delete_many({"game_id": gid})
        if gid == c.get("watch_ready"):
            await db.watch_sessions.insert_one(copy.deepcopy(doc))
            await db.watch_queue.insert_one({"game_id": gid, "user_id": ASHA, "status": "done", "source": "latest",
                                             "created_at": doc["created_at"]})
        else:
            bare = {k: v for k, v in doc.items() if k not in ("status", "cost_usd", "created_at")}
            bare["stops"] = [{k: v for k, v in s.items() if k not in ("script", "status", "packet")} for s in doc["stops"]]
            await db.watch_prepared.insert_one({**copy.deepcopy(bare), "status": "prepared"})
            await db.watch_queue.insert_one({"game_id": gid, "user_id": ASHA, "status": "prepared", "source": "latest",
                                             "created_at": doc["created_at"], "attempts": 0, "ready_stops": len(doc["stops"])})


FIRST_STOP_S, NEXT_STOP_S = 5, 14


async def stand_in_worker():
    """Plays the part of the Watch worker: hands out already-written words, one stop at a time."""
    while True:
        try:
            now = datetime.now(timezone.utc).isoformat()
            await db.watch_worker.update_one({"_id": "pc"}, {"$set": {"last_pass_at": now, "every_s": 1}}, upsert=True)
            row = await db.watch_queue.find_one({"status": "queued"})
            if row:
                asyncio.create_task(write_up(row["game_id"]))
                await db.watch_queue.update_one({"_id": row["_id"]}, {"$set": {"status": "running", "stage": "writing",
                                                                                "stage_at": now, "started_at": now}})
        except Exception:                                          # noqa: BLE001
            log.exception("stand-in watch worker")
        await asyncio.sleep(1)


async def write_up(gid: str):
    doc = lessons().get(gid)
    if not doc:          # only the games with a written lesson can be watched here
        await asyncio.sleep(2)
        await db.watch_queue.update_one({"game_id": gid}, {"$set": {"status": "failed"}})
        return
    await db.watch_queue.update_one({"game_id": gid}, {"$set": {"stops": len(doc["stops"])}})
    for n in range(1, len(doc["stops"]) + 1):
        await asyncio.sleep(FIRST_STOP_S if n == 1 else NEXT_STOP_S)
        if n < len(doc["stops"]):
            await db.watch_prepared.update_one({"game_id": gid}, {"$set": {"written": doc["stops"][:n]}})
    await db.watch_sessions.replace_one({"game_id": gid}, copy.deepcopy(doc), upsert=True)
    await db.watch_prepared.delete_one({"game_id": gid})
    await db.watch_queue.update_one({"game_id": gid}, {"$set": {"status": "done"}})


_lifespan = app.router.lifespan_context


from contextlib import asynccontextmanager                           # noqa: E402


@asynccontextmanager
async def lifespan(a):
    async with _lifespan(a):
        t = asyncio.create_task(stand_in_worker())
        yield
        t.cancel()


app.router.lifespan_context = lifespan


# The browser may talk to this PC only: no usage tracking, no screen recordings, no Lichess.
# (Web fonts are the one thing it may download.)
CSP = ("default-src 'self' data: blob:; script-src 'self' 'unsafe-inline' 'unsafe-eval' blob:; "
       "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
       "font-src 'self' data: https://fonts.gstatic.com; connect-src 'self'; "
       "form-action 'self'; frame-src 'self'")

# ---- the website ---------------------------------------------------------------------------

@app.get("/", response_class=HTMLResponse)
async def start():
    return HTMLResponse((HERE / "start.html").read_text(encoding="utf-8"), headers={"Cache-Control": "no-store"})


@app.get("/{path:path}")
async def site(path: str, request: Request):
    if path.startswith("api/"):
        return JSONResponse({"detail": "Not Found"}, 404)
    f = (BUILD / path).resolve()
    if path and f.is_file() and BUILD in f.parents:
        return FileResponse(f)
    if path.startswith("static/"):
        return JSONResponse({"detail": "Not Found"}, 404)
    return FileResponse(BUILD / "index.html", headers={"Cache-Control": "no-store", "Content-Security-Policy": CSP})
