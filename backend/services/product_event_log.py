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
    """The funnel, with the server/client boundary made explicit.

    The 2026-12-03 review corrected a claim of mine: server-side
    recording establishes eligibility, offers and responses SERVED. It
    does NOT establish that a player ever saw anything. A response can
    be served into a closed tab, a crashed render or a browser that
    threw on the payload.

    So the stages are separated, and each is labelled by who can
    actually witness it:

      ELIGIBLE        server  -- the gates passed
      OFFERED         server  -- items were selected for this player
      RESPONSE_SERVED server  -- the payload left the API
      RENDERED        CLIENT  -- the item was painted. Only the browser
                                 can witness this, so it needs an
                                 acknowledged, deduplicated client
                                 event. Absent one, rendering is
                                 UNKNOWN and must never be inferred
                                 from RESPONSE_SERVED.
      STARTED         server  -- a session was created
      ANSWERED        server  -- a graded response arrived
      COMPLETED       server  -- every item was answered

    Missing telemetry stays unknown. The previous funnel could not tell
    "never shown" from "shown and declined", and that ambiguity hid a
    delivery defect for months.
    """

    #: Server-witnessed.
    ELIGIBLE = "assessment_eligible"
    OFFERED = "assessment_offered"
    RESPONSE_SERVED = "assessment_response_served"
    STARTED = "assessment_started"
    FIRST_ANSWER = "assessment_first_answer"
    ANSWER = "assessment_answer"
    HINT = "assessment_hint"
    REVEAL = "assessment_reveal"
    SKIPPED = "assessment_item_skipped"
    COMPLETED = "assessment_completed"
    NOT_ELIGIBLE = "assessment_not_eligible"
    NO_ITEMS = "assessment_no_items_available"

    #: CLIENT-witnessed only. A server may record it on the client's
    #: behalf when the client acknowledges, but may never infer it.
    RENDERED = "assessment_rendered"
    ABANDONED = "assessment_abandoned"


# ---------------------------------------------------------------------
# A new student's first visit, named once so the strings cannot drift
# ---------------------------------------------------------------------
class OnboardingEvent:
    """What a student did on their way in.

    Why this exists (2026-12-09): a student signed up, connected a
    username that did not exist, and reached nothing. Asked what they had
    done, prod could answer with exactly ONE row --
    `funnel_activation_cta` -- so we knew they pressed a button and
    nothing else. Not when the account was made, not how, not which pages
    they opened, not that the connect had failed or why, not whether they
    ever came back.

    Split by who can witness each thing, the same discipline as
    AssessmentEvent:

      SIGNED_UP        server  -- the account row was written, and how
      CONNECT_RESULT   server  -- the API's own verdict on the name, with
                                  the reason. The browser cannot be the
                                  witness here: a refusal is exactly the
                                  moment a student closes the tab.
      PAGE_OPENED      CLIENT  -- only the browser knows which page was
                                  painted.

    LAST SEEN IS DELIBERATELY NOT AN EVENT. It is the newest row a
    student has, and PAGE_OPENED gives one on every visit. Writing a
    "seen" stamp on each authenticated request would put a database write
    in front of every page for a number that is already derivable.
    """

    #: Server-witnessed.
    SIGNED_UP = "signed_up"
    CONNECT_RESULT = "connect_result"

    #: CLIENT-witnessed only.
    PAGE_OPENED = "page_opened"


class SignupMethod:
    """How an account came to exist. `method` on SIGNED_UP."""

    GOOGLE_WEB = "google_web"
    GOOGLE_SESSION = "google_session"
    GOOGLE_MOBILE = "google_mobile"
    PASSWORD = "password"
    DEV = "dev"
    DEMO = "demo"


class ConnectResult:
    """What happened to the name a student typed. `result` on CONNECT_RESULT.

    The three answers services/platform_account.py distinguishes, kept
    apart because "we refused it" and "we could not ask" are different
    facts about a student who then reached nothing.
    """

    LINKED = "linked"
    REFUSED_NOT_FOUND = "refused_not_found"
    SAVED_UNCONFIRMED = "saved_unconfirmed"


#: Stages no server event can establish. A funnel report must show
#: these as unknown when no acknowledged client event exists, rather
#: than falling back to the nearest server stage.
CLIENT_WITNESSED_ONLY = frozenset({
    AssessmentEvent.RENDERED, AssessmentEvent.ABANDONED,
    OnboardingEvent.PAGE_OPENED,
})
