"""What algorithms exist in this codebase, and is anything calling them?

WHY. queen_fork was written on 2026-09-21, worked correctly, and was wired
to nothing for ten weeks: absent from the runner's registry and absent from
the shape catalogue, so it never fired once. It was not found by measuring
anything. It would have been found by this script in a second.

So before building new algorithms, find the ones already built and dark.

The check is deliberately crude and mechanical: every function whose name
looks like a detector or prover, and whether its name appears anywhere else
in the backend outside its own file and the tests. A function nothing names
is either dead or unwired, and both are worth a human look. Crude is the
point -- it runs in seconds over the whole tree and needs no judgement.
"""

import argparse
import ast
import collections
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)

PREFIXES = ("detect_", "prove_", "verify_", "find_", "is_", "classify_",
            "build_", "check_")
INTERESTING = ("detect_", "prove_")

SKIP_DIRS = {".venv", "__pycache__", "node_modules", ".git", "tests",
             "scripts"}


def py_files(root):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for f in filenames:
            if f.endswith(".py"):
                yield os.path.join(dirpath, f)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--all-prefixes", action="store_true",
                    help="every prefix, not just detect_/prove_")
    args = ap.parse_args()
    wanted = PREFIXES if args.all_prefixes else INTERESTING

    defs = {}          # name -> (file, lineno)
    sources = {}       # file -> text
    for path in py_files(BACKEND):
        try:
            text = open(path, encoding="utf-8", errors="replace").read()
        except OSError:
            continue
        sources[path] = text
        try:
            tree = ast.parse(text)
        except SyntaxError:
            continue
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                if node.name.startswith(wanted) and not node.name.startswith("_"):
                    defs.setdefault(node.name, (path, node.lineno))

    print("functions named like a detector or prover: %d" % len(defs))
    print()

    dark = []
    for name, (path, line) in sorted(defs.items()):
        refs = 0
        where = set()
        pat = re.compile(r"\b%s\b" % re.escape(name))
        for p, text in sources.items():
            if p == path:
                # a reference inside its own file still counts as wiring
                # only if it is not the definition line itself
                n = len(pat.findall(text)) - 1
                if n > 0:
                    refs += n
                    where.add(p)
                continue
            n = len(pat.findall(text))
            if n:
                refs += n
                where.add(p)
        if refs == 0:
            dark.append((name, path, line))

    print("NEVER NAMED ANYWHERE ELSE IN backend/ (excluding tests, scripts)")
    print("These are built and dark, or dead. queen_fork looked exactly")
    print("like this before 2026-11-30.")
    print("-" * 74)
    if not dark:
        print("  none")
    by_file = collections.defaultdict(list)
    for name, path, line in dark:
        by_file[os.path.relpath(path, BACKEND)].append((name, line))
    for f in sorted(by_file):
        print("  %s" % f)
        for name, line in sorted(by_file[f]):
            print("      %-44s :%d" % (name, line))
    print()
    print("  %d of %d are named nowhere else" % (len(dark), len(defs)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
