"""Bring every readable student's coach file up to the current schema.

Why this exists
---------------
`/api/home/coach-file` returns `{"enabled": True, "state": "building"}` whenever
the stored file's `schema_version` is not the one the code wants, and kicks off a
background rebuild (`routes/home.py:443-457`). That is correct behaviour for one
stale account and the wrong first impression for a cohort: measured against
production on 2026-12-09, of the 83 accounts with at least one analysed game,
36 were on v9 and **47 were stale** (15 on v8, 32 on v5). Opening
`BETWEEN_GAMES_USERS` to "*" without warming them first would show 47 of 83
students a loading state on their first visit to /learn.

So this runs before the flag opens, not after.

What eligible means
-------------------
At least one analysed game. `build_and_store` has no minimum and will happily
write a current-version document for an account with nothing to read, so the
gate has to be here rather than there: a file built from zero games is a
current-version EMPTY page, which is worse than the honest "building" state.

Measured 2026-12-09: 63 of 146 accounts have no analysed game at all. They are
reported and skipped, and `--verify` does not wait on them -- a verify that can
never pass is not a gate, it is a permanently red light nobody reads.

Safe to re-run: an account already on the current version is never rebuilt, so
a second run of `--apply` does nothing and `--limit` can walk the cohort in
batches.

Usage
-----
    python scripts/warm_coach_files_before_opening_learn.py --dry-run
    python scripts/warm_coach_files_before_opening_learn.py --apply --limit 10
    python scripts/warm_coach_files_before_opening_learn.py --verify

On the production host this is expected to run under `nice -n 19`, in batches,
with the box's load checked first: two OOM kills happened on 2026-12-09 while a
build and the analysis workers overlapped, and `build_and_store` reads games and
analyses per account.

This script hand-edits nothing. Every file is produced by the same builder the
product uses, `services.player_coach_file.build_and_store`, so a file it writes
is identical to one a page visit would have written.
"""
from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import player_coach_file as pcf  # noqa: E402

COLLECTION = pcf.COLLECTION


def _mongo():
    from motor.motor_asyncio import AsyncIOMotorClient
    url = os.environ.get("MONGO_URL")
    if not url:
        raise SystemExit("MONGO_URL is not set")
    cli = AsyncIOMotorClient(url)
    return cli[os.environ.get("DB_NAME", "chess_coach")]


async def _population(db, only_user=None):
    """Who is eligible, and what state their file is in.

    Returns (stale, missing, current, no_games). Eligibility is "has at least
    one analysed game", read from `games` rather than from any stored count, so
    the script cannot inherit a stale denominator.
    """
    accounts = set()
    async for u in db.users.find({}, {"_id": 0, "user_id": 1}):
        if u.get("user_id"):
            accounts.add(u["user_id"])
    if only_user:
        accounts &= {only_user}

    readable = set(await db.games.distinct("user_id", {"is_analyzed": True}))
    eligible = accounts & readable
    no_games = accounts - readable

    versions = {}
    async for d in db[COLLECTION].find(
            {}, {"_id": 0, "user_id": 1, "schema_version": 1}):
        versions[d["user_id"]] = d.get("schema_version")

    current = {u for u in eligible if versions.get(u) == pcf.SCHEMA_VERSION}
    stale = {u for u in eligible
             if u in versions and versions[u] != pcf.SCHEMA_VERSION}
    missing = eligible - set(versions)
    return (sorted(stale), sorted(missing), sorted(current), sorted(no_games),
            versions)


def _report(stale, missing, current, no_games, versions):
    from collections import Counter
    print("schema version the code wants: v%s" % pcf.SCHEMA_VERSION)
    print("")
    print("eligible (>=1 analysed game): %d"
          % (len(stale) + len(missing) + len(current)))
    print("  already current:            %d" % len(current))
    print("  stale, would be rebuilt:    %d" % len(stale))
    print("  no file, would be built:    %d" % len(missing))
    print("")
    print("not eligible, SKIPPED and not waited on by --verify:")
    print("  accounts with 0 analysed games: %d" % len(no_games))
    if stale:
        spread = Counter(versions.get(u) for u in stale)
        print("")
        print("stale versions: %s" % dict(spread))


async def cmd_dry_run(db, limit, only_user):
    stale, missing, current, no_games, versions = await _population(db, only_user)
    _report(stale, missing, current, no_games, versions)
    todo = (stale + missing)[:limit] if limit else (stale + missing)
    print("")
    print("would build %d file(s)%s:"
          % (len(todo), " (--limit %d applied)" % limit if limit else ""))
    for user_id in todo:
        print("  %-22s currently: %s"
              % (user_id, "v%s" % versions[user_id]
                 if user_id in versions else "no file"))
    print("")
    print("NO WRITES PERFORMED. Re-run with --apply to build these.")
    return 0


async def cmd_apply(db, limit, only_user):
    from services.player_coach_file import build_and_store

    stale, missing, current, no_games, versions = await _population(db, only_user)
    todo = (stale + missing)[:limit] if limit else (stale + missing)
    if not todo:
        print("nothing to do: every eligible account is on v%s"
              % pcf.SCHEMA_VERSION)
        return 0

    print("building %d coach file(s) of %d outstanding"
          % (len(todo), len(stale) + len(missing)))
    failed = 0
    for user_id in todo:
        was = "v%s" % versions[user_id] if user_id in versions else "no file"
        try:
            await build_and_store(db, user_id)
        except Exception as exc:                               # noqa: BLE001
            failed += 1
            print("  FAILED %-22s %s: %s"
                  % (user_id, type(exc).__name__, str(exc)[:90]))
            continue
        # Read it back. A build that returns without raising but leaves the
        # version unchanged is the failure this loop has to catch, because it
        # is the one that would still show the student a building screen.
        doc = await db[COLLECTION].find_one(
            {"user_id": user_id}, {"_id": 0, "schema_version": 1, "habit": 1})
        now = (doc or {}).get("schema_version")
        habit = ((doc or {}).get("habit") or {}).get("label") or "(no habit)"
        if now != pcf.SCHEMA_VERSION:
            failed += 1
            print("  %-22s %s -> STILL v%s" % (user_id, was, now))
        else:
            print("  %-22s %s -> v%s  %s"
                  % (user_id, was, now, habit[:44]))

    print("")
    print("built %d, problems %d" % (len(todo) - failed, failed))
    remaining = len(stale) + len(missing) - (len(todo) - failed)
    if remaining > 0:
        print("%d still outstanding -- re-run to continue" % remaining)
    return 1 if failed else 0


async def cmd_verify(db):
    stale, missing, current, no_games, versions = await _population(db)
    outstanding = stale + missing
    print("eligible accounts: %d" % (len(outstanding) + len(current)))
    print("on v%s: %d" % (pcf.SCHEMA_VERSION, len(current)))
    print("not yet on v%s: %d" % (pcf.SCHEMA_VERSION, len(outstanding)))
    print("(skipped, 0 analysed games: %d)" % len(no_games))
    for user_id in outstanding[:20]:
        print("  %-22s %s" % (user_id, "v%s" % versions[user_id]
                              if user_id in versions else "no file"))
    if outstanding:
        print("")
        print("NOT READY: %d eligible account(s) would still see a building "
              "screen. Do not open BETWEEN_GAMES_USERS yet." % len(outstanding))
        return 1
    print("")
    print("READY: every eligible account has a current coach file.")
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--dry-run", action="store_true",
                      help="list what would be built; writes nothing")
    mode.add_argument("--apply", action="store_true",
                      help="build through build_and_store")
    mode.add_argument("--verify", action="store_true",
                      help="exit non-zero while any eligible account is stale")
    parser.add_argument("--limit", type=int, default=None,
                        help="process at most N accounts (batching)")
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
