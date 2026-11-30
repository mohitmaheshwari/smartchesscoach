"""Which of the 523 catalogue rows already have code, under any name?

WHY. The programme has been reporting 351 rows with "no algorithm at all".
That number came from a hand mapping, not from a search of the tree, and
it is wrong. A two-minute grep of one category found eight NOT BUILT rows
with a detector function already written under essentially that name --
detect_isolated_pawn, detect_doubled_pawns, detect_passed_pawn,
_detect_king_blockades_passed_pawn and more. There are also at least two
live detector subsystems the mapping never credited: shape_detectors with
27 registered patterns, and chess_brain/detector_registry at 5,898 lines,
wired into the caption path through decryption_voice.

STRICT, because the obvious version is useless. A substring match over
53,930 identifiers calls 323 of 351 a hit, including "vision" against
action_revision and "wing" against following. So this scores token
overlap both ways: the function's words must cover the detector's words
AND the detector's words must cover the function's, with stop words
removed and a floor on both. That turns a list of leads into a list worth
reading.

The output is CANDIDATES, never a status. A name that matches is a file
to open, and the status only changes once someone has read the code and
run it.
"""

import argparse
import ast
import collections
import io
import json
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
CATALOGUE = os.path.join(os.path.dirname(BACKEND), "docs",
                         "detector_programme", "artifact_data.json")

SKIP_DIRS = {".venv", "__pycache__", "node_modules", ".git", "tests",
             "scripts"}
PREFIXES = ("detect_", "prove_", "classify_", "find_", "is_", "build_")

# words that carry no discriminating power in either vocabulary
STOP = {
    "the", "a", "an", "of", "and", "or", "in", "to", "for", "with", "on",
    "by", "at", "from", "is", "be", "его",
    "detect", "prove", "classify", "find", "build", "get", "make", "run",
    "check", "compute", "proof", "evidence", "fact", "facts", "result",
    "pattern", "patterns", "move", "moves", "position", "positions",
    "piece", "pieces", "player", "user", "game", "games", "board",
    "handling", "management", "understanding", "recognition", "usage",
    "use", "ability", "skill", "quality", "rate", "accuracy", "awareness",
    "utilization", "exploitation", "creation", "timing", "control",
}


def tokens(text):
    out = {w for w in re.findall(r"[a-z]+", text.lower())
           if len(w) > 2 and w not in STOP}
    return out


def collect_functions():
    found = {}
    for dirpath, dirnames, filenames in os.walk(BACKEND):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for f in filenames:
            if not f.endswith(".py"):
                continue
            path = os.path.join(dirpath, f)
            try:
                tree = ast.parse(io.open(path, encoding="utf-8",
                                         errors="replace").read())
            except (SyntaxError, OSError, ValueError):
                continue
            for node in ast.walk(tree):
                if not isinstance(node, (ast.FunctionDef,
                                         ast.AsyncFunctionDef)):
                    continue
                bare = node.name.lstrip("_")
                if not bare.startswith(PREFIXES):
                    continue
                key = (node.name, os.path.relpath(path, BACKEND))
                found[key] = tokens(bare)
    return found


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--floor", type=float, default=0.6,
                    help="minimum coverage in BOTH directions")
    ap.add_argument("--show", type=int, default=40)
    args = ap.parse_args()

    rows = json.load(io.open(CATALOGUE, encoding="utf-8"))["detectors"]
    funcs = collect_functions()
    print("catalogue rows: %d" % len(rows))
    print("detector-shaped functions found: %d" % len(funcs))
    print("match floor: %.2f coverage in both directions" % args.floor)
    print()

    matches = collections.defaultdict(list)
    for r in rows:
        want = tokens(r["name"])
        if len(want) < 1:
            continue
        for (fname, path), have in funcs.items():
            if not have:
                continue
            shared = want & have
            if len(shared) < 2 and not (len(want) == 1 and shared):
                continue
            cover_row = len(shared) / float(len(want))
            cover_fn = len(shared) / float(len(have))
            if cover_row >= args.floor and cover_fn >= args.floor:
                matches[r["id"]].append(
                    (round((cover_row + cover_fn) / 2, 3), fname, path))

    nb = [r for r in rows if r["status"] == "NOT BUILT"]
    nb_hit = [r for r in nb if matches.get(r["id"])]
    print("NOT BUILT rows with a strict code candidate: %d of %d"
          % (len(nb_hit), len(nb)))
    print("=" * 74)
    by_cat = collections.Counter(r["category"] for r in nb_hit)
    for c, n in by_cat.most_common():
        total = sum(1 for r in nb if r["category"] == c)
        print("  %-44s %3d of %d" % (c[:44], n, total))
    print()
    print("THE CANDIDATES, best first per row")
    print("=" * 74)
    shown = 0
    for r in nb_hit:
        if shown >= args.show:
            print("  ... and %d more" % (len(nb_hit) - shown))
            break
        best = sorted(matches[r["id"]], reverse=True)[:2]
        print("  %-10s %-32s" % (r["id"], r["name"][:32]))
        for score, fname, path in best:
            print("        %.2f  %-38s %s" % (score, fname, path))
        shown += 1
    print()
    print("  These are files to OPEN, not statuses to set. The programme's")
    print("  'no algorithm at all' figure should be treated as unknown")
    print("  until each of these has been read and run.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
