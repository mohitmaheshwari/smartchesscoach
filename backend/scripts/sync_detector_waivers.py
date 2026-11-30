"""Keep data/detector_waivers.json in step with what is registered.

The conformance test requires that every catalogue row is either
registered on the bus or waived with a reason, and that the two sets do
not overlap. This script makes that true again after detectors are added,
so the bookkeeping is a command rather than a chore somebody forgets.

It only ever REMOVES waivers for rows that are now registered, and ADDS
waivers for rows that are in the catalogue and registered nowhere. It
never invents a reason for a row that already has one: an existing
waiver's text is preserved, because somebody may have written something
more useful than the generated default.

Run:  python scripts/sync_detector_waivers.py [--check]
--check exits non-zero instead of writing, for CI.
"""

import argparse
import csv
import io
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
sys.path.insert(0, BACKEND)

from services import detector_bus                              # noqa: E402
import services.detector_catalogue                             # noqa: E402,F401

CATALOGUE_CSV = os.path.join(BACKEND, "data", "detector_catalogue_v1.csv")
WAIVERS = os.path.join(BACKEND, "data", "detector_waivers.json")
ARTIFACT = os.path.join(os.path.dirname(BACKEND), "docs",
                        "detector_programme", "artifact_data.json")

REASON = {
    "runs": "served by an existing runner; needs an adapter registration",
    "confounded": "served by an existing runner; a named confound is open",
    "unproven": "code exists and is unvalidated; needs an adapter and a "
                "measurement",
    "prerequisite": "blocked on a named prerequisite recorded in the "
                    "catalogue",
    "board": "board-provable; algorithm not yet written",
    "definition": "needs an operational definition before an algorithm can "
                  "be written",
    "tablebase": "needs the tablebase oracle wired in",
    "downstream": "composite; waits on its input detectors",
    "product": "needs a product surface or data capture that does not exist",
}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true",
                    help="report drift and exit non-zero, write nothing")
    args = ap.parse_args()

    with io.open(CATALOGUE_CSV, encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    buckets = {}
    names = {}
    cats = {}
    if os.path.exists(ARTIFACT):
        for r in json.load(io.open(ARTIFACT, encoding="utf-8"))["detectors"]:
            buckets[r["id"]] = r.get("bucket") or "board"
            names[r["id"]] = r["name"]
            cats[r["id"]] = r["category"]

    catalogue = [r["detector_id"] for r in rows]
    for r in rows:
        names.setdefault(r["detector_id"], r.get("detector", ""))
        cats.setdefault(r["detector_id"], r.get("category", ""))

    registered = set(detector_bus.registered_ids())
    existing = {}
    if os.path.exists(WAIVERS):
        for w in json.load(io.open(WAIVERS, encoding="utf-8"))["waivers"]:
            existing[w["id"]] = w

    out = []
    for did in catalogue:
        if did in registered:
            continue
        prev = existing.get(did)
        if prev:
            out.append(prev)                 # keep whatever was written
            continue
        bucket = buckets.get(did, "board")
        out.append({
            "id": did,
            "name": names.get(did, ""),
            "category": cats.get(did, ""),
            "bucket": bucket,
            "reason": REASON.get(bucket, "not yet implemented"),
        })

    freed = sorted(set(existing) - {w["id"] for w in out})
    added = sorted({w["id"] for w in out} - set(existing))

    print("catalogue %d   registered %d   waived %d   total %d"
          % (len(catalogue), len(registered), len(out),
             len(registered) + len(out)))
    if freed:
        print("  now registered, waiver dropped (%d): %s"
              % (len(freed), ", ".join(freed[:12])))
    if added:
        print("  newly waived (%d): %s" % (len(added), ", ".join(added[:12])))
    if len(registered) + len(out) != len(catalogue):
        print("  MISMATCH: a row is both registered and waived, or missing")
        return 2

    if args.check:
        drift = bool(freed or added)
        if drift:
            print("  waiver file is OUT OF DATE; run without --check")
        return 1 if drift else 0

    io.open(WAIVERS, "w", encoding="utf-8").write(
        json.dumps({"generated": "2026-11-30", "waivers": out},
                   ensure_ascii=False, indent=1))
    print("  wrote %s" % os.path.relpath(WAIVERS, BACKEND))
    print()
    print("  coverage is now %d of %d. Raise COVERAGE_FLOOR in"
          % (len(registered), len(catalogue)))
    print("  tests/test_detector_catalogue_conformance.py to %d."
          % len(registered))
    return 0


if __name__ == "__main__":
    sys.exit(main())
