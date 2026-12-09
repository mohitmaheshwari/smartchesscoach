"""Rebuild the stored coach files that still hold a withdrawn coaching rule.

Why
---
On 2026-12-09 the rule "Every move, count his pieces near your king. Two or
more: deal with them first." was withdrawn as chess-incorrect: the number of
enemy pieces standing near a king does not say whether the king is threatened.
`services.coach_plan_service.RULES["king_attack"]` now leads with the thing a
player can actually look for -- a check or a capture coming at the king -- and
`services.session_goal_service._FOCUS_GOALS["king_safety"]` matches it.

But the sentence had already been written INTO `player_coach_files`, and that
is what `services.coaching_objective` reads. Measured the same day against
production: 24 of 83 stored files still carried it.
`services.coaching_objective` suppresses it in code so it cannot reach a
student, but suppression leaves those students with no objective at all. This
script is the durable fix: rebuild the file so the corrected sentence is
stored.

Safe by default
---------------
Dry run unless `--apply` is passed. A dry run performs NO writes: it reports
which files carry the withdrawn sentence and what the rebuilt rule would say,
so the change can be read before it happens.

Usage
-----
  # 1. See what is affected and what the rebuild would produce. No writes.
  python scripts/rebuild_coach_files_with_corrected_rule.py --dry-run

  # 2. One student first, to read a real result end to end.
  python scripts/rebuild_coach_files_with_corrected_rule.py \
      --apply --user user_0695e1b4ab12

  # 3. The rest.
  python scripts/rebuild_coach_files_with_corrected_rule.py --apply

  # 4. Confirm nothing stored still holds it. Exits non-zero if any remain.
  python scripts/rebuild_coach_files_with_corrected_rule.py --verify

`--limit N` caps how many are touched, for a cautious first batch.

Note on scope: rebuilding a coach file regenerates the whole document from the
student's games, not only the habit rule. That is the point -- it is the same
builder the product uses (`services.player_coach_file.build_and_store`) and no
field is hand-edited here.
"""
import argparse
import asyncio
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# The one sentence this script exists for. Kept identical to
# services.coaching_objective._REJECTED_RULE_RX so the two cannot disagree
# about what is being removed.
from services.coaching_objective import _REJECTED_RULE_RX  # noqa: E402

COLLECTION = "player_coach_files"


def _mongo():
    from motor.motor_asyncio import AsyncIOMotorClient
    url = os.environ.get("MONGO_URL")
    if not url:
        raise SystemExit("MONGO_URL is not set")
    cli = AsyncIOMotorClient(url)
    return cli[os.environ.get("DB_NAME", "chess_coach")]


async def _affected(db, limit=None, only_user=None):
    """Stored files whose habit rule is the withdrawn sentence."""
    query = {"user_id": only_user} if only_user else {}
    out = []
    async for doc in db[COLLECTION].find(
            query, {"_id": 0, "user_id": 1, "habit": 1}):
        rule = ((doc.get("habit") or {}).get("rule") or "")
        if _REJECTED_RULE_RX.search(rule):
            out.append((doc["user_id"], rule))
            if limit and len(out) >= limit:
                break
    return out


async def cmd_dry_run(db, limit, only_user):
    from services.player_coach_file import build_file  # noqa: F401
    from services import coach_plan_service as cp

    affected = await _affected(db, limit, only_user)
    print("stored coach files carrying the withdrawn rule: %d" % len(affected))
    print("")
    print("what the corrected rule source says now, by pattern:")
    for pattern in ("king_attack",):
        options = cp.rule_options("king_safety", pattern)
        print("  %-14s -> %s" % (pattern, options[0]["text"]))
    print("")
    print("files that would be rebuilt:")
    for user_id, rule in affected:
        print("  %-22s currently: %s" % (user_id, rule[:64]))
    print("")
    print("NO WRITES PERFORMED. Re-run with --apply to rebuild these.")
    return 0


async def cmd_apply(db, limit, only_user):
    from services.player_coach_file import build_and_store

    affected = await _affected(db, limit, only_user)
    if not affected:
        print("nothing to do: no stored file carries the withdrawn rule")
        return 0

    print("rebuilding %d coach file(s)" % len(affected))
    failed = 0
    for user_id, old_rule in affected:
        try:
            await build_and_store(db, user_id)
        except Exception as exc:                               # noqa: BLE001
            failed += 1
            print("  FAILED %-22s %s: %s"
                  % (user_id, type(exc).__name__, str(exc)[:90]))
            continue
        doc = await db[COLLECTION].find_one(
            {"user_id": user_id}, {"_id": 0, "habit": 1})
        new_rule = ((doc or {}).get("habit") or {}).get("rule") or ""
        still_bad = bool(_REJECTED_RULE_RX.search(new_rule))
        print("  %-22s %s" % (user_id, "STILL CARRIES IT" if still_bad
                              else "ok -> %s" % (new_rule[:58] or "(no habit)")))
        if still_bad:
            failed += 1

    print("")
    print("rebuilt %d, problems %d" % (len(affected) - failed, failed))
    return 1 if failed else 0


async def cmd_verify(db):
    remaining = await _affected(db)
    total = await db[COLLECTION].count_documents({})
    print("stored coach files: %d" % total)
    print("still carrying the withdrawn rule: %d" % len(remaining))
    for user_id, rule in remaining[:20]:
        print("  %-22s %s" % (user_id, rule[:64]))
    if remaining:
        print("")
        print("FAIL: the withdrawn sentence is still stored for %d student(s)"
              % len(remaining))
        return 1
    print("OK: no stored coach file holds the withdrawn sentence")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true",
                      help="report only, no writes (the default)")
    mode.add_argument("--apply", action="store_true",
                      help="actually rebuild the affected coach files")
    mode.add_argument("--verify", action="store_true",
                      help="exit non-zero if any stored file still holds it")
    parser.add_argument("--limit", type=int, default=None,
                        help="cap how many files are touched")
    parser.add_argument("--user", default=None,
                        help="restrict to one user_id")
    args = parser.parse_args()

    db = _mongo()
    if args.verify:
        code = asyncio.run(cmd_verify(db))
    elif args.apply:
        code = asyncio.run(cmd_apply(db, args.limit, args.user))
    else:
        code = asyncio.run(cmd_dry_run(db, args.limit, args.user))
    raise SystemExit(code)


if __name__ == "__main__":
    main()
