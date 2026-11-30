"""Measure the forced-mate search against Lichess mateIn1 / mateIn2 labels.

615,442 positions are labelled mateIn1 and 610,833 mateIn2 in our copy of
the corpus. Neither label came from us, and the search is exhaustive, so
anything below 100% is a bug in the search or in how the puzzle is being
read -- not a tuning question.

NEGATIVE CONTROL INCLUDED. Recall alone would be satisfied by a function
that returns "mate in 1" for every position. So the same scan runs over
puzzles with NO mate theme and reports how often a mate is claimed there.
A zero needs a positive control and a hundred per cent needs a negative
one.
"""

import argparse
import ast
import collections
import os
import sys
import time

import chess

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.forced_mate import forced_mate_in                 # noqa: E402

MATE_THEMES = ("mateIn1", "mateIn2", "mateIn3", "mateIn4", "mateIn5",
               "mate", "mateIn6")


def as_list(v):
    if isinstance(v, (list, tuple)):
        return list(v)
    if isinstance(v, str):
        try:
            out = ast.literal_eval(v)
            return list(out) if isinstance(out, (list, tuple)) else []
        except (ValueError, SyntaxError):
            return []
    return []


def solver_board(doc):
    """The position the solver faces: puzzle fen, then the opponent's move."""
    mv = as_list(doc.get("moves"))
    if len(mv) < 2:
        return None
    try:
        board = chess.Board(str(doc["fen"]))
        board.push(chess.Move.from_uci(str(mv[0])))
    except (ValueError, TypeError, KeyError, AssertionError):
        return None
    return board if not board.is_game_over() else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=400)
    args = ap.parse_args()
    uri = os.environ.get("CHESSGURU_RO_URI")
    if not uri:
        sys.exit("set CHESSGURU_RO_URI")
    from pymongo import MongoClient
    db = MongoClient(uri, serverSelectionTimeoutMS=25000)["chess_coach"]
    PROJ = {"_id": 0, "puzzle_id": 1, "fen": 1, "moves": 1, "themes": 1}

    print("RECALL: does the exhaustive search find the mate the label names?")
    print("=" * 74)
    print("  %-10s %6s %8s %8s %9s" % ("label", "n", "found", "recall",
                                       "ms/pos"))
    print("  " + "-" * 48)
    for theme, want in (("mateIn1", 1), ("mateIn2", 2)):
        seen = found = 0
        t0 = time.perf_counter()
        for doc in db.lichess_puzzles.find({"themes": theme},
                                           PROJ).limit(args.n * 3):
            if seen >= args.n:
                break
            board = solver_board(doc)
            if board is None:
                continue
            seen += 1
            got = forced_mate_in(board, max_moves=want)
            if got == want:
                found += 1
        ms = 1000.0 * (time.perf_counter() - t0) / max(1, seen)
        print("  %-10s %6d %8d %7.1f%% %9.1f"
              % (theme, seen, found, 100.0 * found / max(1, seen), ms))

    print()
    print("NEGATIVE CONTROL: puzzles with NO mate theme")
    print("=" * 74)
    print("  A search that answered 'mate in 1' everywhere would score")
    print("  100% above. These positions should mostly have no forced mate.")
    seen = claimed = 0
    by_depth = collections.Counter()
    t0 = time.perf_counter()
    for doc in db.lichess_puzzles.find({}, PROJ).limit(args.n * 12):
        if seen >= args.n:
            break
        themes = as_list(doc.get("themes"))
        if any(t in MATE_THEMES for t in themes):
            continue
        board = solver_board(doc)
        if board is None:
            continue
        seen += 1
        got = forced_mate_in(board, max_moves=2)
        if got is not None:
            claimed += 1
            by_depth[got] += 1
    ms = 1000.0 * (time.perf_counter() - t0) / max(1, seen)
    print("  %d positions, a mate claimed in %d (%.1f%%), %.1f ms/pos"
          % (seen, claimed, 100.0 * claimed / max(1, seen), ms))
    print("  by depth: %s" % dict(by_depth))
    print()
    print("  Some of these are real: a puzzle labelled 'crushing' can also")
    print("  contain a mate the labeller did not tag. The number to watch")
    print("  is whether it is small, not whether it is zero.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
