"""Read the detector bus's stored output back out, for the game story.

WHY THIS FILE EXISTS
--------------------
The 523-row catalogue in `data/detector_catalogue_v1.csv` is registered on
`services.detector_bus` and it RUNS: `move_observation_deriver._run_detector_bus`
calls every registered detector on every stored move and writes the verdicts
to `move_observations.detectors` as `{fired, skipped, errors}`.

Measured on read-only prod, 2026-12-04:

    observations carrying a `detectors` field   14,371 of ~798,335  (1.8%)
    distinct detector ids that have ever fired  95
    total fires recorded                        66,714

And measured the same day, by grepping every .py under backend/ outside
tests and scripts: **nothing reads that field.** Not one caller. The bus was
a write-only pipeline. The player path is `game_story._moment_from`, which
reads `missed_pattern` + `subtype` and synthesises `gap:<pattern>:<subtype>`;
it has never looked at `detectors`. A sample row from prod makes the gap
concrete -- `detectors.fired = ["CG-07-12", "CG-14-14"]` on a move whose
`missed_pattern` and `subtype` are both null.

So the whole catalogue could not reach a player at ANY grade. Promotion was
never the blocker, and neither was `detector_evidence.install()`: wiring that
flips exactly 7 ids to caption, of which 4 have ever fired, 168 times
between them. This file is the read that was missing.

WHAT IT WILL AND WILL NOT CLAIM
-------------------------------
Fail-closed on three conditions, every one of which must hold:

  1. the detector fired on this move (it is in `detectors.fired`);
  2. `is_authorized(quality_id, CAPTION)` -- the gate still rules, so a
     shadow detector stays as silent through this path as through any other;
  3. `pattern_catalog.json` can name the subtype in English. Names live
     there and nowhere else: this module invents no player-facing text, so
     adding a detector's English stays one edit in one file, and an
     unnamed detector is hidden rather than shown as an id.

It claims NEGATIVES only -- a thing the player missed or allowed. A payload
that does not say so plainly (`outcome == "missed"`, or a `took` flag that
is False) produces nothing. A bus fire is not evidence that a player did
something WELL, and guessing the polarity would put praise on a blunder.

It is also consulted ONLY when the observation carries no
`missed_pattern`/`subtype` of its own, which is what keeps it from
duplicating the eight detectors that already speak. If `missed_mate`
classified the move, that is the sentence the player gets; CG-09-01 saying
"mate in one" about the same move never arrives.
"""

from __future__ import annotations

from typing import Any, Dict, Mapping, Optional, Tuple

# A bus claim carries no MEASURED severity -- nothing in the catalogue has
# earned a severity scale, only a grade. So it ranks as "worth saying" and
# deliberately below a proved critical gap moment (rank 3), which means a
# detector arriving through this path can never outrank the older system on
# a move where both have something to say.
BUS_CLAIM_STRENGTH = 2

# Payload keys that state the player MISSED the thing. Checked explicitly
# rather than by truthiness over the whole payload: `mate_in` is a depth,
# and reading any non-empty payload as a mistake would caption every
# position that merely CONTAINED a pattern.
_MISSED_OUTCOMES = ("missed", "allowed", "lost")

_MAP: Optional[Dict[str, Tuple[str, str]]] = None


def _catalogue_map() -> Dict[str, Tuple[str, str]]:
    """detector_id -> (quality_id, subtype), built once per process.

    Importing the catalogue registers 222 detectors, so it is done lazily
    and cached: a story rebuild must not pay for it twice, and a story
    rebuild on a process that never sees a bus fire must not pay at all.
    """
    global _MAP
    if _MAP is None:
        built: Dict[str, Tuple[str, str]] = {}
        try:
            import services.detector_catalogue  # noqa: F401
            from services import detector_bus as bus

            for did, spec in bus.registry().items():
                qid = str(spec.quality_id)
                built[str(did)] = (qid, qid.split(":")[-1])
        except Exception:  # noqa: BLE001
            # An import failure must not take the story down with it. No map
            # means no bus claims, which is the same as today's behaviour.
            built = {}
        _MAP = built
    return _MAP


def _says_missed(payload: Any) -> bool:
    """Does this payload plainly state the player missed or allowed it?"""
    if not isinstance(payload, Mapping):
        return False
    outcome = str(payload.get("outcome") or "").strip().lower()
    if outcome in _MISSED_OUTCOMES:
        return True
    # `took` is the mate-depth detectors' word for "the player played it".
    # Present and false is a miss; absent says nothing either way, and
    # absent must not be read as false.
    if "took" in payload:
        return not bool(payload.get("took"))
    return False


def _english(subtype: str) -> Optional[str]:
    """The short name from pattern_catalog, or None to stay silent."""
    try:
        from services.pattern_catalog import get_pattern

        entry = get_pattern(subtype) or {}
    except Exception:  # noqa: BLE001
        return None
    name = entry.get("human_name")
    return str(name) if name else None


def bus_claim(observation: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The one bus fire on this move that may be shown, or None.

    Returns the three things `_moment_from` cannot derive for itself: the
    label id, the quality_id the gate will be asked about again downstream,
    and the English name.
    """
    if observation.get("subtype") or observation.get("missed_pattern"):
        # The older system already has a sentence for this move. Deferring
        # here is what makes this path additive rather than competing.
        return None

    fired = ((observation.get("detectors") or {}) or {}).get("fired") or {}
    if not isinstance(fired, Mapping) or not fired:
        return None

    try:
        from services.detector_quality import QualitySurface, is_authorized
    except Exception:  # noqa: BLE001
        return None

    mapping = _catalogue_map()
    candidates = []
    for detector_id, payload in fired.items():
        pair = mapping.get(str(detector_id))
        if not pair:
            continue
        quality_id, subtype = pair
        if not _says_missed(payload):
            continue
        try:
            if not is_authorized(quality_id, QualitySurface.CAPTION):
                continue
        except Exception:  # noqa: BLE001
            continue
        name = _english(subtype)
        if not name:
            continue
        candidates.append((str(detector_id), quality_id, subtype, name))

    if not candidates:
        return None

    # Sorted by detector_id for a stable answer. There is no severity order
    # among bus fires to sort by -- saying so here is cheaper than a made-up
    # ranking that would look authoritative. In practice the authorised set
    # is the mate shapes, which do not co-occur on one move.
    candidates.sort(key=lambda c: c[0])
    detector_id, quality_id, subtype, name = candidates[0]
    return {
        "detector_id": detector_id,
        "quality_id": quality_id,
        "label_id": subtype,
        "display_name": name,
        "strength": BUS_CLAIM_STRENGTH,
    }
