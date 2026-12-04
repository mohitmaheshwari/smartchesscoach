"""Build the detector board's data file from the live registry.

WHY THIS EXISTS. The board at claude.ai/artifact/QC6ybMic8Ng4b5pgwbYDmN
carried a hand-written status per row. Hand-written status goes stale the
moment work lands: on 2026-12-01 it still read "351 no algorithm yet"
while 147 rows were registered and running. A number nobody recomputes
is a number nobody can trust.

So the board's statuses are now DERIVED, every one of them:

  registered on the bus  -> its authorisation grade from detector_quality
                            (caption / plan / shadow / disabled), plus its
                            scope and what it needs to run
  not registered         -> its waiver bucket and the waiver's own reason

The prose columns -- the catalogue's FIRE and MUST NOT FIRE clauses, and
my plain-English reading of each row -- are not derivable and are carried
across from the previous file. Everything else is computed here.

Run:  python scripts/build_detector_board.py [--out PATH] [--prev PATH]
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from datetime import date
from typing import Any, Dict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

CATALOGUE = "data/detector_catalogue_v1.csv"
WAIVERS = "data/detector_waivers.json"

# What each derived status means, shown on the board itself so nobody has
# to read this file to know what a chip is claiming.
STATUS_MEANING = {
    # Corrected 2026-12-04. This used to read "allowed to speak to a player",
    # which conflated two different gates: the GRADE, and whether the
    # detector's output has ever been checked (`runtime_validated`).
    # is_authorized requires BOTH. All five CAPTION rows today are
    # runtime-unvalidated, so caption grade and zero delivery coexist, and
    # the old wording made that impossible to see. Read `reaches_player`.
    "CAPTION": "Registered and caption-grade. NOT necessarily speaking: "
               "is_authorized also requires that the detector's output has "
               "been checked (runtime_validated). Read reaches_player.",
    "PLAN": "Registered and allowed to shape a training plan.",
    "SHADOW": "Registered and running: it records what it finds, and is "
              "not allowed to say it yet.",
    "DISABLED": "Registered, and switched off at the gate.",
    "WAIVED": "Not registered. The waiver names what it is waiting on.",
}


def _load_catalogue(root: str) -> Dict[str, Dict[str, str]]:
    path = os.path.join(root, CATALOGUE)
    with open(path, encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    out = {}
    for r in rows:
        out[r["detector_id"].strip()] = {
            "id": r["detector_id"].strip(),
            "category": (r["category"] or "").strip(),
            "name": (r["detector"] or "").strip(),
            "fire": (r["fire_or_qualifying_observation"] or "").strip(),
            "never": (r["must_not_fire"] or "").strip(),
        }
    return out


def _load_prev(path: str) -> Dict[str, Dict[str, Any]]:
    """The previous file, for the prose that cannot be derived."""
    if not path or not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        j = json.load(fh)
    return {d["id"]: d for d in j.get("detectors", [])}


def build(root: str, prev_path: str) -> Dict[str, Any]:
    from services import detector_bus as bus
    import services.detector_catalogue  # noqa: F401  (registers everything)
    from services import detector_quality as dq
    from services import detector_evidence as de

    # ─── PRODUCTION, now that production and this script agree. ────────────
    #
    # History, because this is the second time the board's status has been
    # wrong and both ways were instructive:
    #
    # 1. It was hand-written, and went stale.
    # 2. It was derived -- but this script called de.install() before reading
    #    any grade, and install() was called by this script and by tests and
    #    NOWHERE in the live application. So the 43 measurements granted
    #    grades inside the board builder and inside no running process, and
    #    the board printed "12 CAPTION -- allowed to speak to a player" for
    #    detectors that were shadow in production. A board reporting a status
    #    that exists only in the script drawing the board is worse than a
    #    hand-written one, because it looks derived.
    #
    # Fixed properly on 2026-12-04 by wiring the evidence where it belongs:
    # `services/detector_catalogue.py` installs it at import, so every
    # process that can use the bus has applied the measurements for it --
    # the app, the analysis workers, the derivers and this script alike.
    # The import on the next line is therefore what grants the grades, and
    # the explicit de.install() below is idempotent and kept only so this
    # file still says out loud what it depends on.
    #
    # `status_if_measurements_installed` and `install_gap` are kept because
    # the published board and its tests read them, and because the gap can
    # re-open: if someone removes the catalogue's install call, these two
    # fields are where it becomes visible instead of silent.
    prod_grade: Dict[str, str] = {}
    prod_speaks: Dict[str, bool] = {}
    for did_, spec_ in bus.registry().items():
        qid = spec_.quality_id
        prod_grade[qid] = getattr(dq.get_authorization(qid).grade, "value",
                                  "shadow").upper()
        prod_speaks[qid] = dq.is_authorized(qid, dq.QualitySurface.CAPTION)

    de.install()

    catalogue = _load_catalogue(root)
    prev = _load_prev(prev_path)

    with open(os.path.join(root, WAIVERS), encoding="utf-8") as fh:
        waivers = {w["id"]: w for w in json.load(fh)["waivers"]}

    registry = bus.registry()
    measured = {m.quality_id: m for m in de.MEASUREMENTS}
    # A grade from the hand-written table is a person's decision; a grade
    # from a measurement is a number. The board must never blur the two.
    explicit = set(dq.explicit_authorizations())

    detectors = []
    for did in sorted(catalogue):
        row = dict(catalogue[did])
        old = prev.get(did, {})
        row["reading"] = old.get("reading", "")

        spec = registry.get(did)
        if spec is not None:
            auth = dq.get_authorization(spec.quality_id)
            installed = getattr(auth.grade, "value", str(auth.grade)).upper()
            installed = installed if installed in STATUS_MEANING else "SHADOW"
            # Production: no install() runs there, so this is what the gate
            # actually answers for a player today.
            live = prod_grade.get(spec.quality_id, "SHADOW")
            row["status"] = live if live in STATUS_MEANING else "SHADOW"
            row["status_if_measurements_installed"] = installed
            row["reaches_player"] = bool(prod_speaks.get(spec.quality_id))
            if installed != row["status"]:
                row["install_gap"] = (
                    "A measurement on file would make this %s, but nothing in "
                    "the running app installs it: detector_evidence.install() "
                    "is called only by this build script and by tests, so the "
                    "gate answers %s for a player."
                    % (installed.lower(), row["status"].lower())
                )
            else:
                row["install_gap"] = ""
            row["bucket"] = "wired"
            row["scope"] = spec.scope
            row["quality_id"] = spec.quality_id
            row["needs"] = sorted(spec.needs)
            row["algorithm"] = spec.fn.__module__ + "." + spec.fn.__name__

            if spec.quality_id in explicit:
                row["grade_source"] = "decided by hand in detector_quality, " \
                                      "not measured here"
            elif spec.quality_id in measured:
                row["grade_source"] = "bought with the measurement below"
            else:
                row["grade_source"] = "no grade on record, so it falls to " \
                                      "shadow (fail-closed)"

            m = measured.get(spec.quality_id)
            if m is not None:
                bits = ["%s, n=%d" % (m.label_set, m.n)]
                if m.recall is not None:
                    bits.append("recall %.1f%%" % (100 * m.recall))
                if m.false_positive_rate is not None:
                    bits.append("false positives %.1f%% on %s (n=%d)"
                                % (100 * m.false_positive_rate,
                                   m.control_label_set, m.control_n or 0))
                else:
                    bits.append("NO negative control, so it stays shadow")
                row["evidence"] = "; ".join(bits)
            else:
                row["evidence"] = ""

            if row["status"] == "SHADOW":
                row["blocker"] = ("Runs. Not yet allowed to speak: it needs "
                                  "recall >= 95% on n >= 200 outside labels "
                                  "AND a measured false-positive rate.")
            else:
                row["blocker"] = "Runs, and is authorised for " + \
                                 row["status"].lower() + "."
            if spec.needs & {"multipv", "tablebase"}:
                row["blocker"] += (" Needs an engine or the tablebase, so it "
                                   "skips in the nightly pipeline, which "
                                   "carries no engine handle.")
            row["note"] = old.get("note", "")
            row["confound"] = old.get("confound", "")
        else:
            w = waivers.get(did)
            row["status"] = "WAIVED"
            row["bucket"] = w["bucket"] if w else "unknown"
            row["blocker"] = w["reason"] if w else \
                "neither registered nor waived -- the conformance test " \
                "should have caught this"
            row["scope"] = ""
            row["quality_id"] = ""
            row["needs"] = []
            row["algorithm"] = ""
            row["evidence"] = ""
            row["grade_source"] = ""
            row["status_if_measurements_installed"] = "WAIVED"
            row["reaches_player"] = False
            row["install_gap"] = ""
            row["note"] = old.get("note", "")
            row["confound"] = old.get("confound", "")

        detectors.append(row)

    cats, seen = [], set()
    for d in detectors:
        if d["category"] not in seen:
            seen.add(d["category"])
            cats.append(d["category"])

    registered = sum(1 for d in detectors if d["bucket"] == "wired")
    return {
        "generated": date.today().isoformat(),
        "generated_by": "backend/scripts/build_detector_board.py",
        "registered": registered,
        "waived": len(detectors) - registered,
        # The only number on this board that means a player is told
        # something. Everything else counts work, not delivery.
        "reaches_a_player": sum(1 for d in detectors if d.get("reaches_player")),
        "blocked_by_install_gap": sum(1 for d in detectors if d.get("install_gap")),
        "caption_grade_but_output_never_checked": sum(
            1 for d in detectors
            if d["status"] == "CAPTION" and not d.get("reaches_player")),
        "detectors": detectors,
        "categories": cats,
        "status_meaning": STATUS_MEANING,
    }


def main() -> int:
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=os.path.join(root, "data",
                                                  "detector_board.json"))
    ap.add_argument("--prev", default="")
    args = ap.parse_args()

    os.chdir(root)
    board = build(root, args.prev)

    with open(args.out, "w", encoding="utf-8") as fh:
        json.dump(board, fh, indent=1, ensure_ascii=False)

    counts: Dict[str, int] = {}
    for d in board["detectors"]:
        counts[d["status"]] = counts.get(d["status"], 0) + 1
    print("wrote %s" % args.out)
    print("  %d registered, %d waived, %d total"
          % (board["registered"], board["waived"],
             len(board["detectors"])))
    for k in sorted(counts, key=lambda k: -counts[k]):
        print("  %-9s %3d" % (k.lower(), counts[k]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
