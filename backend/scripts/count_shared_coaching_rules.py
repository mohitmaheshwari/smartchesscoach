"""How many live shared coaching rules came from people who are not admins?

A shared rule changes what every student is told. Until 9 Dec 2026 a student's
"this is wrong" note could make one go live with nobody looking at it. This
counts what that left behind. It only reads: it prints counts, never names.

Run inside the backend container:
    python scripts/count_shared_coaching_rules.py
"""
import asyncio
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from routes.admin import _is_admin_email
from services.pattern_learning.learning_db import LIVE_CORRECTION

# collection, which rows are live, where the note it came from is stored
SHARED = [
    # Every row is matched, whatever its status (cognitive_gap_service).
    ("smart_patterns", {}, "pattern_feedback"),
    ("learned_rules", {"status": "active"}, "pattern_feedback"),
    ("verified_corrections", LIVE_CORRECTION, "pattern_feedback"),
    ("tag_correction_patterns", {"status": "active"}, "tag_feedback"),
    # Stored, but no live code reads it.
    ("concrete_patterns", {}, "pattern_feedback"),
]


async def count_live_rules(db) -> dict:
    result = {}
    for name, live, feedback in SHARED:
        rows = await db[name].find(
            live, {"_id": 0, "source_feedback_id": 1, "status_reason": 1}
        ).to_list(length=None)
        notes = await db[feedback].find(
            {"feedback_id": {"$in": [r.get("source_feedback_id") for r in rows]}},
            {"_id": 0, "feedback_id": 1, "user_id": 1},
        ).to_list(length=None)
        author = {n["feedback_id"]: n.get("user_id") for n in notes}
        users = await db.users.find(
            {"user_id": {"$in": list(set(author.values()))}},
            {"_id": 0, "user_id": 1, "role": 1, "email": 1},
        ).to_list(length=None)
        # The same test as routes.admin.require_admin.
        admins = {
            u["user_id"] for u in users
            if u.get("role") in ("admin", "super_admin") and _is_admin_email(u.get("email"))
        }
        counts = {"live": len(rows), "from_admin": 0, "from_non_admin": 0,
                  "author_unknown": 0, "approved_by_nobody": 0}
        for row in rows:
            who = author.get(row.get("source_feedback_id"))
            key = ("author_unknown" if not who
                   else "from_admin" if who in admins else "from_non_admin")
            counts[key] += 1
            counts["approved_by_nobody"] += row.get("status_reason") == "Approved by auto"
        result[name] = counts
    return result


async def main():
    from motor.motor_asyncio import AsyncIOMotorClient

    db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ["DB_NAME"]]
    for name, counts in (await count_live_rules(db)).items():
        print(name + "  " + "  ".join(f"{k}={v}" for k, v in counts.items()))


if __name__ == "__main__":
    asyncio.run(main())
