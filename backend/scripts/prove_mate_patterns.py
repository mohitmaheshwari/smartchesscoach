"""Measure every mate-pattern rule against labels we did not write.

Each Lichess puzzle whose theme names a mate pattern is played to the end
of its solution; the final position must be checkmate, and the classifier
is then asked what shape it sees. Recall is the share of labelled
positions where it names that shape.

Precision is measured the other way round, on positions labelled with a
DIFFERENT mate theme: if the classifier calls a smothered mate a hook
mate, that shows up as a claim on positions whose own label says
otherwise. A mating position can honestly be two shapes at once, so this
is reported as a confusion table rather than scored as error.

No engine. These rules are geometry.
"""

import argparse
import ast
import collections
import os
import sys

import chess

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.mate_patterns import classify_mate, MATE_PATTERNS  # noqa: E402

# Lichess theme -> our pattern id
THEME_MAP = {
    "backRankMate": "back_rank_mate",
    "smotheredMate": "smothered_mate",
    "arabianMate": "arabian_mate",
    "anastasiaMate": "anastasia_mate",
    "bodenMate": "boden_mate",
    "doubleBishopMate": "double_bishop_mate",
    "dovetailMate": "dovetail_mate",
    "hookMate": "hook_mate",
    "killBoxMate": "kill_box_mate",
}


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


def final_position(doc):
    """Play the whole solution. The last move must deliver mate."""
    mv = as_list(doc.get("moves"))
    if len(mv) < 2:
        return None
    try:
        board = chess.Board(str(doc["fen"]))
        for u in mv:
            m = chess.Move.from_uci(str(u))
            if m not in board.legal_moves:
                return None
            board.push(m)
    except (ValueError, TypeError, KeyError, AssertionError):
        return None
    return board if board.is_checkmate() else None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--per-theme", type=int, default=300)
    args = ap.parse_args()
    uri = os.environ.get("CHESSGURU_RO_URI")
    if not uri:
        sys.exit("set CHESSGURU_RO_URI")
    from pymongo import MongoClient
    db = MongoClient(uri, serverSelectionTimeoutMS=25000)["chess_coach"]

    PROJ = {"_id": 0, "puzzle_id": 1, "fen": 1, "moves": 1, "themes": 1}
    hit = collections.Counter()
    seen = collections.Counter()
    not_mate = collections.Counter()
    confusion = collections.defaultdict(collections.Counter)
    misses = collections.defaultdict(list)

    for theme, pid in THEME_MAP.items():
        for doc in db.lichess_puzzles.find({"themes": theme},
                                           PROJ).limit(args.per_theme * 3):
            if seen[theme] >= args.per_theme:
                break
            board = final_position(doc)
            if board is None:
                not_mate[theme] += 1
                continue
            seen[theme] += 1
            got = classify_mate(board)
            if pid in got:
                hit[theme] += 1
            elif len(misses[theme]) < 3:
                misses[theme].append((doc.get("puzzle_id"), board.fen(),
                                      sorted(got) or ["nothing"]))
            for g in got:
                confusion[pid][g] += 1

    print("RECALL against Lichess theme labels")
    print("=" * 74)
    print("  %-22s %6s %7s %8s" % ("pattern", "n", "found", "recall"))
    print("  " + "-" * 50)
    total_n = total_hit = 0
    for theme, pid in THEME_MAP.items():
        n, h = seen[theme], hit[theme]
        total_n += n
        total_hit += h
        rate = (100.0 * h / n) if n else 0.0
        print("  %-22s %6d %7d %7.1f%%" % (pid, n, h, rate))
    print("  " + "-" * 50)
    print("  %-22s %6d %7d %7.1f%%"
          % ("ALL", total_n, total_hit,
             100.0 * total_hit / max(1, total_n)))
    print()
    print("  (positions whose solution did not end in mate were skipped:")
    print("   %s)" % dict(not_mate))

    print()
    print("WHAT ELSE IT CALLED THEM  (a mate can honestly be two shapes)")
    print("=" * 74)
    for pid in THEME_MAP.values():
        row = confusion[pid]
        if not row:
            continue
        others = [(k, v) for k, v in row.most_common() if k != pid][:3]
        if others:
            print("  %-22s also: %s" % (pid, ", ".join(
                "%s %d" % (k, v) for k, v in others)))

    print()
    print("MISSES, three per pattern, as positions to read")
    print("=" * 74)
    for theme, pid in THEME_MAP.items():
        if not misses[theme]:
            continue
        print("  %s" % pid)
        for q, fen, got in misses[theme]:
            print("      %s  saw %s" % (q, ",".join(got)))
            print("        %s" % fen)
    return 0


if __name__ == "__main__":
    sys.exit(main())
