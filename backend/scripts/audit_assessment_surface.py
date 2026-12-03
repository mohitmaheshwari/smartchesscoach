"""Audit the one assessment surface that exists, against prod.

Mohit's questions, in his order:
  offered / started / completed / where abandoned / how long /
  what evidence persisted / did it update the profile / did it change
  later coaching / was it independently useful or a duplicate of games.

The point of asking prod rather than reasoning about it: "nobody
completes it" has at least three causes that look identical from the
code -- never offered (feature flag off), offered and abandoned, or
completed with the telemetry not written. Only the event rows separate
them, and `events[]` carries an event_type per step, so abandonment has
a location.

Read-only. Run locally, never in the prod backend container.
"""
from __future__ import annotations

import collections
import io
import json
import os
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8",
                              errors="replace")

LESSON = "board_geometry"


def main() -> int:
    uri = os.environ.get("CHESSGURU_RO_URI")
    if not uri:
        print("CHESSGURU_RO_URI is not set", file=sys.stderr)
        return 2
    from pymongo import MongoClient
    db = MongoClient(uri, serverSelectionTimeoutMS=30000)["chess_coach"]

    out: dict = {"generated": "2026-12-03", "lesson_type": LESSON}

    names = set(db.list_collection_names())
    print("learning_sessions present: %s" % ("learning_sessions" in names))
    if "learning_sessions" not in names:
        print("\nNo learning_sessions collection exists in prod at all.")
        print("That is 'never ran', not 'nobody finished'.")
        out["verdict"] = "collection absent"
        _write(out)
        return 0

    ls = db.learning_sessions
    total_all = ls.count_documents({})
    total = ls.count_documents({"lesson_type": LESSON})
    print("learning_sessions rows: %d total, %d with lesson_type=%s"
          % (total_all, total, LESSON))
    by_type = collections.Counter(
        d.get("lesson_type") or "(none)"
        for d in ls.find({}, {"_id": 0, "lesson_type": 1}))
    print("  lesson_type breakdown: %s" % dict(by_type.most_common(12)))
    out["rows_total"] = total_all
    out["rows_this_lesson"] = total
    out["by_lesson_type"] = dict(by_type)

    if total == 0:
        print("\nZero sessions for this lesson. Nothing was ever started,")
        print("so no completion rate exists to interpret.")
        out["verdict"] = "zero sessions"
        _write(out)
        return 0

    # ---- started / completed, per unique player ---------------------
    users = sorted({d.get("user_id") for d in
                    ls.find({"lesson_type": LESSON}, {"_id": 0, "user_id": 1})})
    done_users = sorted({d.get("user_id") for d in
                         ls.find({"lesson_type": LESSON, "status": "completed"},
                                 {"_id": 0, "user_id": 1})})
    status = collections.Counter(
        d.get("status") or "(none)"
        for d in ls.find({"lesson_type": LESSON}, {"_id": 0, "status": 1}))
    print()
    print("unique players who STARTED : %d" % len(users))
    print("unique players who COMPLETED a session: %d" % len(done_users))
    print("sessions by status: %s" % dict(status.most_common()))
    out["players_started"] = len(users)
    out["players_completed"] = len(done_users)
    out["sessions_by_status"] = dict(status)

    # ---- where they stop -------------------------------------------
    # The last event_type of an unfinished session is the abandonment
    # point; the count of answer_submitted events is how far they got.
    last_event = collections.Counter()
    answers = collections.Counter()
    hints = 0
    reveals = 0
    eligible = 0
    rejected = collections.Counter()
    durations = []
    independent_passed = 0
    per_stage = collections.Counter()
    per_stage_correct = collections.Counter()

    cur = ls.find({"lesson_type": LESSON},
                  {"_id": 0, "status": 1, "events": 1, "created_at": 1,
                   "completed_at": 1, "independent_passed": 1,
                   "items": 1, "current_index": 1, "module_id": 1})
    modules = collections.Counter()
    for s in cur:
        ev = s.get("events") or []
        modules[s.get("module_id") or "(none)"] += 1
        if ev:
            last_event[(s.get("status"), ev[-1].get("event_type"))] += 1
        n_ans = 0
        for e in ev:
            t = e.get("event_type")
            if t == "answer_submitted":
                n_ans += 1
                st = e.get("stage") or "(none)"
                per_stage[st] += 1
                if e.get("result") == "correct":
                    per_stage_correct[st] += 1
                if e.get("evidence_eligible"):
                    eligible += 1
                else:
                    rejected[e.get("rejection_reason") or "(none)"] += 1
            elif t == "hint_requested":
                hints += 1
            elif t == "item_revealed":
                reveals += 1
        answers[n_ans] += 1
        if s.get("independent_passed"):
            independent_passed += 1
        a, b = s.get("created_at"), s.get("completed_at")
        if a and b:
            try:
                durations.append((b - a).total_seconds())
            except Exception:                                  # noqa: BLE001
                pass

    print()
    print("modules attempted: %s" % dict(modules.most_common()))
    print()
    print("ABANDONMENT POINT -- (status, last event recorded):")
    for (st, t), n in last_event.most_common():
        print("  %-10s %-20s %d" % (st, t, n))
    print()
    print("answers submitted per session (how far they got):")
    for n_ans, n in sorted(answers.items()):
        print("  %d answers : %d sessions" % (n_ans, n))
    med = None
    if answers:
        flat = []
        for k, v in answers.items():
            flat.extend([k] * v)
        flat.sort()
        med = flat[len(flat) // 2]
        print("  median answers per session: %d" % med)
    print()
    print("hints requested: %d   items revealed: %d" % (hints, reveals))
    print("answers by stage (correct/total): %s"
          % {k: "%d/%d" % (per_stage_correct[k], v)
             for k, v in per_stage.most_common()})
    print()
    print("EVIDENCE PERSISTED: %d evidence_eligible answers" % eligible)
    print("  rejected, by recorded reason: %s" % dict(rejected.most_common()))
    print("sessions with independent_passed=True: %d" % independent_passed)
    if durations:
        durations.sort()
        print("completion time: median %.0fs, min %.0fs, max %.0fs (n=%d)"
              % (durations[len(durations) // 2], durations[0], durations[-1],
                 len(durations)))
    out.update({
        "abandonment": {"%s|%s" % k: v for k, v in last_event.items()},
        "answers_per_session": {str(k): v for k, v in answers.items()},
        "median_answers": med,
        "hints": hints, "reveals": reveals,
        "evidence_eligible_answers": eligible,
        "evidence_rejected": dict(rejected),
        "independent_passed_sessions": independent_passed,
        "modules": dict(modules),
        "completion_seconds_median":
            durations[len(durations) // 2] if durations else None,
    })

    # ---- did it update the profile? --------------------------------
    # The consumer is concept mastery. If evidence never reached it,
    # the assessment is a dead end regardless of completion.
    for coll, q in (("user_concept_understanding", {}),
                    ("concept_mastery", {}),
                    ("user_concept_mastery", {})):
        if coll in names:
            n = db[coll].count_documents(q)
            geo = db[coll].count_documents(
                {"$or": [{"lesson_type": LESSON},
                         {"source": {"$regex": "geometry"}},
                         {"concept_id": {"$regex": "geometry|knight_shared|"
                                                   "pawn_fork|diagonal_lines|"
                                                   "rank_file"}}]})
            print()
            print("%s: %d rows, %d referencing this lesson or its modules"
                  % (coll, n, geo))
            out.setdefault("consumers", {})[coll] = {"rows": n, "geometry": geo}

    _write(out)
    return 0


def _write(out: dict) -> None:
    path = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "assessment_surface_audit.json")
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(out, fh, indent=1, ensure_ascii=False, default=str)
    print()
    print("wrote %s" % path)


if __name__ == "__main__":
    raise SystemExit(main())
