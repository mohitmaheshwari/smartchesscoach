"""Load coach-pass objectives (Step 9C, scope item 5a) into a LOCAL database.

Every objective goes through coaching_objective.write_objective, the one
writer, so it gets the same checks an AI proposal gets: vocabulary, chess
claims on the board, no score in the words, "seen" only with a game move.

Input: a JSON file kept on this PC, never in git (it holds student ids):
  {"students": {"<user_id>": [
      {"topic_key": "lesson:theme:fork", "strand": "learn", "status": "suspected",
       "kind": "does_not_know", "words": {"title": "...", "why": "...", "what_to_do": "..."},
       "evidence": [{"kind": "game_move", "id": "<game_id>:<ply>"}],
       "investigate": [{"ref": {"kind": "puzzle", "id": "..."}, "if_right": "drop", "if_wrong": "confirm"}],
       "decide": {"confirm_at": 2, "drop_at": 2},
       "claims": [{"type": "legal", "fen": "...", "move": "Nd5"}]}, ...]}}

Default is a dry run: every objective is checked, nothing is written.
--write needs --mongo-url and --db given on the command line (never read from
the environment, so a production login in .env can never be picked up), and
the URL must be a local throwaway: localhost only, and never 27018 (reserved)
or 27027 (the shared cohort copy other windows read).

  python scripts/load_coach_pass_objectives.py objectives.json
  python scripts/load_coach_pass_objectives.py objectives.json --write \
      --mongo-url mongodb://127.0.0.1:27031 --db cohort_9c
"""
import argparse
import asyncio
import json
import sys
from pathlib import Path
from urllib.parse import urlparse

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import coaching_objective as co  # noqa: E402

FORBIDDEN_PORTS = (27018, 27027)
LOCAL_HOSTS = ("127.0.0.1", "localhost")
FIELDS = ("strand", "status", "kind", "words", "evidence", "investigate", "decide", "claims", "teach")


def safe_target(url: str) -> None:
    """Raise SystemExit unless the URL is a local throwaway."""
    u = urlparse(url)
    if u.scheme != "mongodb" or u.hostname not in LOCAL_HOSTS:
        raise SystemExit(f"refused: {u.hostname!r} is not this PC")
    if u.username or u.password:
        raise SystemExit("refused: a URL with a login is not a throwaway copy")
    if (u.port or 27017) in FORBIDDEN_PORTS:
        raise SystemExit(f"refused: port {u.port} is not to be written here")


def items(data):
    for user_id, objs in (data.get("students") or {}).items():
        for obj in objs:
            yield str(user_id), obj


def _args(obj):
    kw = {k: obj[k] for k in FIELDS if k in obj}
    kw["proposed_by"] = "coach_pass"
    if obj.get("coach_lead"):
        kw["lead"] = True
    return kw


async def main(argv=None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("input")
    p.add_argument("--write", action="store_true")
    p.add_argument("--mongo-url")
    p.add_argument("--db")
    a = p.parse_args(argv)
    data = json.loads(Path(a.input).read_text(encoding="utf-8"))

    refused = 0
    checked = 0
    for user_id, obj in items(data):
        try:
            co.check_objective(obj.get("topic_key"), **_args(obj))
            checked += 1
        except co.ObjectiveRefused as exc:
            refused += 1
            print(f"REFUSED {user_id} {obj.get('topic_key')}: {exc}")
    print(f"checked {checked}, refused {refused}")
    if not a.write:
        print("dry run: nothing written")
        return 1 if refused else 0
    if refused:
        print("not written: fix the refused objectives first")
        return 1
    if not a.mongo_url or not a.db:
        raise SystemExit("--write needs --mongo-url and --db")
    safe_target(a.mongo_url)

    from motor.motor_asyncio import AsyncIOMotorClient
    db = AsyncIOMotorClient(a.mongo_url, serverSelectionTimeoutMS=5000)[a.db]
    written = 0
    for user_id, obj in items(data):
        await co.write_objective(db, user_id, obj["topic_key"], **_args(obj))
        written += 1
    print(f"written {written}")
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
