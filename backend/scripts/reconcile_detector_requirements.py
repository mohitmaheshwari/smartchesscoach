"""Reconcile the 72 fallback-sentence rows against the Active Diagnostic Pack.

Why this exists: until today 72 catalogue rows were waived with the
sentence "needs an operational definition before an algorithm can be
written". That sentence is the LAST RESORT entry in
scripts/sync_detector_waivers.py, emitted when no specific blocker is
recorded anywhere -- and it was read as a factual claim that nobody had
defined these concepts. The repository contains a 355 KB specification
with a section for every one of them, so the claim was false.

This generates backend/data/detector_requirements.py: one record per
row naming its REAL remaining requirement, classified into the seven
types, derived from the pack's own declared dependencies crossed with
what prod and the repo were measured to hold on 2026-12-03.

Nothing here invents a definition. Where the pack declares a dependency
the row keeps it; the only judgement added is the measured availability
of each dependency, which is recorded beside it.
"""
from __future__ import annotations

import collections
import io
import json
import os
import re
import sys

sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8",
                              errors="replace")

HERE = os.path.dirname(os.path.abspath(__file__))
BACKEND = os.path.dirname(HERE)
REPO = os.path.dirname(BACKEND)
PACK = os.path.join(REPO, "docs", "detector_programme", "active_diagnostic_pack")
SPEC = os.path.join(PACK, "308_ROW_BUILD_AND_DIAGNOSTIC_SPEC.md")
GRPB = os.path.join(PACK, "prior_resolution",
                    "02_GROUP_B_OPERATIONAL_DEFINITIONS.md")
WAIVERS = os.path.join(BACKEND, "data", "detector_waivers.json")
OUT = os.path.join(BACKEND, "data", "detector_requirements.py")

DEPTOK = ("BOARD", "Q", "TACT", "MATE", "TH", "ACT", "STRUCT", "H", "OPP",
          "TB", "OPEN", "CLOCK", "DIFF", "RISK", "PLAN", "AS", "AG")

# ---------------------------------------------------------------------
# Measured availability of each dependency token, 2026-12-03.
# "available" means a caller can rely on it for a stored move today.
# Every verdict below was checked, and the check is named, because the
# pack's own table is explicit that a listed helper name is not evidence
# that the contract behind it is met.
# ---------------------------------------------------------------------
AVAIL = {
    "BOARD": ("available",
              "python-chess plus services/position_facts.py and "
              "services/board_facts.py"),
    "TACT": ("available",
             "services/tactic_event_facts.py, line_motif_geometry.py and "
             "shape_detectors.py; fork and skewer provers already measured "
             "against independent Lichess theme labels"),
    "MATE": ("available",
             "mate_info is stored on 9.4 per cent of our-side moves and the "
             "named mate provers were measured on 2026-12-02"),
    "TH": ("available",
           "services/board_facts.py threat helpers; the threat line already "
           "ships on the review page"),
    "STRUCT": ("available", "services/pawn_structure_facts.py"),
    "H": ("available",
          "services/player_game_sequence.py already fills session index, "
          "gap before, wins and losses before"),
    "ACT": ("partial",
            "position_facts and the shape_detectors simulate_ helpers exist, "
            "but no activity measure is calibrated against alternatives"),
    "PLAN": ("partial",
             "services/geometry_plans.py find_plans nominates objectives; "
             "nothing records viability, progress, completion or "
             "invalidation"),
    "AG": ("partial",
           "the conditioned-rate engine does matched two-group comparisons "
           "with a banded binomial, but has no trend-over-time and no "
           "multi-bucket curve"),
    "Q": ("wiring",
          "candidates are stored on 14 of 24,574 analyses, 0.1 per cent of "
          "our-side moves, all from one day in November; MultiPV itself is "
          "already used in five places under coach_play, including "
          "teaching/candidate_generator.py, so this is a wiring and "
          "backfill job and not a new primitive"),
    "CLOCK": ("loader",
              "the clock is stored -- 98 per cent of PGNs carry a per-move "
              "clock comment -- and the loader does not read it into "
              "MoveFacts"),
    "OPP": ("absent",
            "opponent replies are evaluated on 0.1 per cent of our-side "
            "moves; stored engine rows hold no opponent truth"),
    "TB": ("absent",
           "no Syzygy files are installed and stored rows record the exact "
           "endgame probe as disabled"),
    "OPEN": ("absent",
             "no opening identity was imported for the Lichess games, so "
             "there is no personal exposure graph to compare against"),
    "DIFF": ("research",
             "a human move probability is stored on 5.1 per cent of moves "
             "and the dominant recorded reason is a Maia fallback; the "
             "rating-conditioned model is not calibrated, and deriving "
             "difficulty from the resulting error is forbidden"),
    "RISK": ("research",
             "needs a calibrated prospective risk distribution, which needs "
             "DIFF and Q first"),
    "AS": ("never_offered",
           "the assessment engine exists with a versioned event model, and "
           "only three accounts have ever submitted a single answer while "
           "54 players hold shadow rows that were computed and never shown"),
}

# Which of the seven requirement classes a token's state implies.
CLASS_FOR_STATE = {
    "available": None,
    "partial": "shared_primitive",
    "wiring": "data_capture",
    "loader": "data_capture",
    "absent": "data_capture",
    "research": "shared_primitive",
    "never_offered": "assessment",
}

# The binding constraint, worst first: the blocker sentence names this one.
SEVERITY = ["research", "never_offered", "absent", "wiring", "loader",
            "partial", "available"]


def sections(path):
    t = io.open(path, encoding="utf-8").read()
    out = {}
    hits = list(re.finditer(r"^#{2,4}\s+(CG-\d\d-\d\d)\b(.*)$", t, re.M))
    for k, m in enumerate(hits):
        end = hits[k + 1].start() if k + 1 < len(hits) else len(t)
        out[m.group(1)] = t[m.start():end]
    return out


def main() -> int:
    waivers = json.load(io.open(WAIVERS, encoding="utf-8"))["waivers"]
    names = {w["id"]: w["name"] for w in waivers}
    cats = {w["id"]: w["category"] for w in waivers}
    # The target set must NOT be read only from the waiver file, because
    # this script rewrites the reasons in it: on a second run the rows it
    # already fixed no longer match their old sentence and would silently
    # drop out. The first run of 2026-12-03 did exactly that and cut 72
    # rows to 19. So the set is every row already reconciled, plus any row
    # still showing one of the two sentences this reconciliation replaces.
    already = []
    try:
        sys.path.insert(0, os.path.join(BACKEND))
        from data.detector_requirements import REQUIREMENTS as _prev
        already = [r.detector_id for r in _prev]
    except Exception:                                          # noqa: BLE001
        pass
    target = sorted(set(already) | {
        w["id"] for w in waivers
        if "needs an operational definition" in w["reason"]
        or "needs a product surface or data capture" in w["reason"]
        or w["id"] == "CG-22-11"})

    S, G = sections(SPEC), sections(GRPB)
    recs = []
    tally = collections.Counter()
    per_token = collections.Counter()

    for did in target:
        body = S.get(did, "") + "\n" + G.get(did, "")
        m = re.search(r"dependencies\s+([A-Z/,\s]+)\)", body)
        deps = sorted({p for p in re.split(r"[,/\s]+", m.group(1))
                       if p in DEPTOK}) if m else []
        route = None
        mr = re.search(r"\*\*Evidence route:\*\*\s*([A-Z_ /]+)", body)
        if mr:
            route = mr.group(1).strip()
        # The training rows declare a route instead of dependency tokens.
        # TRAINING and HYBRID both require the assessment surface: HYBRID
        # pairs it with game evidence, it does not replace it.
        if not deps and route in ("TRAINING", "HYBRID"):
            deps = ["AS"]
        # "accepted" means the pack carries the whole operational contract,
        # not merely a FIRE line. The denominator is the field that decides
        # it: without one there is no measurable unit, so the row keeps a
        # canonical definition but not yet an operational one.
        contract = ("accepted"
                    if ("Canonical FIRE" in body
                        and "Canonical MUST NOT FIRE" in body
                        and "**Denominator:**" in body
                        and "**Exclusion:**" in body)
                    else "unit_undefined")

        classes = ["contract_accepted"] if contract == "accepted" else []
        for d in deps:
            c = CLASS_FOR_STATE[AVAIL[d][0]]
            if c and c not in classes:
                classes.append(c)
            per_token[d] += 1
        if contract != "accepted":
            # The pack names the concept but leaves the eligible unit open.
            # That is a real, narrow decision -- not a missing definition.
            classes.append("unit_decision")
        classes.append("detector")
        classes.append("validation")
        # A row on either of these routes cannot produce a finding until
        # observations accumulate, however good its code is.
        if route in ("LONGITUDINAL", "TRAINING", "HYBRID"):
            classes.append("longitudinal")

        states = {d: AVAIL[d][0] for d in deps}
        binding = None
        for s in SEVERITY:
            hit = [d for d in deps if states.get(d) == s]
            if hit:
                binding = (s, sorted(hit))
                break
        if binding is None and route == "LONGITUDINAL":
            blocker = ("no dependency is missing; the row cannot report "
                       "anything until outcomes for the same players "
                       "accumulate over time, and the contract forbids "
                       "publishing a number before it is calibrated on "
                       "players it was not fitted to")
        elif binding is None:
            blocker = ("every dependency this row declares is already "
                       "available; what is missing is the detector itself "
                       "and its validation")
        else:
            s, toks = binding
            blocker = "%s: %s" % ("/".join(toks), AVAIL[toks[0]][1])

        for c in classes:
            tally[c] += 1
        recs.append({
            "detector_id": did, "name": names.get(did, ""),
            "category": cats.get(did, ""), "deps": deps, "route": route,
            "contract": contract, "classes": classes, "blocker": blocker,
        })

    print("reconciled %d rows" % len(recs))
    print()
    print("requirement classes (a row may carry several):")
    for k, v in tally.most_common():
        print("  %-20s %3d" % (k, v))
    print()
    print("binding constraint, by dependency token:")
    bind = collections.Counter(r["blocker"].split(":")[0] for r in recs)
    for k, v in bind.most_common():
        print("  %-14s %3d   (%s)" % (k, v, AVAIL.get(k.split("/")[0], ("?",))[0]))
    print()
    ready = [r for r in recs if r["blocker"].startswith("every dependency")]
    print("rows whose declared dependencies are ALL available today: %d" % len(ready))
    for r in ready:
        print("   %-10s %s" % (r["detector_id"], r["name"]))

    _emit(recs)
    print()
    print("wrote %s" % OUT)
    return 0


def _emit(recs) -> None:
    head = '''"""What each reconciled catalogue row actually still needs.

Generated by the 2026-12-03 reconciliation of the rows that were waived
with the sentence "needs an operational definition before an algorithm
can be written". That sentence is the last-resort bucket text in
scripts/sync_detector_waivers.py and it was false: every one of these
rows has a section in docs/detector_programme/active_diagnostic_pack
giving its canonical FIRE, its MUST NOT FIRE, a build definition, a
denominator, exclusions and a validation lead.

Each record names the row's real remaining requirement instead. The
classes are the seven from the reconciliation brief:

  contract_accepted  the operational definition in the pack is sufficient
  shared_primitive   a measurement primitive several rows share is missing
                     or uncalibrated
  assessment         needs the assessment surface to actually reach players
  data_capture       the field or the backfill is missing, not the idea
  detector           the definition is sufficient and the code is unwritten
  validation         needs measuring against independent labels
  longitudinal       cannot produce a finding until observations accumulate

`blocker` names the single binding dependency and the evidence for its
state, because a reason you cannot trace is what this file is fixing.
A row here is NOT definition-blocked; do not restore that wording.
"""

from dataclasses import dataclass, field
from typing import List, Optional


@dataclass(frozen=True)
class Requirement:
    detector_id: str
    name: str
    category: str
    contract: str                 # "accepted" or "ambiguous"
    classes: List[str]            # the seven requirement types
    deps: List[str]               # dependency tokens the pack declares
    route: Optional[str]          # MOVE/PLAYER route or TRAINING/LONGITUDINAL
    blocker: str                  # the binding constraint, with evidence


REQUIREMENTS: List[Requirement] = [
'''
    body = []
    for r in recs:
        body.append(
            "    Requirement(\n"
            "        detector_id=%r,\n"
            "        name=%r,\n"
            "        category=%r,\n"
            "        contract=%r,\n"
            "        classes=%r,\n"
            "        deps=%r,\n"
            "        route=%r,\n"
            "        blocker=(%s),\n"
            "    ),\n" % (r["detector_id"], r["name"], r["category"],
                          r["contract"], r["classes"], r["deps"], r["route"],
                          _wrap(r["blocker"])))
    tail = ''']


BY_ID = {r.detector_id: r for r in REQUIREMENTS}


def blocker_for(detector_id: str) -> Optional[str]:
    """The recorded requirement, for scripts/sync_detector_waivers.py."""
    r = BY_ID.get(detector_id)
    return r.blocker if r else None
'''
    with io.open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(head + "".join(body) + tail)


def _wrap(s: str, width: int = 66) -> str:
    words, lines, cur = s.split(), [], ""
    for w in words:
        if len(cur) + len(w) + 1 > width:
            lines.append(cur)
            cur = w
        else:
            cur = (cur + " " + w).strip()
    if cur:
        lines.append(cur)
    return "\n".join("            %r" % ln if i else "%r" % ln
                     for i, ln in enumerate(
                         [ln + " " for ln in lines[:-1]] + lines[-1:]))


if __name__ == "__main__":
    raise SystemExit(main())
