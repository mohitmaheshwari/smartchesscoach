"""Build data/habit_positions.json from the public Lichess puzzle file.

    python -I scripts/build_habit_positions.py <lichess_db_puzzle.csv> [cap per 100-rating band]

The input is the decompressed public file (https://database.lichess.org/,
CC0), or any CSV with its columns. Runs on a PC, never on a request: every
row's position is checked with services/habit_positions.CHECKS (the class
engine's own goals), and up to `cap` passing positions per pool per 100-point
rating band are kept, in the file's order (sorted by puzzle id, so no rating
or theme bias). The JSON holds the position itself, so serving needs no
database read and does not depend on which puzzles our own table imported.
"""
from __future__ import annotations

import csv
import json
import sys
import time
from collections import Counter, defaultdict
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import chess  # noqa: E402

from services import habit_positions as hp  # noqa: E402

LOW, HIGH = hp.FLOOR, 1500
# Players liked it and enough have tried it. "save" passes rarely, so it asks less.
MIN_POPULARITY = {"win_free": 80, "save": 50}
MIN_PLAYS = {"win_free": 100, "save": 30}


def build(src: str, cap: int) -> dict:
    kept = defaultdict(list)
    per_band = defaultdict(Counter)
    passed = defaultdict(Counter)
    seen = Counter()
    t0 = time.time()
    with open(src, encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            rating = int(row["Rating"])
            if not LOW <= rating <= HIGH:
                continue
            seen["rows"] += 1
            band = rating // 100 * 100
            moves = row["Moves"].split()
            try:
                before, setup, board, sol = hp.student_position(row["FEN"], moves)
            except Exception:
                seen["bad"] += 1
                continue
            for pool, check in hp.CHECKS.items():
                # Every row is checked, so `passed` is the true count under
                # these rules, before the quality filter and the cap.
                if not check(before, setup, board, sol):
                    continue
                passed[pool][band] += 1
                if per_band[pool][band] >= cap:
                    continue
                if int(row["Popularity"]) < MIN_POPULARITY[pool] or int(row["NbPlays"]) < MIN_PLAYS[pool]:
                    continue
                kept[pool].append([row["PuzzleId"], rating, board.fen(), sol.uci(),
                                   chess.square_name(setup.to_square)])
                per_band[pool][band] += 1
    return {"source": "Lichess puzzle database (CC0), https://database.lichess.org/",
            "built": time.strftime("%Y-%m-%d"), "cap_per_band": cap,
            "rows_read": seen["rows"], "seconds": round(time.time() - t0),
            "passed": {p: dict(sorted(c.items())) for p, c in passed.items()},
            "kept": {p: dict(sorted(c.items())) for p, c in per_band.items()},
            "pools": dict(kept)}


def main() -> None:
    src = sys.argv[1]
    cap = int(sys.argv[2]) if len(sys.argv) > 2 else 300
    out = build(src, cap)
    hp.DATA.write_text(json.dumps(out, separators=(",", ":")), encoding="utf-8")
    print(json.dumps({k: v for k, v in out.items() if k != "pools"}, indent=1))


if __name__ == "__main__":
    main()
