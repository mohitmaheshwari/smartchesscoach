"""The whole detector catalogue, and what each of the 523 rows actually does.

Mohit, 2026-12-05: "give me the live page first, so I can see which all
behavioral detectors are built" -- then, "but we had 523 detectors, right?"

Both true, and the second is why this serves the WHOLE catalogue rather than
the behavioural slice. Measured the same day: 523 catalogue rows, 222 built,
and **12 of those 222 are allowed to say anything to a player**. The other
210 are built and muted. That number had never been on a page, which is
exactly how it stayed at 210.

Four sources, kept apart on purpose so none can quietly stand in for another:

  * `data/detector_catalogue_v1.csv` -- the 523 rows: id, category, name, the
    firing condition and the must-not-fire clause. The contract.
  * the live detector registry -- whether a runner is registered at all, its
    scope (move / player / composite) and its quality id. Read live, so this
    page cannot claim something exists after it is deleted.
  * `services/detector_quality.grade_for()` -- shadow, caption or plan. Built
    and shadow means it runs and nobody ever hears it.
  * `data/conditioned_rate_definitions.py` for the 8 families it covers --
    the one-sentence definition and the NAMED blocker when a row does not
    run; plus the dated measurement snapshot for the behavioural rows.

Read-only. No DB, no engine, no writes.
"""
from __future__ import annotations

import csv
import json
import logging
import os
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends

from routes.auth import get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin/detectors", tags=["Admin Detectors"])

_DATA = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
_CATALOGUE = "detector_catalogue_v1.csv"
_SNAPSHOT = "behaviour_calibration_2026_12_05.json"

# What each status in conditioned_rate_definitions.py means in one line a
# non-engineer can read. A status not listed here shows as itself.
STATUS_PLAIN = {
    "READY": "Built. Runs on real games today.",
    "OBSERVATION": "Built, but reports a number rather than ever accusing "
                   "the player of anything.",
    "PRIMITIVE": "Not built. Needs one chess judgement we do not compute.",
    "SESSION": "Not built. Needs a unit of analysis the engine lacks "
               "(a game or a session, not a move).",
    "LOADER": "Not built, but the data IS in prod -- only the loader does "
              "not read it yet.",
    "DATA": "Not built, and not buildable: the data was never captured.",
    "COMPOSITE": "Not built. Waits on other rows.",
    "EPISODE": "Not built. Runs on the episode engine, which exists.",
}

GRADE_PLAIN = {
    "shadow": "Runs, but nothing it says ever reaches a player.",
    "caption": "Allowed to write a line on a game review.",
    "plan": "Allowed to drive a training plan.",
}


def _catalogue() -> List[Dict[str, str]]:
    path = os.path.join(_DATA, _CATALOGUE)
    with open(path, "r", encoding="utf-8-sig", newline="") as fh:
        return [r for r in csv.DictReader(fh) if (r.get("detector_id") or "").strip()]


def _snapshot() -> Dict[str, Any]:
    """The dated behavioural measurement. Missing must not take the page down."""
    try:
        with open(os.path.join(_DATA, _SNAPSHOT), "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception as exc:                                  # noqa: BLE001
        logger.warning("behaviour calibration snapshot unreadable: %s", exc)
        return {}


def _registry() -> Dict[str, Any]:
    try:
        import services.detector_catalogue            # noqa: F401
        from services import detector_bus as bus
        return dict(bus.registry())
    except Exception as exc:                                  # noqa: BLE001
        logger.warning("detector registry unavailable: %s", exc)
        return {}


def _definitions() -> Dict[str, Any]:
    try:
        import data.conditioned_rate_definitions as D
        return {r.detector_id: r for r in D.ROWS}
    except Exception as exc:                                  # noqa: BLE001
        logger.warning("conditioned-rate definitions unavailable: %s", exc)
        return {}


def _grade(quality_id: Optional[str]) -> Optional[str]:
    if not quality_id:
        return None
    try:
        from services import detector_quality as dq
        g = dq.grade_for(quality_id)
        return str(getattr(g, "value", g))
    except Exception:                                         # noqa: BLE001
        return None


@router.get("")
async def detector_catalogue(_user: dict = Depends(get_current_user)
                             ) -> Dict[str, Any]:
    """Every catalogue row: what it claims, whether it is built, whether it
    may speak, and -- for the behavioural rows -- whether it was measured to
    separate real players."""
    cat = _catalogue()
    reg = _registry()
    defs = _definitions()
    snap = _snapshot()
    snap_rows = snap.get("rows") or {}

    rows: List[Dict[str, Any]] = []
    for c in cat:
        rid = c["detector_id"].strip()
        spec = reg.get(rid)
        d = defs.get(rid)
        m = snap_rows.get(rid) or {}
        measured = m.get("measured") or None
        quality_id = getattr(spec, "quality_id", None) if spec else None
        grade = _grade(quality_id)
        rows.append({
            "id": rid,
            "family": rid[:5],
            "category": (c.get("category") or "").strip(),
            # The catalogue's own name is the contract; the registry's name
            # is what the code called it. They agree today, and if they ever
            # diverge the catalogue wins here and the page shows both.
            "name": (c.get("detector") or "").strip(),
            "registry_name": getattr(spec, "name", None) if spec else None,
            "fires_when": (c.get("fire_or_qualifying_observation") or "").strip() or None,
            "must_not_fire": (c.get("must_not_fire") or "").strip() or None,
            "built": spec is not None,
            "scope": getattr(spec, "scope", None) if spec else None,
            "quality_id": quality_id,
            "grade": grade,
            "grade_plain": GRADE_PLAIN.get(grade or "", None),
            "can_speak": grade in ("caption", "plan"),
            "sentence": getattr(d, "sentence", None) if d else None,
            "status": getattr(d, "status", None) if d else None,
            "status_plain": STATUS_PLAIN.get(getattr(d, "status", "") or "",
                                             None) if d else None,
            "blocker": (getattr(d, "blocker", None) or None) if d else None,
            "confound": (getattr(d, "confound", None) or None) if d else None,
            "measured": measured,
            "separates_players": bool((measured or {}).get("admitted")),
            "cluster": m.get("cluster"),
        })

    rows.sort(key=lambda r: r["id"])
    families: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        f = families.setdefault(r["family"], {
            "family": r["family"], "category": r["category"],
            "rows": 0, "built": 0, "can_speak": 0})
        f["rows"] += 1
        f["built"] += 1 if r["built"] else 0
        f["can_speak"] += 1 if r["can_speak"] else 0

    return {
        "measured_on": snap.get("measured_on"),
        "method": snap.get("method"),
        "caveats": snap.get("caveats") or [],
        "calibration": snap.get("calibration") or {},
        "decomposition": snap.get("decomposition") or {},
        "status_plain": STATUS_PLAIN,
        "grade_plain": GRADE_PLAIN,
        "totals": {
            "rows": len(rows),
            "built": sum(1 for r in rows if r["built"]),
            "not_built": sum(1 for r in rows if not r["built"]),
            "can_speak": sum(1 for r in rows if r["can_speak"]),
            "built_but_mute": sum(1 for r in rows
                                  if r["built"] and not r["can_speak"]),
            "by_scope": {
                s: sum(1 for r in rows if r["scope"] == s)
                for s in ("move", "player", "composite")
            },
            "behaviour_rows": sum(1 for r in rows
                                  if r["family"] in ("CG-01", "CG-02",
                                                     "CG-03", "CG-04")),
            "separates_players": sum(1 for r in rows if r["separates_players"]),
            "independent_signals":
                (snap.get("decomposition") or {}).get("independent_signals"),
        },
        "families": [families[k] for k in sorted(families)],
        "rows": rows,
    }
