"""Measure the eleven named-mate rows against Lichess's own theme tags.

WHY THIS IS THE CHEAPEST MEASUREMENT AVAILABLE. services/mate_patterns.py
already classifies twelve named mates, eleven of them have an independent
Lichess theme, and the negative control is free and MUTUAL: a hookMate
puzzle must not read as an arabianMate. Nothing new has to be written and
no human has to label anything. CG-09-01 and CG-09-02 reached 100% recall
and 0% false positives by exactly this route.

HOW A PUZZLE IS TURNED INTO A TEST. The theme describes the mate at the
END of the line, not the first move, so replaying only `moves[1]` tests
the wrong position. This replays the whole solution, requires the final
position to be checkmate, and then runs the detector on the LAST move
from the position immediately before it. That is the move that delivers
the named mate and the only one the row claims anything about.

Lichess format, verified on a live document: `fen` is before the setup
move, `moves[0]` is the opponent's setup, and the solver's moves are the
odd indices.

RECALL is measured on puzzles carrying the row's own theme. FALSE
POSITIVES are measured on puzzles carrying a DIFFERENT named mate and not
this one -- so a true negative is a real checkmate of another shape,
which is a far harder negative than a random quiet position.

    CHESSGURU_RO_URI=... python scripts/detector_bench/named_mate_bench.py
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import sys
from typing import Any, Dict, List, Optional, Tuple

_BACKEND = os.path.dirname(os.path.dirname(os.path.dirname(
    os.path.abspath(__file__))))
if _BACKEND not in sys.path:
    sys.path.insert(0, _BACKEND)

import chess                                                   # noqa: E402

import services.detector_catalogue  # noqa: E402,F401  (registers rows)
from services.detector_bus import MoveContext, run_move_detectors  # noqa: E402

# row -> (classifier pattern, lichess theme)
ROWS: Dict[str, Tuple[str, str]] = {
    "CG-09-05": ("back_rank_mate", "backRankMate"),
    "CG-09-06": ("smothered_mate", "smotheredMate"),
    "CG-09-08": ("arabian_mate", "arabianMate"),
    "CG-09-09": ("anastasia_mate", "anastasiaMate"),
    "CG-09-10": ("boden_mate", "bodenMate"),
    "CG-09-11": ("epaulette_mate", "epauletteMate"),
    "CG-09-12": ("hook_mate", "hookMate"),
    "CG-09-13": ("dovetail_mate", "dovetailMate"),
    "CG-09-14": ("swallows_tail_mate", "swallowstailMate"),
    "CG-09-18": ("double_bishop_mate", "doubleBishopMate"),
    "CG-09-21": ("kill_box_mate", "killBoxMate"),
}
ALL_THEMES = [t for _p, t in ROWS.values()]


def mating_position(fen: str, ucis: List[str]
                    ) -> Optional[Tuple[chess.Board, chess.Move]]:
    """Replay the line; return (board before the mating move, that move).

    None when the stored line will not replay, or does not end in mate --
    both are dropped rather than repaired, because a repaired fixture is
    one whose truth nobody checked.
    """
    try:
        board = chess.Board(fen)
    except Exception:
        return None
    prev: Optional[chess.Board] = None
    last: Optional[chess.Move] = None
    for uci in ucis:
        try:
            mv = chess.Move.from_uci(uci)
        except Exception:
            return None
        if mv not in board.legal_moves:
            return None
        prev = board.copy(stack=False)
        last = mv
        board.push(mv)
    if not board.is_checkmate() or prev is None or last is None:
        return None
    # The mating move must be the SOLVER's. moves[0] is the opponent's
    # setup, so the solver plays the ODD indices, so a line ending on a
    # solver move has an EVEN length. The first version of this check
    # demanded odd and rejected every puzzle in the corpus (n=0 on all
    # eleven rows), which is the cheapest possible way to discover an
    # off-by-one: the measurement simply refused to exist.
    if len(ucis) % 2 != 0:
        return None
    return prev, last


def fires(board: chess.Board, move: chess.Move, row: str) -> bool:
    out = run_move_detectors(
        MoveContext(board=board.copy(stack=False), move=move, row={}),
        only=[row])
    payload = (out["fired"] or {}).get(row)
    if not payload:
        return False
    # The row reports both "delivered" and "missed". Only a delivered
    # mate is the claim under test here.
    return payload.get("outcome") == "delivered"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=250,
                    help="target positives per row")
    ap.add_argument("--controls", type=int, default=250)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    uri = os.environ.get("CHESSGURU_RO_URI")
    if not uri:
        print("CHESSGURU_RO_URI is not set", file=sys.stderr)
        return 2
    from pymongo import MongoClient
    col = MongoClient(uri, serverSelectionTimeoutMS=20000)[
        "chess_coach"]["lichess_puzzles"]

    results: Dict[str, Dict[str, Any]] = {}
    print("%-9s %-18s %6s %8s  %6s %8s" %
          ("row", "theme", "n", "recall", "ctrl_n", "FP"))
    print("-" * 62)

    for row, (pattern, theme) in sorted(ROWS.items()):
        # ---- positives: puzzles carrying this theme -----------------
        hit = tried = 0
        for doc in col.find({"themes": theme},
                            {"_id": 0, "fen": 1, "moves": 1}).limit(args.n * 14):
            built = mating_position(doc.get("fen", ""),
                                    list(doc.get("moves") or []))
            if built is None:
                continue
            tried += 1
            if fires(built[0], built[1], row):
                hit += 1
            if tried >= args.n:
                break
        recall = (hit / tried) if tried else None

        # ---- negatives: a DIFFERENT named mate, not this one --------
        others = [t for t in ALL_THEMES if t != theme]
        fp = ctried = 0
        for doc in col.find({"themes": {"$in": others, "$nin": [theme]}},
                            {"_id": 0, "fen": 1, "moves": 1, "themes": 1}
                            ).limit(args.controls * 14):
            if theme in (doc.get("themes") or []):
                continue
            built = mating_position(doc.get("fen", ""),
                                    list(doc.get("moves") or []))
            if built is None:
                continue
            ctried += 1
            if fires(built[0], built[1], row):
                fp += 1
            if ctried >= args.controls:
                break
        fpr = (fp / ctried) if ctried else None

        results[row] = {
            "pattern": pattern, "theme": theme,
            "n": tried, "hits": hit, "recall": recall,
            "control_n": ctried, "false_positives": fp,
            "false_positive_rate": fpr,
        }
        print("%-9s %-18s %6d %7s  %6d %7s"
              % (row, theme, tried,
                 ("%.1f%%" % (100 * recall)) if recall is not None else "-",
                 ctried,
                 ("%.1f%%" % (100 * fpr)) if fpr is not None else "-"))

    # The gate, applied here so the verdict is not left to a reader.
    from services.detector_evidence import (CAPTION_MAX_FALSE_POSITIVE,
                                            CAPTION_MIN_N, CAPTION_RECALL)
    print("\ngate: n>=%d, recall>=%.0f%%, FP<=%.0f%%"
          % (CAPTION_MIN_N, 100 * CAPTION_RECALL,
             100 * CAPTION_MAX_FALSE_POSITIVE))
    passed = []
    for row, r in sorted(results.items()):
        why = []
        if r["n"] < CAPTION_MIN_N:
            why.append("n=%d below %d" % (r["n"], CAPTION_MIN_N))
        if r["recall"] is None or r["recall"] < CAPTION_RECALL:
            why.append("recall %s" % (("%.1f%%" % (100 * r["recall"]))
                                      if r["recall"] is not None else "none"))
        if r["false_positive_rate"] is None or \
                r["false_positive_rate"] > CAPTION_MAX_FALSE_POSITIVE:
            why.append("FP %s" % (("%.1f%%" % (100 * r["false_positive_rate"]))
                                  if r["false_positive_rate"] is not None
                                  else "none"))
        r["gate"] = "CAPTION" if not why else "SHADOW"
        r["gate_reason"] = "; ".join(why)
        if not why:
            passed.append(row)
        print("  %-9s %-8s %s" % (row, r["gate"], r["gate_reason"]))
    print("\n%d of %d would be cleared to speak" % (len(passed), len(ROWS)))

    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump({"generated": "2026-12-02", "gate": {
                "min_n": CAPTION_MIN_N, "recall": CAPTION_RECALL,
                "max_fp": CAPTION_MAX_FALSE_POSITIVE},
                "results": results}, fh, indent=1, sort_keys=True)
        print("wrote %s" % args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
