"""Before and after Mohit's rule "a slip is not a weakness" (2026-12-10).

Prints, for each student with an active focus, what he is working on now and
what the new rule would give him. With --apply it re-picks ONLY the students
whose current focus is a slip; everyone else keeps theirs.

    python scripts/repick_slip_focuses.py --limit 12     # report, writes nothing
    python scripts/repick_slip_focuses.py --apply        # re-pick the slips
    python scripts/repick_slip_focuses.py --undo         # put them back

Students are shown by a short code, never by name. Every query goes by one
student's id; game analyses are never read here.
"""
import argparse
import asyncio
import hashlib
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from motor.motor_asyncio import AsyncIOMotorClient  # noqa: E402

from services import focus_choice, principle_library  # noqa: E402
from services.focus_bridge import ACTIVE_WEAKNESS_FILTER  # noqa: E402
from services.primary_weakness_picker import (  # noqa: E402
    COLLECTION, assign_focus, pick_next_focus)

RESOLUTION = "a_slip_not_a_weakness"


def code(user_id: str) -> str:
    return hashlib.sha256(user_id.encode()).hexdigest()[:6]


async def report(db, limit: int, only: str, apply: bool) -> None:
    query = dict(ACTIVE_WEAKNESS_FILTER)
    if only:
        query["user_id"] = only
    rows = await db[COLLECTION].find(query).sort("started_at", -1).to_list(length=limit or None)
    seen = Counter()
    for focus in rows:
        uid, topic = focus["user_id"], focus.get("topic_key")
        if (focus.get("teaching") or {}).get("kind") == principle_library.NEXT_IDEA:
            seen["already on a next idea"] += 1
            continue
        picked = await pick_next_focus(db, uid, ignore_active=True)
        rating = (picked or {}).get("rating_used") or focus.get("rating_used")
        level = principle_library.level_of(rating)
        check = await focus_choice.check(db, uid, topic, level)
        slip = check["verdict"] == focus_choice.SLIP
        seen[check["verdict"]] += 1
        line = "%s  %-14s now=%-16s in %s of last %s games -> %s (%s)" % (
            code(uid), level, topic, check.get("games_with_it", "?"),
            check.get("games_seen", "?"), check["verdict"], check["because"])
        if slip:
            new = (picked or {}).get("teaching") or {}
            idea = principle_library.principle(new.get("principle_id")) or {}
            line += "\n        new=%s  %s: %s" % (
                (picked or {}).get("topic"), new.get("kind"), idea.get("say"))
        print(line)
        if slip and picked and apply:
            await db[COLLECTION].update_one({"_id": focus["_id"]}, {"$set": {
                "status": "completed", "resolution": RESOLUTION,
                "closed_at": datetime.now(timezone.utc).isoformat()}})
            try:
                made = await assign_focus(db, uid)
            except Exception as exc:                           # noqa: BLE001
                made = None
                print("        could not pick: %s" % str(exc)[:120])
            if not made:
                # Never leave a student with nothing to work on.
                await db[COLLECTION].update_one({"_id": focus["_id"]}, {
                    "$set": {"status": "active"},
                    "$unset": {"resolution": "", "closed_at": ""}})
                seen["put back"] += 1
            else:
                seen["re-picked"] += 1
    print("\n%s  %s" % (len(rows), dict(seen)))
    print("written" if apply else "report only, nothing written")


async def undo(db, apply_to: str) -> None:
    query = {"resolution": RESOLUTION, "status": "completed"}
    if apply_to:
        query["user_id"] = apply_to
    n = 0
    async for old in db[COLLECTION].find(query):
        await db[COLLECTION].update_many(
            {"user_id": old["user_id"], **ACTIVE_WEAKNESS_FILTER},
            {"$set": {"status": "superseded", "resolution": RESOLUTION + "_undone"}})
        await db[COLLECTION].update_one({"_id": old["_id"]}, {
            "$set": {"status": "active"}, "$unset": {"resolution": "", "closed_at": ""}})
        n += 1
    print("put back %d" % n)


async def main(args) -> None:
    client = AsyncIOMotorClient(os.environ["MONGO_URL"])
    db = client[os.environ.get("DB_NAME", "chess_coach")]
    if args.undo:
        await undo(db, args.user_id)
    else:
        await report(db, args.limit, args.user_id, args.apply)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--undo", action="store_true")
    parser.add_argument("--user-id", default="")
    parser.add_argument("--limit", type=int, default=0)
    asyncio.run(main(parser.parse_args()))
