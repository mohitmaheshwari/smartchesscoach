"""Clear the leaked `_user_is_mated` flag from sessions that never ended in mate.

WHY THIS EXISTS
---------------
`apply_game_over_to_update` used to return early when a game was not over,
skipping the pop at the end of the function, so the caller's answer to "who was
mated" was written to Mongo with the move. Every coach move sets that answer,
so every ordinary coach move leaked it. Fixed in the code; this clears what is
already stored.

Measured on prod 2026-12-27: 31 of 568 coach_sessions carried the field, 9 of
them still `status: active`, one at the position after 1.e4. It is never stored
false. Session a24cec4b carried it on a live game whose board was not even
check.

WHAT IT TOUCHES
---------------
Only sessions where the stored flag does NOT describe a real finish. A session
is left alone when its own recorded ending agrees with the flag -- that is,
`termination_reason == "checkmate"` and `result` is set. Everything else gets
the field `$unset`; nothing else about the document is changed, and no field is
ever written, only removed.

The flag is an input to one helper and is read nowhere else (grepped across
backend/ and frontend/src on 2026-12-27: two writers, this script and tests),
so removing it cannot change what any page shows.

SAFETY
------
DRY RUN BY DEFAULT. It prints what it would do and exits. Writing needs
--apply, and a prod write needs Mohit's OK -- do not pass --apply without it.

    python scripts/clear_leaked_mate_flag.py              # dry run, default
    python scripts/clear_leaked_mate_flag.py --apply      # needs Mohit's OK

MONGO_URL is read from the environment at call time. It is never printed.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys

from motor.motor_asyncio import AsyncIOMotorClient

FLAG = "_user_is_mated"
DB_NAME = os.environ.get("DB_NAME", "chess_coach")


def _really_ended_in_mate(session: dict) -> bool:
    """Did this game actually finish in a checkmate, by its own record?

    Deliberately strict: BOTH the reason and a result must be there. A session
    that merely says `status: completed` is not evidence of a mate -- it could
    have been a resignation, a draw or an abandonment.
    """
    return (
        session.get("termination_reason") == "checkmate"
        and bool(session.get("result"))
    )


async def main(apply: bool) -> int:
    url = os.environ.get("MONGO_URL")
    if not url:
        print("MONGO_URL is not set; refusing to guess a database.", file=sys.stderr)
        return 2

    client = AsyncIOMotorClient(url, serverSelectionTimeoutMS=8000)
    db = client[DB_NAME]

    carriers = await db.coach_sessions.find(
        {FLAG: {"$exists": True}},
        {"_id": 0, "session_id": 1, "status": 1, "result": 1,
         "termination_reason": 1, FLAG: 1},
    ).to_list(length=None)

    keep, clear = [], []
    for s in carriers:
        (keep if _really_ended_in_mate(s) else clear).append(s)

    print(f"database: {DB_NAME}")
    print(f"sessions carrying {FLAG}: {len(carriers)}")
    print(f"  leave alone (really ended in mate): {len(keep)}")
    print(f"  clear the field                   : {len(clear)}")
    print()
    for s in clear:
        print("  clear  %s  status=%-10s result=%-6s reason=%r" % (
            str(s.get("session_id"))[:8],
            s.get("status"),
            s.get("result"),
            s.get("termination_reason"),
        ))

    if not apply:
        print()
        print("DRY RUN. Nothing was written. Pass --apply to write, and only")
        print("with Mohit's OK -- this is a production write.")
        return 0

    if not clear:
        print("\nNothing to clear.")
        return 0

    ids = [s["session_id"] for s in clear if s.get("session_id")]
    result = await db.coach_sessions.update_many(
        {"session_id": {"$in": ids}}, {"$unset": {FLAG: ""}}
    )
    print(f"\nmodified {result.modified_count} of {len(ids)} sessions")

    left = await db.coach_sessions.count_documents({FLAG: {"$exists": True}})
    print(f"still carrying the field (should equal the kept count, {len(keep)}): {left}")
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--apply",
        action="store_true",
        help="actually remove the field (production write; needs Mohit's OK)",
    )
    raise SystemExit(asyncio.run(main(ap.parse_args().apply)))
