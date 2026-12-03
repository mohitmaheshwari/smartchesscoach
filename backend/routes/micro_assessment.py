"""Routes for the micro-assessment: one to three questions, graded, logged.

Delivery is the binding constraint on 37 catalogue rows, not detector
logic. Verified in prod 2026-12-03: 68 players eligible, the per-user
flag granted to 2 accounts, 11 of the 12 eligible players who loaded
the home page never shown anything, and 0 of 5,436 concept rows
traceable to an assessment. So this is built before any further
construct contracts.

Three things these routes do deliberately:

  * EVERY funnel fact is recorded SERVER-SIDE, in the request that
    observed it. `home_diagnostic_started` and
    `home_diagnostic_completed` exist in the frontend registry and had
    never been recorded once, because a browser beacon is lost to an ad
    blocker, a closed tab or an emitter nobody wired. An impression is
    a fact the API observes; it does not depend on the client saying so.

  * ELIGIBILITY AND ENROLMENT ARE SEPARATE, and a refusal says which
    one failed. "Not enrolled" is a delivery result; "not eligible" is
    a player result; "no items" is a content result. Collapsing them is
    what made the last funnel unreadable.

  * EVERY MUTATION CARRIES AN `interaction_id`, so a double-tap cannot
    become two observations. The store enforces it; the route only has
    to pass it through.

Gated by `MICRO_ASSESSMENT_ENABLED` (default off) AND the per-user flag
`feature_flags.micro_assessment.enabled`, so a limited cohort is a flag
grant. Nothing is granted here.
"""
from __future__ import annotations

import logging
import os
import uuid
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Body, Depends, HTTPException
from pydantic import BaseModel

from routes.auth import User, get_current_user
from services import micro_assessment_store as store
from services.micro_assessment import (
    LESSON_TYPE, MAX_ITEMS_PER_SESSION, uncertainty_ranking, select_items,
)
from services.product_event_log import AssessmentEvent, record

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/assessment", tags=["Micro assessment"])

db = None

FEATURE_FLAG = "MICRO_ASSESSMENT_ENABLED"
USER_FLAG = "micro_assessment"

#: The three entry points the brief names. Recorded with every event so
#: exposure can be read per surface rather than pooled.
ENTRY_POINTS = ("home", "review", "training")


def set_db(database):
    global db
    db = database


def feature_enabled() -> bool:
    return os.environ.get(FEATURE_FLAG, "false").strip().lower() in (
        "1", "true", "yes", "on")


async def _cohort_of(user_id: str) -> str:
    """academy / reviewer / internal / ordinary, decided server-side.

    Stamped onto the session and every event so the pilot can be read
    without a join that somebody forgets to do.
    """
    if db is None:
        return "unknown"
    doc = await db.users.find_one(
        {"user_id": user_id},
        {"_id": 0, "email": 1, "role": 1, "is_reviewer": 1}) or {}
    role = str(doc.get("role") or "")
    if role == "student":
        return "academy"
    if doc.get("is_reviewer") or role in ("super_admin", "admin"):
        return "reviewer"
    if str(doc.get("email") or "").endswith("@chessguru.ai"):
        return "internal"
    return "ordinary"


async def _enrolled(user_id: str) -> bool:
    if db is None:
        return False
    doc = await db.users.find_one(
        {"user_id": user_id}, {"_id": 0, "feature_flags": 1}) or {}
    cfg = (doc.get("feature_flags") or {}).get(USER_FLAG) or {}
    return cfg.get("enabled") is True


async def _held_evidence_counts(user_id: str,
                                detector_ids: List[str]) -> Dict[str, Any]:
    """(answers_held, distinct_days) per row, for the uncertainty ranking."""
    from services.micro_assessment import observations_for
    sessions = await db[store.COLLECTION].find(
        {"user_id": user_id, "lesson_type": LESSON_TYPE},
        {"_id": 0, "lesson_type": 1, "events": 1}).to_list(length=200)
    out: Dict[str, Any] = {}
    for did in detector_ids:
        obs = observations_for(did, sessions)
        out[did] = (len(obs), len({o["day"] for o in obs}))
    return out


async def _answered_item_ids(user_id: str) -> List[str]:
    sessions = await db[store.COLLECTION].find(
        {"user_id": user_id, "lesson_type": LESSON_TYPE},
        {"_id": 0, "item_states": 1}).to_list(length=200)
    out: List[str] = []
    for s in sessions:
        for item_id, st in (s.get("item_states") or {}).items():
            if (st or {}).get("attempts"):
                out.append(item_id)
    return out


# ---------------------------------------------------------------------
class StartRequest(BaseModel):
    entry_point: str = "home"
    limit: int = MAX_ITEMS_PER_SESSION
    interaction_id: Optional[str] = None


class ActionRequest(BaseModel):
    session_id: str
    item_id: str
    interaction_id: str
    response: Dict[str, Any] = {}
    reason: str = ""


@router.get("/availability")
async def availability(user: User = Depends(get_current_user)):
    """Can this player be offered an assessment, and if not, WHY NOT.

    The reason is the point. A surface that only answers yes or no
    cannot tell a delivery failure from a disinterested player, and that
    ambiguity is what hid the last one.
    """
    if db is None:
        raise HTTPException(status_code=503, detail="database unavailable")
    cohort = await _cohort_of(user.user_id)
    if not feature_enabled():
        return {"available": False, "reason": "feature_disabled",
                "cohort": cohort}
    if not await _enrolled(user.user_id):
        # Recorded: an eligible player we chose not to serve is a
        # delivery fact worth counting, not a silent no.
        await record(db, AssessmentEvent.NOT_ELIGIBLE,
                     user_id=user.user_id, cohort=cohort,
                     props={"reason": "not_enrolled"})
        return {"available": False, "reason": "not_enrolled",
                "cohort": cohort}
    items = await _candidate_items(user.user_id)
    if not items:
        await record(db, AssessmentEvent.NO_ITEMS, user_id=user.user_id,
                     cohort=cohort)
        return {"available": False, "reason": "no_items_available",
                "cohort": cohort}
    return {"available": True, "reason": "ready", "cohort": cohort,
            "item_count": min(len(items), MAX_ITEMS_PER_SESSION)}


async def _candidate_items(user_id: str) -> List[Any]:
    """The item bank for this player.

    Deliberately a separate function with one responsibility, because
    the bank is the next thing to build and nothing else here should
    have to change when it arrives. Until it does this returns nothing,
    and `availability` reports `no_items_available` -- which is the
    honest state and is counted as a CONTENT gap, not a player one.
    """
    from services.micro_assessment_items import candidates_for
    try:
        return await candidates_for(db, user_id)
    except Exception:                                          # noqa: BLE001
        logger.warning("[assessment] item bank failed", exc_info=True)
        return []


@router.post("/start")
async def start_assessment(payload: StartRequest = Body(...),
                           user: User = Depends(get_current_user)):
    if db is None:
        raise HTTPException(status_code=503, detail="database unavailable")
    if not feature_enabled():
        raise HTTPException(status_code=404, detail="not available")
    cohort = await _cohort_of(user.user_id)
    if not await _enrolled(user.user_id):
        raise HTTPException(status_code=403, detail="not enrolled")
    entry = (payload.entry_point if payload.entry_point in ENTRY_POINTS
             else "home")

    items = await _candidate_items(user.user_id)
    if not items:
        await record(db, AssessmentEvent.NO_ITEMS, user_id=user.user_id,
                     cohort=cohort, props={"entry_point": entry})
        raise HTTPException(status_code=409,
                            detail="no assessment item is available yet")

    ids = sorted({c for it in items for c in it.canonical_ids})
    counts = await _held_evidence_counts(user.user_id, ids)
    ranking = uncertainty_ranking(ids, counts)
    chosen = select_items(items, ranking, limit=payload.limit,
                          exclude_item_ids=await _answered_item_ids(
                              user.user_id))
    if not chosen:
        await record(db, AssessmentEvent.NO_ITEMS, user_id=user.user_id,
                     cohort=cohort, props={"entry_point": entry,
                                           "reason": "all_answered"})
        raise HTTPException(status_code=409,
                            detail="nothing new to ask right now")

    public = await store.start(db, user.user_id, chosen, cohort=cohort,
                               entry_point=entry)
    # OFFERED is per item, so exposure is countable per row.
    for it in chosen:
        await record(db, AssessmentEvent.OFFERED, user_id=user.user_id,
                     cohort=cohort,
                     props={"entry_point": entry, "item_id": it.item_id,
                            "form": it.form, "mode": it.effective_mode(),
                            "canonical_ids": ",".join(it.canonical_ids)})
    await record(db, AssessmentEvent.STARTED, user_id=user.user_id,
                 cohort=cohort,
                 props={"entry_point": entry, "item_count": len(chosen),
                        "session_id": public.get("session_id")})
    # The payload left the API. This is NOT evidence that anything was
    # seen -- /rendered is the only thing that can say that.
    await record(db, AssessmentEvent.RESPONSE_SERVED, user_id=user.user_id,
                 cohort=cohort,
                 props={"entry_point": entry,
                        "session_id": public.get("session_id"),
                        "witness": "server"})
    return public


class RenderAck(BaseModel):
    session_id: str
    item_id: str
    #: Must be stable for one painted item, so a re-render or a retry
    #: cannot inflate the rendered count.
    interaction_id: str


@router.post("/rendered")
async def acknowledge_render(payload: RenderAck = Body(...),
                            user: User = Depends(get_current_user)):
    """The client reports that the item was actually painted.

    This exists because no server event can establish it. The API knows
    it served a response; it cannot know the tab was open, the render
    succeeded, or the player's eyes were on it. Inferring "seen" from
    "served" is the mistake that let a delivery defect hide for months,
    so rendering is recorded only on an acknowledgement and is
    otherwise UNKNOWN.

    Deduplicated on the session document, so a component that mounts
    twice counts once.
    """
    if db is None:
        raise HTTPException(status_code=503, detail="database unavailable")
    session = await db[store.COLLECTION].find_one(
        {"session_id": payload.session_id, "user_id": user.user_id,
         "lesson_type": LESSON_TYPE},
        {"_id": 1, "rendered": 1})
    if not session:
        raise HTTPException(status_code=404, detail="no such session")
    key = "%s:%s" % (payload.item_id, payload.interaction_id)
    already = (session.get("rendered") or {}).get(key)
    if already:
        return {"recorded": False, "duplicate": True}
    write = await db[store.COLLECTION].update_one(
        {"_id": session["_id"], "rendered.%s" % key: {"$exists": False}},
        {"$set": {"rendered.%s" % key: True}})
    if not getattr(write, "modified_count", 0):
        return {"recorded": False, "duplicate": True}
    await record(db, AssessmentEvent.RENDERED, user_id=user.user_id,
                 cohort=await _cohort_of(user.user_id),
                 props={"item_id": payload.item_id,
                        "session_id": payload.session_id,
                        "witness": "client"})
    return {"recorded": True, "duplicate": False}


@router.get("/session/{session_id}")
async def get_session(session_id: str,
                      user: User = Depends(get_current_user)):
    """Resume. Never returns an answer the player has not earned."""
    if db is None:
        raise HTTPException(status_code=503, detail="database unavailable")
    out = await store.resume(db, user.user_id, session_id)
    if out.get("outcome") == store.Outcome.REJECTED:
        raise HTTPException(status_code=404, detail="no such session")
    return out


@router.post("/answer")
async def submit_answer(payload: ActionRequest = Body(...),
                        user: User = Depends(get_current_user)):
    """Grade, persist, then reply. The store refuses to invert that."""
    if db is None:
        raise HTTPException(status_code=503, detail="database unavailable")
    cohort = await _cohort_of(user.user_id)
    out = await store.submit(db, user.user_id, payload.session_id,
                             item_id=payload.item_id,
                             response=payload.response or {},
                             interaction_id=payload.interaction_id)
    if out.get("outcome") == store.Outcome.REJECTED:
        raise HTTPException(status_code=404,
                            detail=out.get("error") or "rejected")
    if out.get("outcome") == store.Outcome.RETRY:
        # 409, and deliberately no correctness in the body.
        raise HTTPException(status_code=409,
                            detail=out.get("error") or "please retry")
    if out.get("outcome") == store.Outcome.OK:
        props = {"item_id": payload.item_id,
                 "session_id": payload.session_id,
                 "result": "correct" if out.get("correct") else "wrong",
                 "attempt_number": out.get("attempt_number"),
                 "evidence": bool(out.get("evidence_recorded"))}
        if out.get("attempt_number") == 1:
            await record(db, AssessmentEvent.FIRST_ANSWER,
                         user_id=user.user_id, cohort=cohort, props=props)
        await record(db, AssessmentEvent.ANSWER, user_id=user.user_id,
                     cohort=cohort, props=props)
        if out.get("complete"):
            await record(db, AssessmentEvent.COMPLETED,
                         user_id=user.user_id, cohort=cohort,
                         props={"session_id": payload.session_id})
    return out


@router.post("/hint")
async def request_hint(payload: ActionRequest = Body(...),
                       user: User = Depends(get_current_user)):
    if db is None:
        raise HTTPException(status_code=503, detail="database unavailable")
    out = await store.request_hint(db, user.user_id, payload.session_id,
                                   item_id=payload.item_id,
                                   interaction_id=payload.interaction_id)
    if out.get("outcome") == store.Outcome.REJECTED:
        raise HTTPException(status_code=400,
                            detail=out.get("error") or "rejected")
    if out.get("outcome") == store.Outcome.RETRY:
        raise HTTPException(status_code=409, detail=out.get("error"))
    await record(db, AssessmentEvent.HINT, user_id=user.user_id,
                 cohort=await _cohort_of(user.user_id),
                 props={"item_id": payload.item_id,
                        "hint_level": out.get("hint_level")})
    return out


@router.post("/reveal")
async def reveal_solution(payload: ActionRequest = Body(...),
                          user: User = Depends(get_current_user)):
    if db is None:
        raise HTTPException(status_code=503, detail="database unavailable")
    out = await store.reveal(db, user.user_id, payload.session_id,
                             item_id=payload.item_id,
                             interaction_id=payload.interaction_id)
    if out.get("outcome") == store.Outcome.REJECTED:
        raise HTTPException(status_code=400,
                            detail=out.get("error") or "rejected")
    if out.get("outcome") == store.Outcome.RETRY:
        raise HTTPException(status_code=409, detail=out.get("error"))
    await record(db, AssessmentEvent.REVEAL, user_id=user.user_id,
                 cohort=await _cohort_of(user.user_id),
                 props={"item_id": payload.item_id})
    return out


@router.post("/skip")
async def skip_item(payload: ActionRequest = Body(...),
                    user: User = Depends(get_current_user)):
    """Skipping is first-class. It is recorded, not punished."""
    if db is None:
        raise HTTPException(status_code=503, detail="database unavailable")
    out = await store.skip(db, user.user_id, payload.session_id,
                           item_id=payload.item_id,
                           interaction_id=payload.interaction_id,
                           reason=payload.reason)
    if out.get("outcome") == store.Outcome.REJECTED:
        raise HTTPException(status_code=404,
                            detail=out.get("error") or "rejected")
    if out.get("outcome") == store.Outcome.RETRY:
        raise HTTPException(status_code=409, detail=out.get("error"))
    await record(db, AssessmentEvent.SKIPPED, user_id=user.user_id,
                 cohort=await _cohort_of(user.user_id),
                 props={"item_id": payload.item_id,
                        "reason": (payload.reason or "")[:60]})
    return out
