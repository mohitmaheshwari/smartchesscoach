"""Write the rook-endings suspicion (Step 9D) for named students into a LOCAL
database, through coaching_objective.write_objective, the one writer.

The suspicion is the coach's (9B, S11: rook endings lost on a short clock).
The page /lessons/rook-endings-check opens only for a student who has it.

    python scripts/load_rook_endings_suspicion.py <user_id> [<user_id> ...]
    python scripts/load_rook_endings_suspicion.py <user_id> --write \
        --mongo-url mongodb://127.0.0.1:27418 --db local_proof_m8

Default is a dry run: the objective is checked, nothing is written. --write
takes the same local-only guard as load_coach_pass_objectives (localhost, no
login, never 27018 or 27027); the URL is never read from the environment.
"""
import argparse
import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.load_coach_pass_objectives import safe_target  # noqa: E402
from services import coaching_objective as co  # noqa: E402
from services import rook_ending_check as rec  # noqa: E402


async def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("user_ids", nargs="+")
    p.add_argument("--write", action="store_true")
    p.add_argument("--mongo-url")
    p.add_argument("--db")
    a = p.parse_args(argv)
    co.check_objective(rec.TOPIC_KEY, proposed_by="coach_pass", **rec.suspicion_spec())
    print("checked: the objective passes write_objective's checks")
    if not a.write:
        print("dry run: nothing written")
        return 0
    if not a.mongo_url or not a.db:
        raise SystemExit("--write needs --mongo-url and --db")
    safe_target(a.mongo_url)
    from motor.motor_asyncio import AsyncIOMotorClient

    db = AsyncIOMotorClient(a.mongo_url, serverSelectionTimeoutMS=5000)[a.db]
    for uid in a.user_ids:
        ev = await rec.evidence_moves(db, uid)
        got = await co.write_objective(db, uid, rec.TOPIC_KEY, proposed_by="coach_pass", **rec.suspicion_spec(ev))
        print(uid, got.get("status"), got.get("strand"), got.get("kind"), "evidence", len(ev),
              "items", len(got.get("investigate") or []))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
