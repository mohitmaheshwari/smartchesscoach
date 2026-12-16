"""Before/after check for a controlled move_observations rebuild. READ-ONLY.

Counts, per listed student, the fields the Milestone 1 deriver fixes move
(16 Dec): free-piece chances, threats answered/ignored, best move in a sharp
moment, the coachable flag, and how many rows the running deriver made.

    # before the rebuild
    python scripts/move_observation_rebuild_check.py --user-ids-file pilot.txt --out before.json
    # after
    python scripts/move_observation_rebuild_check.py --user-ids-file pilot.txt --out after.json
    # compare
    python scripts/move_observation_rebuild_check.py --compare before.json after.json

Prints user_ids only, never names. Writes nothing to MongoDB.
"""
import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

KEYS = (
    "rows", "games", "rows_current_identity",
    "free_material_chances", "free_material_taken",
    "fork_chances", "fork_taken",
    "threat_made", "threat_answered", "threat_ignored",
    "best_in_critical", "coachable_should", "coachable_true",
    "enum_takeaways",
)
_ERRORS = {"inaccuracy", "mistake", "blunder"}
PROJECTION = {
    "_id": 0, "user_id": 1, "game_id": 1, "tactic_opportunity": 1,
    "responded_to_threat": 1, "ignored_opponent_threat": 1,
    "found_best_in_critical": 1, "execution_quality": 1, "cp_loss": 1,
    "opponent_previous.created_threat": 1, "coaching_takeaway": 1,
    "deriver_identity.manifest_sha256": 1,
}


def count_rows(rows, current_sha):
    """Pure: the per-student counts for one student's rows."""
    c = Counter()
    games = set()
    for o in rows:
        c["rows"] += 1
        games.add(o.get("game_id"))
        c["rows_current_identity"] += (
            ((o.get("deriver_identity") or {}).get("manifest_sha256")) == current_sha
        )
        opp = o.get("tactic_opportunity") or {}
        for motif in ("free_material", "fork"):
            v = opp.get(motif) or {}
            c[f"{motif}_chances"] += bool(v.get("eligible"))
            c[f"{motif}_taken"] += bool(v.get("eligible")) and not v.get("fires")
        for v in opp.values():
            if not isinstance(v, dict):
                continue
            if (
                v.get("fires")
                and str(o.get("execution_quality") or "").lower() in _ERRORS
                and float(o.get("cp_loss") or 0) >= 100
            ):
                c["coachable_should"] += 1
                c["coachable_true"] += v.get("coachable") is True
        c["threat_made"] += bool((o.get("opponent_previous") or {}).get("created_threat"))
        c["threat_answered"] += bool(o.get("responded_to_threat"))
        c["threat_ignored"] += bool(o.get("ignored_opponent_threat"))
        c["best_in_critical"] += bool(o.get("found_best_in_critical"))
        c["enum_takeaways"] += "MoveClassification" in str(o.get("coaching_takeaway") or "")
    c["games"] = len(games)
    return {k: int(c.get(k, 0)) for k in KEYS}


def snapshot(user_ids):
    from pymongo import MongoClient
    from services.move_observation_deriver import current_deriver_identity

    sha = current_deriver_identity()["manifest_sha256"]
    client = MongoClient(os.environ["MONGO_URL"])
    db = client[os.environ.get("DB_NAME", "chess_coach")]
    out = {"deriver_manifest_sha256": sha, "users": {}}
    for uid in user_ids:
        rows = db.move_observations.find({"user_id": uid}, PROJECTION)
        out["users"][uid] = count_rows(rows, sha)
    total = Counter()
    for counts in out["users"].values():
        total.update(counts)
    out["ALL"] = {k: int(total.get(k, 0)) for k in KEYS}
    client.close()
    return out


def compare(before, after):
    lines = ["field\tbefore\tafter"]
    for k in KEYS:
        lines.append(f"{k}\t{before['ALL'].get(k, 0)}\t{after['ALL'].get(k, 0)}")
    problems = []
    for uid, b in before["users"].items():
        a = after["users"].get(uid) or {}
        if a.get("rows", 0) != b.get("rows", 0):
            problems.append(f"{uid}: rows {b.get('rows')} -> {a.get('rows')}")
        if a.get("rows_current_identity", 0) != a.get("rows", 0):
            problems.append(
                f"{uid}: {a.get('rows', 0) - a.get('rows_current_identity', 0)} rows still from an older deriver"
            )
        if a.get("enum_takeaways", 0):
            problems.append(f"{uid}: {a['enum_takeaways']} takeaways still carry the enum label")
    return "\n".join(lines), problems


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--user-ids-file")
    p.add_argument("--out")
    p.add_argument("--compare", nargs=2, metavar=("BEFORE", "AFTER"))
    args = p.parse_args()
    if args.compare:
        before, after = (json.loads(Path(x).read_text(encoding="utf-8")) for x in args.compare)
        table, problems = compare(before, after)
        print(table)
        print("\nproblems:" if problems else "\nproblems: none")
        for line in problems:
            print("  " + line)
        sys.exit(1 if problems else 0)
    if not (args.user_ids_file and args.out):
        p.error("give --user-ids-file and --out, or --compare BEFORE AFTER")
    from scripts.backfill_move_observations import read_user_ids

    ids = read_user_ids(args.user_ids_file)
    if not ids:
        p.error("--user-ids-file holds no user_ids")
    snap = snapshot(ids)
    Path(args.out).write_text(json.dumps(snap, indent=1, sort_keys=True) + "\n", encoding="utf-8")
    print("\t".join(KEYS))
    print("\t".join(str(snap["ALL"][k]) for k in KEYS))


if __name__ == "__main__":
    main()
