"""Fill the test copy's own database: two made-up students and their made-up games.

Run from backend/ with the test copy's env. Games go in through the app's own import
(journey_service.import_one_game) and its own analysis queue, so nothing is faked downstream.
"""
import asyncio, json, os, sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, os.getcwd())
assert os.environ.get("MONGO_URL") == "mongodb://127.0.0.1:27117", "only ever the test copy's own database"
from motor.motor_asyncio import AsyncIOMotorClient
from journey_service import import_one_game

HERE = Path(__file__).resolve().parent
STUDENTS = {"asha": ("test_asha", "Asha (made up)", "AshaPlays", 1010),
            "ravi": ("test_ravi", "Ravi (made up)", "RaviPlays", 1890)}
HELD = {("asha", 12)}        # not imported here: the start page's "a new game arrives" button uses it


def platform_game(i, g, name):
    side = {"white": ("white", "black"), "black": ("black", "white")}[g["color"]]
    res = {"1-0": ("win", "resigned"), "0-1": ("resigned", "win"), "1/2-1/2": ("agreed", "agreed")}[g["result"]]
    if g["how"] == "checkmate":
        res = tuple("checkmated" if r == "resigned" else r for r in res)
    names = (name, g["opponent"]) if side[0] == "white" else (g["opponent"], name)
    return {"url": "made-up-game-%s-%d" % (g["student"], i), "pgn": g["pgn"], "time_class": "rapid", "rules": "chess",
            "time_control": "900+10",
            "white": {"username": names[0], "rating": g["white_elo"], "result": res[0]},
            "black": {"username": names[1], "rating": g["black_elo"], "result": res[1]}}


async def add_game(db, key, i, g, priority=10):
    uid, _, name, _ = STUDENTS[key]
    doc = await import_one_game(db, uid, platform_game(i, g, name), "chess.com", name)
    if not doc:
        return None
    await db.analysis_queue.insert_one({
        "game_id": doc["game_id"], "user_id": uid, "pgn": doc["pgn"], "user_color": doc["user_color"],
        "status": "pending", "priority": priority, "queued_at": datetime.now(timezone.utc).isoformat(),
        "auto_synced": True})
    return doc["game_id"]


async def main():
    db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    now = datetime.now(timezone.utc).isoformat()
    for key, (uid, shown, name, rating) in STUDENTS.items():
        await db.users.update_one({"user_id": uid}, {"$setOnInsert": {
            "user_id": uid, "email": "%s@test.invalid" % key, "name": shown, "rating": rating, "role": "user",
            "created_at": now, "onboarding_completed": True, "onboarding_completed_at": now,
            "player_motivation": "improve", "analytics_excluded": True}}, upsert=True)
    counts = {}
    for g in json.loads((HERE / "games.json").read_text(encoding="utf-8")):
        i = counts[g["student"]] = counts.get(g["student"], 0) + 1
        if (g["student"], i) in HELD:
            continue
        print(g["student"], i, await add_game(db, g["student"], i, g))


if __name__ == "__main__":
    asyncio.run(main())
