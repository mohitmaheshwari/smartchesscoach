"""Check every authored lesson line the app serves (traps.json and the endgame
theory tree) against the engine.  Never edits a lesson file.

    python scripts/validate_lesson_lines.py --engine /usr/local/bin/stockfish-avx2 --jobs 4

--write-evidence refreshes data/lesson_line_evidence.json and
data/lesson_lines_review.json, which the test reads: a line edited after its last passing engine check fails the test.
"""

from __future__ import annotations

import argparse
import json
import shlex
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import chess.engine

BACKEND_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND_DIR))

from services.lesson_line_validation import (  # noqa: E402
    CAUTIONARY_NOTE,
    DEFENDER_CLEAR_CP,
    EVIDENCE_PATH,
    GAMBIT_NOTE,
    GRADED_DEPTH,
    OPENING_PHASE_LAST_MOVE,
    OPENING_REPLY_MAX_CP,
    REVIEW_PATH,
    WIN_CP,
    all_lines,
    evidence_record,
    grade_line,
    open_engine,
)


def _work(args):
    names, engine_cmd, depth, threads = args
    wanted = set(names)
    lines = [l for l in all_lines() if f"{l.source}:{l.key}" in wanted]
    engine = open_engine(shlex.split(engine_cmd), threads=threads)
    engine_name = engine.id.get("name", "engine")
    limit = chess.engine.Limit(depth=depth)
    out = {}
    try:
        for line in lines:
            graded = grade_line(line, engine, limit)
            out[f"{line.source}:{line.key}"] = (
                graded, evidence_record(line, graded, depth, engine_name))
    finally:
        engine.quit()
    return engine_name, out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--engine", required=True, help="engine command line")
    # Defaults to the graded depth.  Pass another only to investigate a line,
    # never to re-decide one: see GRADED_DEPTH in lesson_line_validation.
    parser.add_argument("--depth", type=int, default=GRADED_DEPTH)
    parser.add_argument("--jobs", type=int, default=1)
    parser.add_argument("--threads", type=int, default=1,
                        help="engine threads per job; 1 keeps the scores repeatable")
    parser.add_argument("--only", default="", help="substring filter on source:key")
    parser.add_argument("--out", default="", help="write the full report as JSON")
    parser.add_argument("--write-evidence", action="store_true")
    args = parser.parse_args()

    names = [f"{l.source}:{l.key}" for l in all_lines() if args.only in f"{l.source}:{l.key}"]
    chunks = [names[i::args.jobs] for i in range(args.jobs)]
    results, engine_name = {}, "engine"
    with ProcessPoolExecutor(max_workers=args.jobs) as pool:
        for engine_name, part in pool.map(
                _work, [(c, args.engine, args.depth, args.threads) for c in chunks if c]):
            results.update(part)

    report = {"engine": engine_name, "depth": args.depth, "lines": {}}
    evidence = {"engine": engine_name, "depth": args.depth, "lines": {}}
    total_fail = 0
    for name in names:
        graded, record = results[name]
        report["lines"][name] = graded
        evidence["lines"][name] = record
        total_fail += len(graded["failures"])
        print(f"{'FAIL' if graded['failures'] else 'ok':4} {name}  "
              f"failures={len(graded['failures'])} review={len(graded['review'])}")
        for f in graded["failures"]:
            print(f"     #{f.get('index')} {f.get('side', '')} {f.get('role', '')} {f.get('phase', '')} "
                  f"{f.get('move')} -> {f['problem']}: best {f.get('engine_best')} ({f.get('best')}), "
                  f"played ({f.get('played')}), loss {f.get('loss_cp')} | {f.get('fen_before')}")

    failing = sum(1 for v in report["lines"].values() if v["failures"])
    print(f"\n{len(names)} lines, {failing} failing, {total_fail} failures")
    if args.out:
        Path(args.out).write_text(json.dumps(report, indent=1), encoding="utf-8")
    if args.write_evidence:
        EVIDENCE_PATH.write_text(json.dumps(evidence, indent=1, sort_keys=True) + "\n", encoding="utf-8")
        review = {
            "about": ("Lesson moves a person should read: student moves losing 51-149 cp, "
                      "bait moves in trap lines, gambit/trick moves, explained opponent deviations, "
                      f"opponent setup moves up to move {OPENING_PHASE_LAST_MOVE} within "
                      f"{OPENING_REPLY_MAX_CP} cp of the engine's best. "
                      "Served; not failures. Written by scripts/validate_lesson_lines.py."),
            "engine": engine_name,
            "depth": args.depth,
            "thresholds": {"student_hard_loss_cp": 150, "opening_reply_max_cp": OPENING_REPLY_MAX_CP,
                           "opening_phase_last_move": OPENING_PHASE_LAST_MOVE},
            "method_choices": [
                (f"gambit_trick: a trap move that loses engine score is served when the side that springs "
                 f"the trap ends the line at +{WIN_CP} cp or better, or mates. {GAMBIT_NOTE}. "
                 f"The +{WIN_CP}-or-mate bar is a method choice, for the reviewer."),
                (f"cautionary: the other half of the same rule. A gambit the lesson teaches as unsound, with "
                 f"the defender's refutation shown, is served when the data says \"cautionary\": true AND the "
                 f"line ends with the defender at +{DEFENDER_CLEAR_CP} cp or better AND the defender never "
                 f"drops below 0 from the gambit move on AND no forced mate appears. {CAUTIONARY_NOTE}. "
                 f"The flag is an authored human decision, never read from the lesson's prose; each item "
                 f"carries who decided. For the reviewer."),
            ],
            "items": [item for name in names for item in report["lines"][name]["review"]],
        }
        REVIEW_PATH.write_text(json.dumps(review, indent=1) + "\n", encoding="utf-8")
    return 1 if total_fail else 0


if __name__ == "__main__":
    raise SystemExit(main())
