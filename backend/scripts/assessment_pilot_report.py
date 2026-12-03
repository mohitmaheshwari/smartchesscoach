"""The assessment pilot funnel, by cohort, with gaps named as gaps.

Every number the brief of 2026-12-03 asks for: eligible players,
impressions, starts, first answers, completion by question number,
active response time, skips, abandonment, return engagement, evidence
collected and persisted, concept-understanding updates, and whether
coaching changed afterwards.

Two rules this script exists to keep:

  1. **Cohorts are separated.** Internal, reviewer, academy and
     ordinary players are counted apart. Mixed together, two test
     accounts and one reviewer look like a pilot.

  2. **Missing telemetry is never reported as zero engagement.** Where
     no event exists to answer a question, the line says NO TELEMETRY
     rather than printing a zero. On 2026-12-03 that distinction was
     the whole finding: the home diagnostic looked unused, and in fact
     `users.feature_flags.home_replay_diagnostic.enabled` was granted
     to two accounts out of 143 while 68 players were eligible.

Read-only. Run locally, never inside the prod backend container.
"""
from __future__ import annotations

import argparse
import collections
import io
import json
import os
import statistics
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8",
                              errors="replace")

# So the script works when run from anywhere, which is how it is run.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

MICRO = "micro_assessment"
COHORTS = ("ordinary", "academy", "reviewer", "internal", "unknown")


def classify(users_by_id, academy_child_ids, user_id):
    """Which cohort a player belongs to. Order matters: most specific first."""
    u = users_by_id.get(user_id) or {}
    email = str(u.get("email") or "")
    role = str(u.get("role") or "")
    if user_id in academy_child_ids or role == "student":
        return "academy"
    if u.get("is_reviewer") or role in ("super_admin", "admin"):
        return "reviewer"
    if email.endswith("@chessguru.ai"):
        return "internal"
    if not u:
        return "unknown"
    return "ordinary"


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None, help="write the report as JSON")
    args = ap.parse_args()

    uri = os.environ.get("CHESSGURU_RO_URI")
    if not uri:
        print("CHESSGURU_RO_URI is not set", file=sys.stderr)
        return 2
    from pymongo import MongoClient
    db = MongoClient(uri, serverSelectionTimeoutMS=30000)["chess_coach"]

    # ---- who is who ------------------------------------------------
    users_by_id = {}
    for u in db.users.find({}, {"_id": 0, "user_id": 1, "email": 1,
                                "role": 1, "is_reviewer": 1,
                                "feature_flags": 1}):
        users_by_id[u.get("user_id")] = u
    academy_child_ids = {
        d.get("child_user_id")
        for d in db.academy_students.find({}, {"_id": 0, "child_user_id": 1})
        if d.get("child_user_id")
    }
    cohort_of = {uid: classify(users_by_id, academy_child_ids, uid)
                 for uid in users_by_id}
    sizes = collections.Counter(cohort_of.values())

    out = {"generated": "2026-12-03", "cohort_sizes": dict(sizes)}
    print("=" * 68)
    print("COHORTS")
    print("=" * 68)
    for c in COHORTS:
        if sizes.get(c):
            print("  %-10s %4d players" % (c, sizes[c]))
    print("  %-10s %4d total" % ("ALL", sum(sizes.values())))

    # ---- 1. eligible players --------------------------------------
    # The home diagnostic's own gate: a destination_safety_exact fire.
    # It is the only detector with an opportunity count, so it is the
    # only eligibility we can actually compute today.
    print()
    print("=" * 68)
    print("1. ELIGIBLE PLAYERS  (a destination_safety_exact fire exists)")
    print("=" * 68)
    eligible = set(db.move_observations.distinct(
        "user_id", {"destination_safety_exact.fires": True}))
    by_cohort = collections.Counter(
        cohort_of.get(u, "unknown") for u in eligible)
    for c in COHORTS:
        if by_cohort.get(c):
            print("  %-10s %4d eligible" % (c, by_cohort[c]))
    print("  %-10s %4d eligible" % ("ALL", len(eligible)))
    out["eligible"] = {"total": len(eligible), "by_cohort": dict(by_cohort)}

    # ---- 2. enrolment: who COULD be shown anything ----------------
    print()
    print("=" * 68)
    print("2. ENROLMENT  (per-user flags that gate delivery)")
    print("=" * 68)
    flags = collections.defaultdict(collections.Counter)
    for uid, u in users_by_id.items():
        for name, cfg in (u.get("feature_flags") or {}).items():
            if (cfg or {}).get("enabled") is True:
                flags[name][cohort_of.get(uid, "unknown")] += 1
    if not flags:
        print("  no per-user enrolment flags are set on anybody")
    for name in sorted(flags):
        total = sum(flags[name].values())
        detail = ", ".join("%s %d" % (c, flags[name][c])
                           for c in COHORTS if flags[name].get(c))
        print("  %-34s %4d  (%s)" % (name, total, detail))
    out["enrolment"] = {k: dict(v) for k, v in flags.items()}
    print()
    print("  Delivery is gated by these. A player who is eligible but not")
    print("  enrolled is never shown anything, and that is a delivery")
    print("  result, not a player one.")

    # ---- 3. the micro-assessment funnel ---------------------------
    print()
    print("=" * 68)
    print("3. MICRO-ASSESSMENT FUNNEL")
    print("=" * 68)
    sessions = list(db.learning_sessions.find(
        {"lesson_type": MICRO}, {"_id": 0}))
    if not sessions:
        print("  NO SESSIONS YET -- the engine is built and nothing has been")
        print("  offered. Every line below would be a zero that means")
        print("  'not started', not 'nobody engaged'. Reporting it as")
        print("  NO TELEMETRY instead.")
        out["micro_funnel"] = "no sessions yet"
    else:
        out["micro_funnel"] = _funnel(sessions, cohort_of)

    # ---- 4. the surfaces that DID run -----------------------------
    print()
    print("=" * 68)
    print("4. THE SURFACES THAT DID RUN  (for comparison)")
    print("=" * 68)
    _legacy(db, cohort_of)

    # ---- 5. impressions, from product_events ----------------------
    print()
    print("=" * 68)
    print("5. IMPRESSIONS AND TELEMETRY COVERAGE")
    print("=" * 68)
    pe_users = set(db.product_events.distinct("user_id"))
    print("  players with ANY product_event : %d of %d"
          % (len(pe_users), len(users_by_id)))
    print("  eligible players with any event: %d of %d"
          % (len(pe_users & eligible), len(eligible)))
    print()
    print("  The funnel stages, and who can witness each:")
    print("    eligible / offered / response served / started / answered /")
    print("    completed  -- the server sees these.")
    print("    RENDERED                                -- only the CLIENT")
    print("    can witness this. A response served into a closed tab or a")
    print("    failed render is still 'served'. Where no acknowledged")
    print("    client event exists, rendering is UNKNOWN and is NOT")
    print("    inferred from 'served'.")
    print()
    for ev in ("assessment_offered", "assessment_response_served",
               "assessment_rendered", "assessment_started",
               "assessment_first_answer", "assessment_completed",
               "home_diagnostic_shown", "home_diagnostic_started",
               "home_diagnostic_completed", "game_review_prescription_served",
               "diagnostic_started", "diagnostic_completed"):
        rows = list(db.product_events.find({"event": ev},
                                           {"_id": 0, "user_id": 1}))
        if not rows:
            from services.product_event_log import CLIENT_WITNESSED_ONLY
            note = ("RENDERING UNKNOWN (only the client can witness it)"
                    if ev in CLIENT_WITNESSED_ONLY
                    else "NO TELEMETRY (event never recorded)")
            print("  %-36s %s" % (ev, note))
            continue
        us = {r.get("user_id") for r in rows}
        detail = collections.Counter(cohort_of.get(u, "unknown") for u in us)
        print("  %-36s %4d rows / %2d players  (%s)"
              % (ev, len(rows), len(us),
                 ", ".join("%s %d" % (c, detail[c])
                           for c in COHORTS if detail.get(c))))
    print("  %-36s NO TELEMETRY (no impression event exists)"
          % "board geometry entry card")
    out["telemetry_coverage"] = {
        "players_with_any_event": len(pe_users),
        "players_total": len(users_by_id),
        "eligible_with_any_event": len(pe_users & eligible),
    }

    # ---- 6. did evidence reach the profile? -----------------------
    print()
    print("=" * 68)
    print("6. EVIDENCE PERSISTED AND CONSUMED")
    print("=" * 68)
    uc = db.user_concept_understanding
    print("  user_concept_understanding rows : %d" % uc.estimated_document_count())
    from_assessment = uc.count_documents(
        {"$or": [{"source": {"$regex": "assessment|geometry|diagnostic"}},
                 {"lesson_type": {"$exists": True}}]})
    print("  rows traceable to an assessment : %d" % from_assessment)
    if from_assessment == 0:
        print("  -> no assessment evidence has ever reached the profile.")
    out["evidence_consumed"] = {"concept_rows": uc.estimated_document_count(),
                                "from_assessment": from_assessment}

    if args.out:
        with open(args.out, "w", encoding="utf-8", newline="\n") as fh:
            json.dump(out, fh, indent=1, ensure_ascii=False, default=str)
        print()
        print("wrote %s" % args.out)
    return 0


def _funnel(sessions, cohort_of):
    """Starts, first answers, completion by question number, time, skips."""
    agg = collections.defaultdict(lambda: collections.Counter())
    per_q = collections.defaultdict(collections.Counter)
    times = collections.defaultdict(list)
    returned = collections.defaultdict(set)
    seen_days = collections.defaultdict(set)

    for s in sessions:
        c = s.get("cohort") or cohort_of.get(s.get("user_id"), "unknown")
        uid = s.get("user_id")
        agg[c]["sessions"] += 1
        answered = 0
        for ev in s.get("events") or ():
            t = ev.get("event_type")
            if t == "item_offered":
                agg[c]["impressions"] += 1
            elif t == "item_skipped":
                agg[c]["skips"] += 1
            elif t == "answer_submitted":
                answered += 1
                agg[c]["answers"] += 1
                if answered == 1:
                    agg[c]["first_answers"] += 1
                if ev.get("evidence_eligible"):
                    agg[c]["evidence"] += 1
                if ev.get("active_ms") is not None:
                    try:
                        times[c].append(int(ev["active_ms"]))
                    except (TypeError, ValueError):
                        pass
                when = ev.get("occurred_at")
                if when:
                    seen_days[uid].add(str(when)[:10])
        per_q[c][answered] += 1
        if s.get("status") == "completed":
            agg[c]["completed"] += 1
    for uid, days in seen_days.items():
        if len(days) > 1:
            returned[cohort_of.get(uid, "unknown")].add(uid)

    out = {}
    for c in sorted(agg):
        a = agg[c]
        print("  %s:" % c)
        print("    sessions %d  impressions %d  started %d  first answers %d"
              % (a["sessions"], a["impressions"], a["answers"],
                 a["first_answers"]))
        print("    completed %d  skips %d  evidence-eligible answers %d"
              % (a["completed"], a["skips"], a["evidence"]))
        print("    answers per session: %s"
              % dict(sorted(per_q[c].items())))
        if times[c]:
            print("    active response time: median %d ms over %d answers"
                  % (statistics.median(times[c]), len(times[c])))
        else:
            print("    active response time: NO TELEMETRY")
        print("    players returning on a later day: %d" % len(returned[c]))
        out[c] = {**dict(a), "per_question": dict(per_q[c]),
                  "returned": len(returned[c]),
                  "median_active_ms":
                      statistics.median(times[c]) if times[c] else None}
    return out


def _legacy(db, cohort_of):
    """The surfaces with history, so the pilot has something to beat."""
    rows = list(db.diagnostic_sessions.find({}, {"_id": 0}))
    byc = collections.defaultdict(collections.Counter)
    for r in rows:
        c = cohort_of.get(r.get("user_id"), "unknown")
        byc[c]["sessions"] += 1
        byc[c][str(r.get("status") or "none")] += 1
        byc[c]["answers"] += len(r.get("attempts") or [])
    print("  diagnostic_sessions (the twenty-item form):")
    for c in sorted(byc):
        a = byc[c]
        print("    %-10s sessions %2d  answers %3d  complete %d"
              % (c, a["sessions"], a["answers"], a["complete"]))
    ls = collections.defaultdict(collections.Counter)
    for s in db.learning_sessions.find({}, {"_id": 0, "user_id": 1,
                                            "lesson_type": 1, "events": 1}):
        c = cohort_of.get(s.get("user_id"), "unknown")
        lt = s.get("lesson_type") or "none"
        ls[lt][c] += 1
    print("  learning_sessions by lesson_type and cohort:")
    for lt in sorted(ls):
        print("    %-34s %s" % (lt, dict(ls[lt])))


if __name__ == "__main__":
    raise SystemExit(main())
