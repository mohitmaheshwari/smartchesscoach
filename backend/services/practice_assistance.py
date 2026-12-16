"""Was there help on screen when the student answered this position?

Why this exists
---------------
Progress has to tell a student what he has done with help and what he has
done on his own. They are different kinds of evidence and neither one stands
for the other. Until now the practice record could not tell them apart:
`verified_puzzle_attempt_service` wrote `measurement.assistance:
"not_measured"` on every attempt, with
`evidence_limitations: ["assistance_and_reveal_state_not_measured"]` saying so
in the document. All 154 of the product owner's attempts carry it (production,
2026-12-10), and the motif and theme drills wrote no measurement block at all.

So "practised on his own" could not be said about anybody, and saying it
anyway would have been the page inventing a fact.

The rule here is that every input is something the SERVER knows:

* an answer the server revealed for that position (`puzzle_reveals`, written
  by `POST /api/training/reveal-puzzle`);
* a hint the server handed over (`landing_checks`, written by
  `POST /api/training/landing-check`);
* how many times this student has already answered this position
  (`puzzle_attempts` itself);
* and, for the drills that return `answer_san` with every answer, the fact
  that a second try there always follows having been shown the answer.

A client's own claim about what it had on screen is never enough on its own,
which is why `measurement.first_answer` was hard-coded rather than taken from
the request. Counting the student's own earlier rows gives the same fact
without trusting the page.

Old rows are left alone. They stay `"not_measured"`, and every reader must
keep treating them as unknown rather than as proof either way.
"""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Dict, Mapping, Optional

logger = logging.getLogger(__name__)

# What was on screen when the answer was given. These four strings are the
# vocabulary every writer and reader shares.
NONE = "none"
HINT = "hint_shown"
ANSWER = "answer_shown"
UNKNOWN = "not_measured"

HELPED = (HINT, ANSWER)


def _when(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def unmeasured(limitation: str = "assistance_and_reveal_state_not_measured") -> Dict[str, Any]:
    """What to write when the help state genuinely could not be read."""
    return {"assistance": UNKNOWN, "answer_revealed_before_attempt": UNKNOWN,
            "hint_shown_before_attempt": UNKNOWN, "idea_named_before_attempt": UNKNOWN,
            "first_answer": None, "retry_index": None, "measured": False,
            "limitation": limitation}


def with_named_idea(help_given: Mapping[str, Any], *, hint_on_page: bool = False) -> Dict[str, Any]:
    """For a page the server knows names the idea before the move.

    The theme drill and the motif drill put the idea in their title and
    question, and the study game adds a "Hint:" line (curriculum_map.is_assisted).
    A right answer there is doing the idea when told, never spotting it alone.
    The idea named is recorded on its own: it is not a hint and does not move
    `assistance`. A hint on the page does, and only ever away from "none".
    """
    out = dict(help_given)
    out["idea_named_before_attempt"] = "yes"
    if hint_on_page and out.get("assistance") != ANSWER:
        out["assistance"] = HINT
        out["hint_shown_before_attempt"] = "yes"
    return out


async def help_before_attempt(db, user_id: str, puzzle_id: str, *,
                              now: Optional[datetime] = None,
                              answer_shown_each_try: bool = False) -> Dict[str, Any]:
    """The help state for the answer about to be recorded.

    Call this BEFORE storing the attempt, or it counts itself as a retry.

    `answer_shown_each_try` is for the drills that hand back `answer_san` with
    every answer (`motif_drill_service`): there, a second try at the same
    position is by definition a try after having seen the answer.

    Never raises. A read that fails returns `unmeasured()`, which is the
    honest answer and keeps the attempt itself from failing.
    """
    now = now or datetime.now(timezone.utc)
    if not str(user_id or "").strip() or not str(puzzle_id or "").strip():
        return unmeasured("attempt_identity_missing")

    key = {"user_id": user_id, "puzzle_id": puzzle_id}
    try:
        earlier = await db.puzzle_attempts.count_documents(
            {**key, "at": {"$lt": now}}, limit=50)
    except Exception as exc:                                       # noqa: BLE001
        logger.warning("practice_assistance: earlier attempts unreadable (%s)", str(exc)[:160])
        return unmeasured("attempt_history_unreadable")

    revealed = await _shown_before(db, key, now)
    if revealed is None:
        return unmeasured("reveal_state_unreadable")
    hinted = await _hinted_before(db, key, now)
    if hinted is None:
        return unmeasured("hint_state_unreadable")

    after_the_answer = bool(revealed) or (answer_shown_each_try and earlier > 0)
    assistance = ANSWER if after_the_answer else (HINT if hinted else NONE)
    return {
        "assistance": assistance,
        "answer_revealed_before_attempt": "yes" if after_the_answer else "no",
        "hint_shown_before_attempt": "yes" if hinted else "no",
        # Whether the page named the idea is known only to the page; the
        # drills that the server knows name it say so via with_named_idea().
        "idea_named_before_attempt": UNKNOWN,
        "first_answer": earlier == 0,
        "retry_index": int(earlier),
        "measured": True,
        "limitation": None,
    }


async def _shown_before(db, key: Mapping[str, Any], now: datetime) -> Optional[bool]:
    """`puzzle_reveals.created_at` is written as an ISO string, so the
    comparison cannot be done in the query. There are never many rows for one
    position, so they are read and compared here."""
    try:
        rows = await db.puzzle_reveals.find(
            dict(key), {"_id": 0, "created_at": 1}).to_list(20)
    except Exception as exc:                                       # noqa: BLE001
        logger.warning("practice_assistance: reveals unreadable (%s)", str(exc)[:160])
        return None
    for row in rows:
        at = _when(row.get("created_at"))
        if at is None or at <= now:
            # A reveal row with no readable time still happened, and the only
            # safe reading of it is that the answer was shown.
            return True
    return False


async def _hinted_before(db, key: Mapping[str, Any], now: datetime) -> Optional[bool]:
    """A hint the server handed over, or one the page said it used.

    `hint_shown` is the server's own record of answering a hint request.
    `used_hint` is the page's claim; it is counted too because it can only
    ever move an answer OUT of "on your own", never into it.
    """
    try:
        return bool(await db.landing_checks.count_documents(
            {**key, "created_at": {"$lt": now},
             "$or": [{"hint_shown": True}, {"used_hint": True}]}, limit=1))
    except Exception as exc:                                       # noqa: BLE001
        logger.warning("practice_assistance: hints unreadable (%s)", str(exc)[:160])
        return None


def solved_alone(attempt: Optional[Mapping[str, Any]]) -> Optional[bool]:
    """True / False / None (not known) for one stored attempt.

    The one reader every surface should use, so that an old row written before
    the help state was measured can never be read as proof.
    """
    if not attempt or not attempt.get("correct"):
        return False if attempt else None
    measurement = attempt.get("measurement") or {}
    assistance = str(measurement.get("assistance") or "")
    if assistance == NONE:
        return bool(measurement.get("first_answer", True))
    if assistance in HELPED:
        return False
    return None
