"""Record a funnel event FROM THE SERVER, not from the browser.

Why this exists rather than reusing the beacon at
`routes/product_events.py`: that endpoint is a browser beacon, and on
2026-12-03 prod showed `home_diagnostic_shown` with 14 rows while
`home_diagnostic_started` and `home_diagnostic_completed` -- both
present in the frontend registry -- had **never been recorded once**.
A beacon is lost to an ad blocker, a closed tab, a failed request or an
emitter nobody wired, and the loss is silent and indistinguishable from
the player not acting.

So the parts of the funnel the server already knows about are written
by the server, inside the same request that did the thing. An
impression, a start, an answer and a completion are facts the API
observes directly; none of them should depend on the client choosing to
tell us.

Same collection and schema as the beacon, so
`backend/scripts/assessment_pilot_report.py` and the existing funnel
scripts read both without caring which wrote a row. `source` says which
did, because a funnel that cannot tell a server fact from a client
claim is one bad week away from a wrong conclusion.

Never raises into the caller. A lost analytics row must not fail a
player's answer.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Mapping, Optional

logger = logging.getLogger(__name__)

COLLECTION = "product_events"
SCHEMA_VERSION = "product_events.v1"
SOURCE = "server"

MAX_PROPS = 24
MAX_KEY_LENGTH = 48
MAX_VALUE_LENGTH = 200


def _clean_value(value: Any) -> Optional[Any]:
    if isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str):
        text = value.strip()
        return text[:MAX_VALUE_LENGTH] if text else None
    return None


def _clean_props(raw: Optional[Mapping[str, Any]]) -> Dict[str, Any]:
    """Scalars only, bounded. Matches the beacon's own cleaning.

    Nothing here may carry a position, a move, a caption or anything a
    player typed: this is a funnel, and the chess truth lives in the
    session document where it is owned.
    """
    out: Dict[str, Any] = {}
    for key, value in (raw or {}).items():
        if len(out) >= MAX_PROPS:
            break
        name = str(key or "").strip()[:MAX_KEY_LENGTH]
        if not name:
            continue
        cleaned = _clean_value(value)
        if cleaned is not None:
            out[name] = cleaned
    return out


async def record(db: Any, event: str, *, user_id: Optional[str] = None,
                 props: Optional[Mapping[str, Any]] = None,
                 cohort: Optional[str] = None) -> bool:
    """Write one funnel event. Returns whether it landed.

    The return value is for tests; callers should ignore it, because a
    missing analytics row is never a reason to fail a request.
    """
    if db is None or not event:
        return False
    doc = {
        "event": str(event)[:64],
        "props": _clean_props(props),
        "user_id": user_id,
        "anonymous": user_id is None,
        "schema_version": SCHEMA_VERSION,
        "source": SOURCE,
        "occurred_at": datetime.now(timezone.utc),
    }
    if cohort:
        doc["props"]["cohort"] = str(cohort)[:MAX_VALUE_LENGTH]
    try:
        await db[COLLECTION].insert_one(doc)
        return True
    except Exception:                                          # noqa: BLE001
        logger.warning("[product_event_log] could not record %s", event,
                       exc_info=True)
        return False


# ---------------------------------------------------------------------
# The micro-assessment funnel, named once so the strings cannot drift
# ---------------------------------------------------------------------
class AssessmentEvent:
    """Server-observed facts about one assessment.

    OFFERED is the one that did not exist before. Without it a player who
    was never shown anything and a player who declined look identical,
    which is how "nobody uses the assessment" survived for months while
    the real cause was that two accounts had the flag.
    """

    OFFERED = "assessment_offered"
    STARTED = "assessment_started"
    FIRST_ANSWER = "assessment_first_answer"
    ANSWER = "assessment_answer"
    HINT = "assessment_hint"
    REVEAL = "assessment_reveal"
    SKIPPED = "assessment_item_skipped"
    COMPLETED = "assessment_completed"
    ABANDONED = "assessment_abandoned"
    NOT_ELIGIBLE = "assessment_not_eligible"
    NO_ITEMS = "assessment_no_items_available"
