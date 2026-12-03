"""Measure CG-08-14 Deflection through the adapter, on Lichess's labels.

WHY NOT REUSE THE SEPTEMBER NUMBER. deflection_puzzle_proof's docstring
records 91.5% recall on 1,000 `deflection` puzzles from 2026-09-22. That
measured the PROVER. The adapter registered on 2026-12-03 adds a
requirement the prover does not: for the "delivered" outcome the
deflection must be IMMEDIATE, because a deflection four plies into the
engine's continuation is something the line does and not something the
player did. A stricter detector cannot inherit a looser detector's
recall, so it is measured again here.

THE NEGATIVE CONTROL IS MUTUAL AND HARD. True negatives are puzzles
carrying a DIFFERENT tactical theme and not `deflection`, so a false
positive is a real tactic of another shape read as a deflection -- not a
quiet position. Overlap is not automatically an error: the September run
hand-walked all six cross-fires and every one was a real deflection
Lichess had not tagged. So a cross-fire rate here is an UPPER bound on
the error rate, and the text says so.

Lichess format, verified: `fen` is before the setup move, `moves[0]` is
the opponent's setup, and the solver plays the odd indices. So the
solver's move is `moves[1]` and its continuation is `moves[2:]`.

    CHESSGURU_RO_URI=... python scripts/detector_bench/deflection_bench.py
"""

from __future__ import annotations

import argparse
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

ROW = "CG-08-14"
THEME = "deflection"

# Other shapes, as the September run used, plus two more so the control
# is not only about mates.
CONTROL_THEMES = ["mateIn2", "fork", "pin", "skewer", "discoveredAttack"]


def solver_move(fen: str, ucis: List[str]
                ) -> Optional[Tuple[chess.Board, str, List[str]]]:
    """(board before the solver's move, that move, its continuation).

    None when the stored line will not replay. Dropped rather than
    repaired: a repaired fixture is one whose truth nobody checked.
    """
    if len(ucis) < 2:
        return None
    try:
        board = chess.Board(fen)
        setup = chess.Move.from_uci(ucis[0])
    except Exception:
        return None
    if setup not in board.legal_moves:
        return None
    board.push(setup)
    try:
        mv = chess.Move.from_uci(ucis[1])
    except Exception:
        return None
    if mv not in board.legal_moves:
        return None
    return board, ucis[1], list(ucis[2:])


DELIVERED = ("delivered", "delivered_in_line")


def fires(board: chess.Board, uci: str, continuation: List[str]
          ) -> Optional[Dict[str, Any]]:
    """Run the registered row exactly as the bus runs it in production.

    The row is handed only `pv_after_played`, so the "missed" branch -- which
    needs best_move and cp_loss -- cannot fire here. This measures the
    DELIVERED branches, which are what a Lichess solution is evidence of.
    """
    out = run_move_detectors(
        MoveContext(board=board.copy(stack=False),
                    move=chess.Move.from_uci(uci),
                    row={"pv_after_played": continuation}),
        only=[ROW])
    payload = (out["fired"] or {}).get(ROW)
    if not payload:
        return None
    return payload if payload.get("outcome") in DELIVERED else None


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=400)
    ap.add_argument("--controls", type=int, default=400)
    ap.add_argument("--out", default=None)
    args = ap.parse_args()

    uri = os.environ.get("CHESSGURU_RO_URI")
    if not uri:
        print("CHESSGURU_RO_URI is not set", file=sys.stderr)
        return 2
    from pymongo import MongoClient
    col = MongoClient(uri, serverSelectionTimeoutMS=20000)[
        "chess_coach"]["lichess_puzzles"]

    # ---- recall: puzzles Lichess itself calls a deflection -----------
    hit = tried = unreplayable = strict = 0
    examples: List[Dict[str, Any]] = []
    for doc in col.find({"themes": THEME},
                        {"_id": 0, "puzzle_id": 1, "fen": 1, "moves": 1,
                         "rating": 1}).limit(args.n * 6):
        built = solver_move(doc.get("fen", ""), list(doc.get("moves") or []))
        if built is None:
            unreplayable += 1
            continue
        tried += 1
        got = fires(*built)
        if got:
            hit += 1
            if got.get("outcome") == "delivered":
                strict += 1
            if len(examples) < 3:
                examples.append({"puzzle_id": doc.get("puzzle_id"),
                                 "rating": doc.get("rating"),
                                 "proof": got.get("proof")})
        if tried >= args.n:
            break
    recall = (hit / tried) if tried else None

    # ---- control: a DIFFERENT tactic, not a deflection ---------------
    fp = ctried = 0
    misses: List[str] = []
    for doc in col.find({"themes": {"$in": CONTROL_THEMES,
                                    "$nin": [THEME]}},
                        {"_id": 0, "puzzle_id": 1, "fen": 1, "moves": 1,
                         "themes": 1}).limit(args.controls * 6):
        if THEME in (doc.get("themes") or []):
            continue
        built = solver_move(doc.get("fen", ""), list(doc.get("moves") or []))
        if built is None:
            continue
        ctried += 1
        if fires(*built):
            fp += 1
            if len(misses) < 12:
                misses.append("%s %s" % (doc.get("puzzle_id"),
                                         ",".join(doc.get("themes") or [])))
        if ctried >= args.controls:
            break
    fpr = (fp / ctried) if ctried else None

    print("%s  %s" % (ROW, "Deflection"))
    print("  recall, any   %4d/%4d  %s   (outcome delivered OR "
          "delivered_in_line)"
          % (hit, tried, ("%.1f%%" % (100 * recall)) if recall else "-"))
    print("  recall, strict%4d/%4d  %s   (outcome delivered: the played "
          "move IS the lure)"
          % (strict, tried,
             ("%.1f%%" % (100 * strict / tried)) if tried else "-"))
    print("  cross-fire   %4d/%4d  %s   (upper bound: overlap is not "
          "automatically an error)"
          % (fp, ctried, ("%.1f%%" % (100 * fpr)) if fpr is not None else "-"))
    print("  dropped, line would not replay: %d" % unreplayable)

    from services.detector_evidence import (CAPTION_MAX_FALSE_POSITIVE,
                                            CAPTION_MIN_N, CAPTION_RECALL)
    why = []
    if tried < CAPTION_MIN_N:
        why.append("n=%d below %d" % (tried, CAPTION_MIN_N))
    if recall is None or recall < CAPTION_RECALL:
        why.append("recall %s below %.0f%%"
                   % (("%.1f%%" % (100 * recall)) if recall else "none",
                      100 * CAPTION_RECALL))
    if fpr is None or fpr > CAPTION_MAX_FALSE_POSITIVE:
        why.append("cross-fire %s above %.0f%%"
                   % (("%.1f%%" % (100 * fpr)) if fpr is not None else "none",
                      100 * CAPTION_MAX_FALSE_POSITIVE))
    print("\n  gate: n>=%d, recall>=%.0f%%, FP<=%.0f%%"
          % (CAPTION_MIN_N, 100 * CAPTION_RECALL,
             100 * CAPTION_MAX_FALSE_POSITIVE))
    print("  verdict: %s%s" % ("CAPTION" if not why else "SHADOW",
                               ("  -- " + "; ".join(why)) if why else ""))
    if misses:
        print("\n  cross-fires, for hand-walking:")
        for m in misses:
            print("    " + m)
    if examples:
        print("\n  example fires:")
        for e in examples:
            print("    " + json.dumps(e, sort_keys=True)[:200])

    if args.out:
        with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
            json.dump({"generated": "2026-12-03", "row": ROW,
                       "theme": THEME, "control_themes": CONTROL_THEMES,
                       "n": tried, "hits": hit, "recall": recall,
                       "control_n": ctried, "false_positives": fp,
                       "false_positive_rate": fpr,
                       "gate": "CAPTION" if not why else "SHADOW",
                       "gate_reason": "; ".join(why)},
                      fh, indent=1, sort_keys=True)
            fh.write("\n")
        print("\nwrote %s" % args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
