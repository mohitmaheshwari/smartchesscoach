"""Persistence for the micro-assessment, with the ordering guarantees.

The 2026-12-03 review was right that a test searching the source for the
word "feedback" proves nothing about contamination. The guarantee has to
live in the write path, so it lives here, and the tests drive this module
rather than reading it.

THE FOUR GUARANTEES, and how each is obtained:

  1. NOTHING IS REVEALED BEFORE THE RESPONSE IS PERSISTED. `submit`
     grades, writes, and only then builds the reply. If the write does
     not land -- a lost update, a concurrent writer, a dropped
     connection -- the function returns a retry and NO correctness, NO
     explanation, NO solution. There is no code path that returns
     feedback without a committed write, because the reply is built from
     the committed document.

  2. THE FIRST ATTEMPT IS IMMUTABLE. The first answer to an item writes
     `item_states.<id>.first_attempt` once, under a compare-and-set, and
     every later write refuses to touch it. A retry appends a new event
     and raises the attempt counter; it cannot change what the first
     answer was, which is the only evidence-eligible one.

  3. DUPLICATES ARE IDEMPOTENT. Every mutation carries an
     `interaction_id`. A replay returns the stored reply for that id and
     writes nothing, so a double-tap or a client retry cannot create two
     observations.

  4. CONCURRENT WRITERS CANNOT BOTH WIN. The session carries a `version`
     and every mutation is a compare-and-set on it. The loser is told to
     reload; it does not get feedback and does not record evidence.

Public state NEVER contains an answer, a solution or a hint the player
has not earned: `public_state` projects, it does not filter a dict that
happens to hold the answer.

The db handle is injected. Anything with async `find_one` and
`update_one`/`insert_one` works, which is how the behavioural tests run
a real write path without a real server.
"""
from __future__ import annotations

import copy
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from services.micro_assessment import (
    LESSON_TYPE, AssessmentItem, Assistance, answer_event, feedback_for,
    item_from_stored, new_session, skip_event,
)

COLLECTION = "learning_sessions"


class Outcome:
    """What the caller must do next. `RETRY` never carries feedback."""

    OK = "ok"
    DUPLICATE = "duplicate"
    RETRY = "retry"
    REJECTED = "rejected"


def _now() -> datetime:
    return datetime.now(timezone.utc)


# ---------------------------------------------------------------------
# What the player's browser may see
# ---------------------------------------------------------------------
def public_state(session: Mapping[str, Any]) -> Dict[str, Any]:
    """Project the session. Never filters a dict that holds the answer.

    Built by naming the safe fields, so a new field added to the stored
    item cannot leak by default. The opposite -- copying the item and
    deleting `answers` -- leaks the next time somebody adds
    `solution_san`.
    """
    items = list(session.get("items") or ())
    idx = int(session.get("current_index") or 0)
    states = session.get("item_states") or {}
    out: Dict[str, Any] = {
        "session_id": session.get("session_id"),
        "status": session.get("status"),
        "version": int(session.get("version") or 0),
        "item_count": len(items),
        "current_index": idx,
        "cohort": session.get("cohort"),
        "entry_point": session.get("entry_point"),
        "answered": sum(1 for s in states.values()
                        if (s or {}).get("attempts")),
    }
    if 0 <= idx < len(items):
        it = item_from_stored(items[idx])
        st = states.get(it.item_id) or {}
        shown = int(st.get("hint_level") or 0)
        out["item"] = {
            "item_id": it.item_id,
            "form": it.form,
            "fen": it.fen,
            "prompt": it.prompt,
            "hint_count": len(it.hints),
            "captures_confidence": it.captures_confidence,
            # Only hints the player has actually asked for.
            "hints_shown": list(it.hints[:shown]),
            "attempts": int(st.get("attempts") or 0),
        }
        # The solution appears ONLY once it has been revealed, and a
        # reveal is itself a recorded, evidence-disqualifying act.
        if st.get("revealed"):
            out["item"]["solution"] = list(it.answers)
    return out


# ---------------------------------------------------------------------
# Start
# ---------------------------------------------------------------------
async def start(db: Any, user_id: str, items: Sequence[AssessmentItem], *,
                cohort: str, entry_point: str,
                session_id: Optional[str] = None) -> Dict[str, Any]:
    doc = new_session(user_id, items, cohort=cohort, entry_point=entry_point,
                      session_id=session_id)
    doc["version"] = 1
    doc["replies"] = {}
    await db[COLLECTION].insert_one(doc)
    return public_state(doc)


async def _load(db: Any, user_id: str, session_id: str
                ) -> Optional[Dict[str, Any]]:
    return await db[COLLECTION].find_one({
        "session_id": session_id, "user_id": user_id,
        "lesson_type": LESSON_TYPE,
    })


def _stored_reply(session: Mapping[str, Any],
                  interaction_id: str) -> Optional[Dict[str, Any]]:
    return (session.get("replies") or {}).get(interaction_id)


# ---------------------------------------------------------------------
# Submit an answer
# ---------------------------------------------------------------------
async def submit(db: Any, user_id: str, session_id: str, *,
                 item_id: str, response: Mapping[str, Any],
                 interaction_id: str) -> Dict[str, Any]:
    """Grade, persist, THEN reply. No reply without a committed write."""
    session = await _load(db, user_id, session_id)
    if not session:
        return {"outcome": Outcome.REJECTED, "error": "no such session"}

    prior = _stored_reply(session, interaction_id)
    if prior is not None:
        # Guarantee 3: a replay returns what it returned before and
        # writes nothing, so it cannot create a second observation.
        return {**copy.deepcopy(prior), "outcome": Outcome.DUPLICATE}

    items = {str(r.get("item_id")): r for r in session.get("items") or ()}
    row = items.get(item_id)
    if row is None:
        return {"outcome": Outcome.REJECTED, "error": "item not in session"}
    item = item_from_stored(row)

    states = session.get("item_states") or {}
    st = dict(states.get(item_id) or {})
    attempts = int(st.get("attempts") or 0)
    hint_level = int(st.get("hint_level") or 0)
    revealed = bool(st.get("revealed"))
    attempt_number = attempts + 1

    ev, correct, assistance = answer_event(
        item, response, key=interaction_id, attempt_number=attempt_number,
        hint_level=hint_level, revealed=revealed)

    st["attempts"] = attempt_number
    st["last_result"] = "correct" if correct else "wrong"
    # Guarantee 2: the first attempt is written once and never again.
    if "first_attempt" not in st:
        st["first_attempt"] = {
            "result": st["last_result"],
            "assistance": assistance,
            "evidence_eligible": bool(ev.get("evidence_eligible")),
            "mode": ev.get("mode"),
            "at": ev.get("occurred_at"),
            "evidence_key": ev.get("evidence_key"),
        }

    advance = bool(correct)
    next_index = int(session.get("current_index") or 0) + (1 if advance else 0)
    complete = advance and next_index >= len(session.get("items") or ())

    reply = {
        "correct": correct,
        "feedback": feedback_for(item, correct),
        "advance": advance,
        "complete": complete,
        "attempt_number": attempt_number,
        "evidence_recorded": bool(ev.get("evidence_eligible")),
    }

    version = int(session.get("version") or 0)
    set_values: Dict[str, Any] = {
        "item_states.%s" % item_id: st,
        "updated_at": _now(),
        "version": version + 1,
        "replies.%s" % interaction_id: reply,
    }
    if advance:
        set_values["current_index"] = next_index
    if complete:
        set_values["status"] = "completed"
        set_values["completed_at"] = _now()

    # Guarantee 4: compare-and-set on the version. A concurrent writer
    # that already moved it loses here and is told to reload.
    write = await db[COLLECTION].update_one(
        {"session_id": session_id, "user_id": user_id, "version": version},
        {"$set": set_values, "$push": {"events": ev}},
    )
    if not getattr(write, "modified_count", 0):
        # Guarantee 1: the write did not land, so nothing is revealed.
        # Another request may have committed the same interaction id.
        latest = await _load(db, user_id, session_id)
        again = _stored_reply(latest or {}, interaction_id)
        if again is not None:
            return {**copy.deepcopy(again), "outcome": Outcome.DUPLICATE}
        return {"outcome": Outcome.RETRY,
                "error": "the session moved while this answer was being "
                         "recorded; reload and try again"}
    return {**reply, "outcome": Outcome.OK}


# ---------------------------------------------------------------------
# Hints and reveals: both disqualify evidence, both are recorded first
# ---------------------------------------------------------------------
async def request_hint(db: Any, user_id: str, session_id: str, *,
                       item_id: str, interaction_id: str) -> Dict[str, Any]:
    session = await _load(db, user_id, session_id)
    if not session:
        return {"outcome": Outcome.REJECTED, "error": "no such session"}
    prior = _stored_reply(session, interaction_id)
    if prior is not None:
        return {**copy.deepcopy(prior), "outcome": Outcome.DUPLICATE}
    row = next((r for r in session.get("items") or ()
                if str(r.get("item_id")) == item_id), None)
    if row is None:
        return {"outcome": Outcome.REJECTED, "error": "item not in session"}
    item = item_from_stored(row)
    st = dict((session.get("item_states") or {}).get(item_id) or {})
    level = min(len(item.hints), int(st.get("hint_level") or 0) + 1)
    if not item.hints:
        return {"outcome": Outcome.REJECTED, "error": "item has no hint"}
    st["hint_level"] = level
    reply = {"hint": item.hints[level - 1], "hint_level": level,
             "evidence_recorded": False}
    version = int(session.get("version") or 0)
    from services.micro_assessment import _event
    ev = _event("hint_requested", interaction_id, item_id=item_id,
                canonical_ids=list(item.canonical_ids), hint_level=level,
                evidence_eligible=False,
                rejection_reason="a hint was shown for this item")
    write = await db[COLLECTION].update_one(
        {"session_id": session_id, "user_id": user_id, "version": version},
        {"$set": {"item_states.%s" % item_id: st, "version": version + 1,
                  "updated_at": _now(),
                  "replies.%s" % interaction_id: reply},
         "$push": {"events": ev}},
    )
    if not getattr(write, "modified_count", 0):
        # The hint is NOT returned, because the fact that it was shown
        # was not recorded. Returning it here would let a player collect
        # hints that never disqualify his evidence.
        return {"outcome": Outcome.RETRY,
                "error": "could not record the hint; reload and try again"}
    return {**reply, "outcome": Outcome.OK}


async def reveal(db: Any, user_id: str, session_id: str, *, item_id: str,
                 interaction_id: str) -> Dict[str, Any]:
    """Show the solution, only after recording that it was shown."""
    session = await _load(db, user_id, session_id)
    if not session:
        return {"outcome": Outcome.REJECTED, "error": "no such session"}
    prior = _stored_reply(session, interaction_id)
    if prior is not None:
        return {**copy.deepcopy(prior), "outcome": Outcome.DUPLICATE}
    row = next((r for r in session.get("items") or ()
                if str(r.get("item_id")) == item_id), None)
    if row is None:
        return {"outcome": Outcome.REJECTED, "error": "item not in session"}
    item = item_from_stored(row)
    st = dict((session.get("item_states") or {}).get(item_id) or {})
    st["revealed"] = True
    reply = {"solution": list(item.answers), "evidence_recorded": False}
    version = int(session.get("version") or 0)
    from services.micro_assessment import _event
    ev = _event("item_revealed", interaction_id, item_id=item_id,
                canonical_ids=list(item.canonical_ids),
                evidence_eligible=False,
                rejection_reason="the solution was shown for this item")
    write = await db[COLLECTION].update_one(
        {"session_id": session_id, "user_id": user_id, "version": version},
        {"$set": {"item_states.%s" % item_id: st, "version": version + 1,
                  "updated_at": _now(),
                  "replies.%s" % interaction_id: reply},
         "$push": {"events": ev}},
    )
    if not getattr(write, "modified_count", 0):
        return {"outcome": Outcome.RETRY,
                "error": "could not record the reveal; reload and try again"}
    return {**reply, "outcome": Outcome.OK}


async def skip(db: Any, user_id: str, session_id: str, *, item_id: str,
               interaction_id: str, reason: str = "") -> Dict[str, Any]:
    session = await _load(db, user_id, session_id)
    if not session:
        return {"outcome": Outcome.REJECTED, "error": "no such session"}
    prior = _stored_reply(session, interaction_id)
    if prior is not None:
        return {**copy.deepcopy(prior), "outcome": Outcome.DUPLICATE}
    next_index = int(session.get("current_index") or 0) + 1
    complete = next_index >= len(session.get("items") or ())
    reply = {"skipped": True, "advance": True, "complete": complete,
             "evidence_recorded": False}
    version = int(session.get("version") or 0)
    set_values = {"current_index": next_index, "version": version + 1,
                  "updated_at": _now(),
                  "replies.%s" % interaction_id: reply}
    if complete:
        # Skipping to the end is NOT a completion of the assessment.
        set_values["status"] = "skipped_out"
    write = await db[COLLECTION].update_one(
        {"session_id": session_id, "user_id": user_id, "version": version},
        {"$set": set_values,
         "$push": {"events": skip_event(item_id, key=interaction_id,
                                        reason=reason)}},
    )
    if not getattr(write, "modified_count", 0):
        return {"outcome": Outcome.RETRY, "error": "reload and try again"}
    return {**reply, "outcome": Outcome.OK}


async def resume(db: Any, user_id: str, session_id: str) -> Dict[str, Any]:
    """Pick a session back up. Resuming is first-class, not a failure."""
    session = await _load(db, user_id, session_id)
    if not session:
        return {"outcome": Outcome.REJECTED, "error": "no such session"}
    return {**public_state(session), "outcome": Outcome.OK}
