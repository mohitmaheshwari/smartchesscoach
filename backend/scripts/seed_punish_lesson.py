"""Seed Lesson 1 "Punish their mistake" into a LOCAL database, for a proof stack.

Local only: refuses any Mongo URL that is not 127.0.0.1 / localhost. Writes the
lesson on the student's coach-memory topic through services.ai_lessons.save_lesson
(the same path the AI-lesson builder uses), and, when asked, copies the games the
lesson points at (games + game_analyses) from a local source database under the
target user. Nothing reaches a student before the reviewer approves the lesson
(MILESTONE_1 Step 6c).

The lesson file is FOUNDATION\\m6\\scripts\\punish_lesson_seed_<S>.json (punish_pack.py).

Run:
  python scripts/seed_punish_lesson.py --mongo mongodb://127.0.0.1:27317 --db local_proof \\
      --user <user id> --lesson <seed json> [--copy-from mongodb://127.0.0.1:27027/cohort]
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from urllib.parse import urlparse

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

LOCAL_HOSTS = {"127.0.0.1", "localhost"}


def local_only(url: str) -> str:
    hosts = (urlparse(url).netloc.rsplit("@", 1)[-1]).split(",")
    if not hosts or any(h.split(":")[0] not in LOCAL_HOSTS for h in hosts):
        raise SystemExit("refused: this script writes to a local database only")
    return url


def game_ids(lesson: dict) -> list:
    return sorted({(s.get("delivery") or {}).get("game_id") for s in lesson.get("steps") or []} - {None})


async def main(args) -> None:
    from motor.motor_asyncio import AsyncIOMotorClient
    from services import ai_lessons

    lesson = json.load(open(args.lesson, encoding="utf-8"))
    db = AsyncIOMotorClient(local_only(args.mongo))[args.db]
    if args.copy_from:
        src_url = local_only(args.copy_from)
        src_db = AsyncIOMotorClient(src_url)[urlparse(src_url).path.strip("/") or "cohort"]
        for gid in game_ids(lesson):
            for coll in ("games", "game_analyses"):
                doc = await src_db[coll].find_one({"game_id": gid}, {"_id": 0})
                if doc is None:
                    raise SystemExit(f"{coll} {gid} not in the source database")
                doc["user_id"] = args.user
                await db[coll].replace_one({"game_id": gid}, doc, upsert=True)
    doc = await ai_lessons.save_lesson(db, args.user, lesson)
    print("seeded", doc["lesson_id"] if doc else None, "steps", len((doc or {}).get("steps") or []),
          "games", len(game_ids(lesson)))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--mongo", required=True)
    p.add_argument("--db", required=True)
    p.add_argument("--user", required=True)
    p.add_argument("--lesson", required=True)
    p.add_argument("--copy-from")
    asyncio.run(main(p.parse_args()))
