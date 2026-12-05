"""What the behavioural half of the detector catalogue actually says today.

Mohit, 2026-12-05: "give me the live page first, so I can see which all
behavioral detectors are built".

There was no such page. `/admin/detector-review` rules on one move-level
claim at a time against a board; nothing showed the BUILD STATE of the 56
behavioural rows, and nothing served the catalogue at all. That is how "29
built" stayed a number in a chat log instead of a thing anybody could look
at.

Two sources, deliberately split:

  * names, sentences, status and blockers are read LIVE from
    `data/conditioned_rate_definitions.py` and the live detector registry,
    so this page cannot drift from the code the way a status document does.
    If a row is registered, this page says so because the registry says so.

  * the measured numbers come from a dated snapshot,
    `data/behaviour_calibration_2026_12_05.json`, because measuring them
    took a 64-player pass over prod and must not run on a request. The
    snapshot carries its own date, method and caveats, and the page shows
    them, so a reader can never mistake a December measurement for today's.

Read-only. No DB, no engine, no writes.
"""
from __future__ import annotations

import json
import logging
import os
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends

from routes.auth import get_current_user

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/admin/behaviour", tags=["Admin Behaviour"])

CATEGORY = {
    "CG-01": "Confidence and opponent-dependent behavior",
    "CG-02": "Impulsiveness and patience",
    "CG-03": "Pressure handling and resilience",
    "CG-04": "Tilt, consistency and session behavior",
}

# What each status means in one line a non-engineer can read. The keys are
# the STATUS values declared in conditioned_rate_definitions.py; a status
# that appears there and not here shows as itself rather than being hidden.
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

_SNAPSHOT_NAME = "behaviour_calibration_2026_12_05.json"


def _snapshot() -> Dict[str, Any]:
    """The dated measurement, or an empty shell if it is missing.

    A missing snapshot must NOT take the page down: the build state is the
    half that matters and it comes from the code, not from here.
    """
    path = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "data", _SNAPSHOT_NAME)
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except Exception as exc:                                  # noqa: BLE001
        logger.warning("behaviour calibration snapshot unreadable: %s", exc)
        return {"rows": {}, "measured_on": None, "calibration": {},
                "decomposition": {}, "caveats": [], "method": None}


def _definitions() -> List[Any]:
    import data.conditioned_rate_definitions as D
    return [r for r in D.ROWS if r.detector_id.startswith(tuple(CATEGORY))]


def _registry_ids() -> set:
    try:
        import services.detector_catalogue            # noqa: F401
        from services import detector_bus as bus
        return set(bus.registry().keys())
    except Exception as exc:                                  # noqa: BLE001
        logger.warning("detector registry unavailable: %s", exc)
        return set()


@router.get("/detectors")
async def behaviour_detectors(_user: dict = Depends(get_current_user)
                              ) -> Dict[str, Any]:
    """Every behavioural row, what it claims, and whether it is built."""
    snap = _snapshot()
    snap_rows = snap.get("rows") or {}
    registered = _registry_ids()

    rows: List[Dict[str, Any]] = []
    for d in _definitions():
        rid = d.detector_id
        m = (snap_rows.get(rid) or {})
        measured = m.get("measured") or None
        rows.append({
            "id": rid,
            "name": d.name,
            "sentence": d.sentence,
            "category": CATEGORY[rid[:5]],
            "status": d.status,
            "status_plain": STATUS_PLAIN.get(d.status, d.status),
            "built": rid in registered,
            "blocker": d.blocker or None,
            "confound": getattr(d, "confound", None) or None,
            "slice": d.slice_key, "baseline": d.baseline_key,
            "metric": d.metric_key,
            "measured": measured,
            "separates_players": bool((measured or {}).get("admitted")),
            "trait_beyond_accuracy": bool(m.get("trait_real")),
            "cluster": m.get("cluster"),
        })

    rows.sort(key=lambda r: r["id"])
    built = [r for r in rows if r["built"]]
    separating = [r for r in rows if r["separates_players"]]
    return {
        "measured_on": snap.get("measured_on"),
        "method": snap.get("method"),
        "caveats": snap.get("caveats") or [],
        "calibration": snap.get("calibration") or {},
        "decomposition": snap.get("decomposition") or {},
        "status_plain": STATUS_PLAIN,
        "totals": {
            "rows": len(rows),
            "built": len(built),
            "not_built": len(rows) - len(built),
            "separates_players": len(separating),
            "independent_signals":
                (snap.get("decomposition") or {}).get("independent_signals"),
            "impossible": sum(1 for r in rows if r["status"] == "DATA"),
        },
        "categories": sorted({r["category"] for r in rows}),
        "rows": rows,
    }
