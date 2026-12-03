"""Keep data/detector_waivers.json in step with what is registered.

The conformance test requires that every catalogue row is either
registered on the bus or waived with a reason, and that the two sets do
not overlap. This script makes that true again after detectors are added,
so the bookkeeping is a command rather than a chore somebody forgets.

It only ever REMOVES waivers for rows that are now registered, and ADDS
waivers for rows that are in the catalogue and registered nowhere.

A REASON COMES FROM THE MOST SPECIFIC SOURCE THERE IS. The bucket
sentences below are a last resort, and on 2026-12-01 they were what 306
of 309 waived rows were showing -- nine sentences shared between them,
only three naming anything specific to the row. One of them was wrong
about its own location: CG-01-02 read "blocked on a named prerequisite
recorded in the catalogue" while the catalogue has five columns and
cannot record a prerequisite, and the real blocker ("move_activity_class:
nothing stored says whether a move is active or passive") sat in
data/conditioned_rate_definitions.py.

Precedence, most specific first:

  1. a reason already in the file that is NOT one of the generated
     bucket sentences -- somebody wrote it, so it stands
  2. the row's `blocker` in data/conditioned_rate_definitions.py, which
     names the one missing primitive
  3. the row's reconciled `blocker` in data/detector_requirements.py,
     which names the binding dependency for the 72 rows that used to
     fall through to the bucket sentence
  4. the scene's `blocked` or `out_of_scope` note in
     data/behaviour_sim_spec.json
  5. the bucket sentence

On 2026-12-03 the bucket sentence "needs an operational definition
before an algorithm can be written" was showing on 53 rows, and 19 more
were waived as needing a product surface that does not exist. All 72
have a section in docs/detector_programme/active_diagnostic_pack, and
53 of those sections carry the whole operational contract -- canonical
FIRE, MUST NOT FIRE, denominator, exclusions and a validation lead. The
last-resort sentence had been read as a finding. It is not one.

Each waiver records `reason_source`, because a reason you cannot trace
is the thing this is fixing.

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


def _specific_reasons():
    """{detector_id: (reason, source)} from the files that hold the real
    blockers. Nothing here invents text."""
    out = {}
    try:
        from data.conditioned_rate_definitions import ROWS
        for row in ROWS:
            blocker = (getattr(row, "blocker", None) or "").strip()
            if blocker:
                out[row.detector_id] = (
                    " ".join(blocker.split()),
                    "data/conditioned_rate_definitions.py: blocker")
    except Exception:                                          # noqa: BLE001
        pass
    # The 2026-12-03 reconciliation. These rows used to fall through to
    # the bucket sentence below, which asserted that nobody had defined
    # them -- while the Active Diagnostic Pack held a full operational
    # contract for 53 of them. Each record names the binding dependency
    # instead. A row covered here is never definition-blocked.
    try:
        from data.detector_requirements import REQUIREMENTS
        for req in REQUIREMENTS:
            if req.detector_id in out:
                continue        # a measured engine blocker is more specific
            out[req.detector_id] = (
                " ".join(req.blocker.split()),
                "data/detector_requirements.py: reconciled blocker")
    except Exception:                                          # noqa: BLE001
        pass
    spec_path = os.path.join(BACKEND, "data", "behaviour_sim_spec.json")
    if os.path.exists(spec_path):
        try:
            spec = json.load(io.open(spec_path, encoding="utf-8"))
            for scene in spec.get("scenes") or ():
                did = scene.get("id")
                if not did or did in out:
                    continue       # the definitions file is more specific
                for key in ("blocked", "out_of_scope"):
                    note = (scene.get(key) or "").strip()
                    if note:
                        out[did] = (" ".join(note.split()),
                                    "data/behaviour_sim_spec.json: %s" % key)
                        break
        except Exception:                                      # noqa: BLE001
            pass
    return out


#: The generated sentences, so an existing reason can be told from one
#: somebody wrote by hand.
_GENERATED = frozenset(REASON.values()) | {"not yet implemented"}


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

    specific = _specific_reasons()
    out = []
    upgraded = []
    for did in catalogue:
        if did in registered:
            continue
        prev = existing.get(did)
        bucket = (prev or {}).get("bucket") or buckets.get(did, "board")
        name = (prev or {}).get("name") or names.get(did, "")
        category = (prev or {}).get("category") or cats.get(did, "")

        hit = specific.get(did)

        # 1. a hand-written reason stands -- but ONLY where no source file
        # holds a blocker for the row. Until 2026-12-03 a reason in this
        # file beat the source it had been copied from, so correcting a
        # blocker in data/conditioned_rate_definitions.py changed nothing
        # here: fourteen rows kept saying "the clock is not stored" after
        # the source was corrected to say it is. A file that cannot be
        # refreshed from its source is not a cache, it is a second truth.
        if prev and prev.get("reason") not in _GENERATED and not hit:
            row = dict(prev)
            row.setdefault("reason_source", "written in this file")
            out.append(row)
            continue

        # 2 and 3. the files that hold the real blocker.
        if hit:
            reason, source = hit
            if prev and prev.get("reason") != reason:
                upgraded.append(did)
            out.append({"id": did, "name": name, "category": category,
                        "bucket": bucket, "reason": reason,
                        "reason_source": source})
            continue

        # 4. the bucket sentence, and it says so.
        out.append({
            "id": did, "name": name, "category": category,
            "bucket": bucket,
            "reason": REASON.get(bucket, "not yet implemented"),
            "reason_source": "generated from the bucket; no specific "
                             "blocker is recorded anywhere",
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
    if upgraded:
        print("  reason upgraded from the bucket sentence to the real "
              "blocker (%d)" % len(upgraded))
    generic = [w for w in out
               if w.get("reason_source", "").startswith("generated")]
    print("  reasons by source: %d specific, %d still generic"
          % (len(out) - len(generic), len(generic)))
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
