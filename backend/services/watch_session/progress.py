"""Where a Watch game is while it is being prepared, and about how long is left.

Mohit 2026-12-08: "when i click watch with coach button on the site, it does not
really do anything ... It should show progress or ETA". The card said "usually
ready in a few minutes" whatever was happening, including when the worker on
the PC was switched off and nothing was happening at all.

The worker reports each step on the queue row (stage, stage_at, plies, stops)
and stamps watch_worker {"_id": "pc"}.last_pass_at on every pass. The estimate
uses the time past builds took (seconds per position read, seconds per stop
written), so it moves with the machine rather than a constant.
"""
from __future__ import annotations

from datetime import datetime, timezone
from statistics import median
from typing import Any, Dict, Iterable, Optional

# Before any build has been timed (measured 2026-12-07: 3.5-5.3 s a position, 47-91 s a stop).
DEFAULT_SECONDS_PER_POSITION = 4.0
DEFAULT_SECONDS_PER_STOP = 60.0
DEFAULT_PLIES = 80
DEFAULT_STOPS = 2
SAVE_SECONDS = 20
MIN_PLY = 12            # positions before this are not read (picker.MIN_PLY)
# A pass stamps the worker on claim and on every step. Longer than the slowest
# step seen (an 8-minute read) plus one interval, so a long build never reads as "off".
OFFLINE_AFTER_S = 20 * 60

# Where each step sits on the bar. Reading is the long part.
BAR = {"waiting": (0.0, 0.08), "reading": (0.08, 0.72), "writing": (0.72, 0.96), "saving": (0.96, 0.99)}


def _ts(value: Any) -> Optional[datetime]:
    if not value:
        return None
    try:
        t = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def rates(history: Iterable[Dict[str, Any]]) -> Dict[str, float]:
    """Median seconds per position read and per stop written, from built sessions."""
    per_pos, per_stop = [], []
    for s in history:
        counts, secs = s.get("counts") or {}, s.get("seconds") or {}
        if counts.get("positions") and secs.get("engine"):
            per_pos.append(float(secs["engine"]) / counts["positions"])
        if counts.get("stops") and secs.get("writer"):
            per_stop.append(float(secs["writer"]) / counts["stops"])
    return {"position": median(per_pos) if per_pos else DEFAULT_SECONDS_PER_POSITION,
            "stop": median(per_stop) if per_stop else DEFAULT_SECONDS_PER_STOP}


def predict(plies: int, worker: Optional[Dict[str, Any]], speed: Dict[str, float], ahead: int,
            now: Optional[datetime] = None, ready_stops: Optional[int] = None) -> Dict[str, Any]:
    """About how long a game nobody has pressed yet would take, if pressed now.

    2026-12-09, Mohit: "an option to see games watch with coach directly on site with
    ETA". The same parts as estimate(): the wait for the worker's next look, the builds
    ahead of it, then reading this game's positions and writing its stops."""
    row = {"status": "queued", "plies": plies, "ready_stops": ready_stops}
    out = estimate(row, worker, speed, ahead, now=now)
    if ready_stops is not None:
        return {"worker_online": out["worker_online"], "eta_seconds": out["eta_seconds"]}
    one = speed["position"] * DEFAULT_PLIES + speed["stop"] * DEFAULT_STOPS + SAVE_SECONDS
    mine = speed["position"] * max(0, int(plies or DEFAULT_PLIES) - MIN_PLY) + speed["stop"] * DEFAULT_STOPS + SAVE_SECONDS
    return {"worker_online": out["worker_online"], "eta_seconds": int(out["eta_seconds"] - one + mine)}


def estimate(row: Dict[str, Any], worker: Optional[Dict[str, Any]], speed: Dict[str, float],
             ahead: int, now: Optional[datetime] = None) -> Dict[str, Any]:
    """row: the watch_queue row (status queued or running). worker: the watch_worker doc.

    Returns {stage, worker_online, eta_seconds (None when past the estimate), fraction}.
    """
    now = now or datetime.now(timezone.utc)
    worker = worker or {}
    every = float(worker.get("every_s") or 300)
    last_pass = _ts(worker.get("last_pass_at"))
    stage_at = _ts(row.get("stage_at")) or _ts(row.get("started_at"))
    seen = max([t for t in (last_pass, stage_at) if t], default=None)
    online = bool(seen) and (now - seen).total_seconds() < OFFLINE_AFTER_S

    one_build = speed["position"] * DEFAULT_PLIES + speed["stop"] * DEFAULT_STOPS + SAVE_SECONDS
    if row.get("status") != "running":
        stage = "waiting"
        next_pass = max(0.0, ((last_pass - now).total_seconds() + every) if last_pass else every)
        # A pass that is still running (building another game) finishes before it takes ours.
        # A game whose engine half is done (ready_stops) only has its words left.
        ready = row.get("ready_stops")
        mine = one_build if ready is None else speed["stop"] * ready + SAVE_SECONDS
        eta = next_pass + ahead * one_build + mine
        return {"stage": stage, "worker_online": online, "eta_seconds": int(eta),
                "fraction": BAR["waiting"][0] + 0.02}

    stage = row.get("stage") or "reading"
    since = max(0.0, (now - stage_at).total_seconds()) if stage_at else 0.0
    plies = row.get("plies") or DEFAULT_PLIES
    stops = row.get("stops") if row.get("stops") is not None else DEFAULT_STOPS
    if stage == "reading":
        span = speed["position"] * plies
        rest = speed["stop"] * DEFAULT_STOPS + SAVE_SECONDS
    elif stage == "writing":
        span = speed["stop"] * max(stops, 0)
        rest = SAVE_SECONDS
    else:
        stage, span, rest = "saving", float(SAVE_SECONDS), 0.0
    left = span - since + rest
    lo, hi = BAR.get(stage, BAR["reading"])
    done = min(1.0, since / span) if span > 0 else 1.0
    return {"stage": stage, "worker_online": online,
            "eta_seconds": int(left) if left > 0 else None,
            "fraction": round(lo + (hi - lo) * done, 3)}
