"""Add `context_move` to the probe items whose question names a move.

WHY THIS IS A BACKFILL AND NOT A REGENERATION. The item bank is already
served, and regenerating it from Mongo would re-pick which 40 puzzles
each row uses -- the find() order is not promised -- so every item_id
could change and any answer already recorded would orphan. This script
touches one field on the items that are already there and leaves
everything else byte-identical.

WHAT IT VERIFIES BEFORE WRITING. For an opponent_reply item the board
shows the position after the solver's move, and the prompt names that
move in SAN. The move itself is moves[1] of the puzzle. The script
replays fen + moves[0] + moves[1] and requires the result to equal the
item's own stored FEN exactly. An item whose puzzle no longer replays to
its own position is left WITHOUT an arrow rather than given a guessed
one: a wrong arrow on a probe is worse than no arrow, because it would
be read as a fact about the position.

It also refuses to write a context_move that appears in the item's own
accept list, which would be the answer drawn on the board.

    CHESSGURU_RO_URI=... python scripts/backfill_probe_context_move.py
    CHESSGURU_RO_URI=... python scripts/backfill_probe_context_move.py --write
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from typing import Any, Dict, List, Optional

_BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

import chess                                                   # noqa: E402

BANK = os.path.join(_BACKEND, "data", "probe_items.json")

# Only this task gets an arrow. See ProbeItem.context_move for why
# board_move deliberately does not.
ARROW_TASK = "opponent_reply"


def puzzle_id(item: Dict[str, Any]) -> Optional[str]:
    """The Lichess puzzle id, taken from truth_source, not the item_id.

    truth_source is the field that has to be right for the item to be
    gradeable at all, so it is the one worth trusting.
    """
    src = item.get("truth_source") or ""
    if "lichess_puzzles/" not in src:
        return None
    tail = src.split("lichess_puzzles/", 1)[1]
    return tail.split()[0].rstrip(":,") or None


def replayed_fen(fen: str, ucis: List[str], n: int) -> Optional[str]:
    try:
        board = chess.Board(fen)
    except Exception:
        return None
    for uci in ucis[:n]:
        try:
            mv = chess.Move.from_uci(uci)
        except Exception:
            return None
        if mv not in board.legal_moves:
            return None
        board.push(mv)
    return board.fen()


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true",
                    help="write the bank; without it, report only")
    args = ap.parse_args()

    uri = os.environ.get("CHESSGURU_RO_URI")
    if not uri:
        print("CHESSGURU_RO_URI is not set", file=sys.stderr)
        return 2

    with open(BANK, "r", encoding="utf-8") as fh:
        bank = json.load(fh)
    items = bank["items"]

    targets = [i for i in items if i.get("task") == ARROW_TASK]
    ids = {puzzle_id(i) for i in targets}
    ids.discard(None)

    from pymongo import MongoClient
    col = MongoClient(uri, serverSelectionTimeoutMS=20000)[
        "chess_coach"]["lichess_puzzles"]
    puzzles = {d["puzzle_id"]: d for d in col.find(
        {"puzzle_id": {"$in": sorted(ids)}},
        {"_id": 0, "puzzle_id": 1, "fen": 1, "moves": 1})}

    filled = 0
    skipped: List[str] = []
    for item in targets:
        pid = puzzle_id(item)
        doc = puzzles.get(pid) if pid else None
        if not doc:
            skipped.append("%s: puzzle %s not found" % (item["item_id"], pid))
            continue
        moves = list(doc.get("moves") or [])
        if len(moves) < 2:
            skipped.append("%s: puzzle has %d moves" % (item["item_id"],
                                                        len(moves)))
            continue
        got = replayed_fen(doc.get("fen", ""), moves, 2)
        if got != item.get("fen"):
            # The item's FEN is the truth; the puzzle disagreeing with it
            # means one of the two moved since the bank was built.
            skipped.append("%s: replay gives a different position"
                           % item["item_id"])
            continue
        mv = moves[1]
        if mv in (item.get("accept") or []):
            skipped.append("%s: moves[1] is an accepted answer"
                           % item["item_id"])
            continue
        item["context_move"] = mv
        filled += 1

    print("%s items of task %s" % (len(targets), ARROW_TASK))
    print("  verified and filled: %d" % filled)
    print("  left without an arrow: %d" % len(skipped))
    for line in skipped[:20]:
        print("    " + line)

    # Nothing else may have gained one.
    stray = [i["item_id"] for i in items
             if i.get("task") != ARROW_TASK and i.get("context_move")]
    if stray:
        print("REFUSING: %d non-%s items carry a context_move: %s"
              % (len(stray), ARROW_TASK, stray[:5]), file=sys.stderr)
        return 1

    if not args.write:
        print("\nreport only; pass --write to save")
        return 0
    # Same dump settings as build_probe_items.py, so the diff is the new
    # field and nothing else.
    with open(BANK, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(bank, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    print("\nwrote %s" % BANK)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
