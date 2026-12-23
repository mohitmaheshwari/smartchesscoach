"""Store ONE reading that a person already judged, word for word. No model call.

store_one_reading.py asks the model again, so what it stores is a NEW letter,
not the one that was read and approved. This one stores the approved text
itself, after the same program checks run again on today's games:

  - the teaching moment must resolve, from today's pack, to exactly the
    position the trial named (same game, same pack number, same move, same FEN);
  - the letter and the talk must pass check_letter, check_talk and times_said
    with an EMPTY fact list, which is stricter than the trial's own gate.

Any mismatch: nothing is written. Without --write it only checks and says what
it would store. With --write it WRITES player_coach_files.coach_reading
(save_reading) and proposes the lead through write_objective
(lead_from_reading). Run --write only with Mohit's own yes for that account.

Run it in a throwaway container, never the live backend, with only the
database env passed in (no model key is needed):

    docker run --rm --cpus=1 --network chess-coach-network --entrypoint "" \\
      --env-file <(docker inspect chess-coach-backend --format \\
          '{{range .Config.Env}}{{println .}}{{end}}' | grep -E '^(MONGO_URL|DB_NAME)=') \\
      -v <reading.json>:/tmp/reading.json:ro -w /app/backend <image> \\
      python scripts/store_checked_reading.py --user-tail <tail> --reading /tmp/reading.json [--write]

The reading file holds: letter, connection, talk, moment, expect_game, critic,
facts, facts_right, facts_unverified, model, attempts, source. It holds a
student's letter, so it never goes into git.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

#: What must match between the approved moment and the one resolved today.
SAME = ("game_id", "fen_before", "side", "played_san", "played_uci", "move_number")


def gate(given: Mapping[str, Any], games: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """The checks, with no database: {"ok", "why", "teach_first", "wrong"}."""
    from services import coach_reading as cr

    moment = given.get("moment") or {}
    ids = [str(g.get("game_id")) for g in games]
    if str(moment.get("game_id")) not in ids:
        return {"ok": False, "why": "the lesson's game is not in today's games",
                "teach_first": None, "wrong": []}
    number = ids.index(str(moment.get("game_id"))) + 1
    if given.get("expect_game") is not None and number != int(given["expect_game"]):
        return {"ok": False, "why": (f"the lesson's game is game {number} today, "
                                     f"not game {given['expect_game']}: the games changed"),
                "teach_first": None, "wrong": []}
    teach_first = {"game": number, "move": moment.get("move_number"),
                   "side": moment.get("side"), "idea": moment.get("idea"),
                   "lesson": moment.get("lesson")}
    resolved = cr.the_moment(teach_first, games) or {}
    differ = [k for k in SAME if resolved.get(k) != moment.get(k)]
    if differ:
        return {"ok": False, "why": "the moment resolves differently today: " + ", ".join(differ),
                "teach_first": teach_first, "wrong": []}
    letter, talk = given.get("letter"), given.get("talk")
    wrong: List[Dict[str, Any]] = (cr.check_letter(letter, games, ())
                                   + cr.check_talk(talk, games, (), teach_first)
                                   + cr.times_said(letter, talk, teach_first))
    if wrong:
        return {"ok": False, "why": f"{len(wrong)} things in the text do not check out",
                "teach_first": teach_first, "wrong": wrong}
    return {"ok": True, "why": "", "teach_first": teach_first, "wrong": []}


def reading_from(given: Mapping[str, Any], teach_first: Mapping[str, Any],
                 bundle: Mapping[str, Any], now: Optional[datetime] = None) -> Dict[str, Any]:
    """The stored shape write_reading uses, filled from the approved text."""
    from services import coach_reading as cr

    games = bundle.get("games") or []
    return {
        "letter": given.get("letter"),
        "connection": given.get("connection"),
        "teach_first": dict(teach_first),
        "would_change_my_mind": given.get("would_change_my_mind"),
        "notes": given.get("notes"),
        "argues_against": given.get("argues_against"),
        "talk": dict(given.get("talk") or {}),
        "moment": cr.the_moment(teach_first, games),
        "critic": given.get("critic") or {"asked": False, "against": [], "verdict": ""},
        "rewritten_after_critic": bool(given.get("rewritten_after_critic")),
        "facts": list(given.get("facts") or []),
        "facts_right": given.get("facts_right"),
        "facts_unverified": given.get("facts_unverified"),
        "ratings_printed": cr.ratings_printed(given.get("letter"), given.get("talk"), games),
        "game_ids": bundle.get("game_ids") or [],
        "games_read": len(games),
        "attempts": given.get("attempts"),
        "model": given.get("model"),
        "pack_chars": bundle.get("chars"),
        "version": cr.READING_VERSION,
        "built_at": now or datetime.now(timezone.utc),
        "stored_from": given.get("source"),
    }


async def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    who = parser.add_mutually_exclusive_group(required=True)
    who.add_argument("--user")
    who.add_argument("--user-tail", help="the end of the user id; must match one user")
    parser.add_argument("--reading", required=True, help="the approved reading, as JSON")
    parser.add_argument("--write", action="store_true",
                        help="store it; without this the script only checks")
    args = parser.parse_args()

    from motor.motor_asyncio import AsyncIOMotorClient

    from services import coach_game_pack as pack
    from services import coach_reading as cr

    db = AsyncIOMotorClient(os.environ["MONGO_URL"])[os.environ.get("DB_NAME", "chess_coach")]
    user = args.user
    if args.user_tail:
        rows = await db.users.find({"user_id": {"$regex": args.user_tail + "$"}},
                                   {"_id": 0, "user_id": 1}).to_list(5)
        if len(rows) != 1:
            print(f"users matching the tail: {len(rows)}; need exactly one")
            return 3
        user = rows[0]["user_id"]
    shown = "..." + str(user)[-6:]
    given = json.loads(Path(args.reading).read_text(encoding="utf-8"))

    bundle = await pack.gather_for_reading(db, user)
    games = bundle.get("games") or []
    print(f"user {shown}: games in today's pack {len(games)}")
    out = gate(given, games)
    for w in out["wrong"]:
        print(f"  WRONG: {w.get('claim')} -- {w.get('why')}")
    if not out["ok"]:
        print(f"NOT STORED: {out['why']}")
        return 1
    print(f"checks passed: lesson is game {out['teach_first']['game']}, "
          f"move {out['teach_first']['move']}, text has nothing wrong")
    reading = reading_from(given, out["teach_first"], bundle)
    from services.home_dashboard import safe_move_counter

    await cr.add_safe_moves(reading.get("moment"), safe_move_counter())
    print(f"safe moves at the lesson (stops at 3): {(reading.get('moment') or {}).get('safe_moves')}")
    if not args.write:
        print("check only: nothing written (add --write to store)")
        return 0

    await cr.save_reading(db, user, reading)
    back = await cr.coach_reading_for(db, user)
    same = bool(back) and back.get("letter") == given.get("letter")
    print(f"stored; read back through coach_reading_for: {'same letter' if same else 'MISMATCH'}, "
          f"item {(back or {}).get('item_id', '')[-8:]}")
    topic = await cr.lead_from_reading(db, user, reading)
    print(f"lead proposed: {topic or 'none (see the log for why)'}")
    return 0 if same else 2


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
