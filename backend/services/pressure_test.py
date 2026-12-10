"""Does this student not know the idea, or know it and lose it under pressure?

Mohit, 10 December 2026: the coach must tell apart "doesn't know chess",
"knows chess", and "knows chess but loses because he panics or gets
overconfident". See C:/chessguru_tasks/COACH_KNOWS_THE_PERSON.md.

Moves alone cannot answer that. When we last tried to read confidence from
moves we were wrong 30-40% of the time, so the rule in that brief is: say what
you saw, ask, then TEST. This is the test.

HOW IT WORKS

The student meets the same KIND of position twice. Once calmly, with no clock
at all. Later, a different position of the same kind with a short clock. Both
answers and both times are kept.

    calm        clock       what it says
    ---------------------------------------------------------------
    missed      missed      doesn't know it yet -- teach the idea
    found       missed      pressure -- don't re-teach, work on steady
    found       found       knows it, holds up
    missed      found       can't tell. One try is not enough, and this
                            ordering is more likely noise than a finding
    either      not done    can't tell yet

NEVER THE SAME POSITION TWICE. If the second board is the first board, a
student who simply remembers the answer looks calm under pressure, and the
test says "pressure" is cured when nothing was tested. The two are drawn with
the diagnostic's own picker, which already excludes ids it has served, and
`pair_positions_differ` is asserted before a pair is ever stored.

WHY IT DOES NOT PICK THE MOMENT YET. The brief asks that the pair be built
from a position the student got wrong while short of time. That needs the
per-move clock, which is parsed from the PGN in
services/move_observation_deriver.py rather than stored under a name this
module can read. Until that seam is built, `concept` is supplied by the
caller, and `source_moment` is carried through untouched so a pair made from
a real moment records which one. The pair, the two arms, the timing and the
verdict are all real now; where the concept comes from is the open end.

WHERE THE RESULT GOES. `puzzle_attempts`, which already holds practice
attempts. Deliberately not a new collection: answer capture is already built
seven times over in this codebase and three of those stores are empty.
"""
from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

#: Where an attempt lands. An existing store, on purpose.
COLLECTION = "puzzle_attempts"

CALM = "calm"
CLOCK = "clock"
ARMS = (CALM, CLOCK)

#: The clock arm's budget. Short enough to be pressure, long enough that a
#: student who knows the idea can still play it: the brief's own example is a
#: player who had forty seconds and walked past a fork he had found with ten
#: minutes. Not tuned on data yet, and it must be before any verdict from this
#: test is shown to a student.
CLOCK_SECONDS = 30

NOT_KNOWN_YET = "not_known_yet"
PRESSURE = "pressure"
KNOWS_IT = "knows_it"
CANT_TELL = "cant_tell"


def verdict(calm_correct: Optional[bool], clock_correct: Optional[bool]) -> str:
    """What one pair says. `None` means that arm has not been played.

    "Can't tell" is a real answer here and not a failure to decide. A student
    who missed it calmly and then found it on the clock has told us nothing
    consistent, and one pair is too little to call either way.
    """
    if calm_correct is None or clock_correct is None:
        return CANT_TELL
    if not calm_correct and not clock_correct:
        return NOT_KNOWN_YET
    if calm_correct and not clock_correct:
        return PRESSURE
    if calm_correct and clock_correct:
        return KNOWS_IT
    return CANT_TELL


#: What the coach may do with each verdict. Here so the wording and the action
#: cannot drift apart, and so "pressure" can never be turned back into more
#: puzzles about the idea.
NEXT_STEP = {
    NOT_KNOWN_YET: "teach_the_idea",
    PRESSURE: "work_on_staying_steady",
    KNOWS_IT: "teach_the_next_idea",
    CANT_TELL: "test_again",
}


def pair_positions_differ(calm_item: Dict[str, Any], clock_item: Dict[str, Any]) -> bool:
    """The two boards must be different positions, not just different ids.

    Both are checked because a pool can hold one position under two ids, and
    the id test alone would pass while the student simply remembers the move.
    """
    if not calm_item or not clock_item:
        return False
    if calm_item.get("puzzle_id") and calm_item["puzzle_id"] == clock_item.get("puzzle_id"):
        return False
    return bool(calm_item.get("fen")) and calm_item["fen"] != clock_item.get("fen")


class NoPairAvailable(RuntimeError):
    """The pool cannot offer two different positions of this kind."""


async def build_pair(db: Any, user_id: str, concept: str, tier: str,
                     source_moment: Optional[Dict[str, Any]] = None,
                     pick=None) -> Dict[str, Any]:
    """Two different positions of one kind: one to play calmly, one on a clock.

    `pick` is the picker, so this can be tested without a database. It
    defaults to the diagnostic's own, which already samples and already
    excludes ids it has served.
    """
    if pick is None:
        from routes.diagnostic import _v2_pick_puzzle as pick  # noqa: N813

    calm_item = await pick(concept, tier, [])
    if not calm_item:
        raise NoPairAvailable(f"no position for {concept}/{tier}")
    clock_item = await pick(concept, tier, [calm_item.get("puzzle_id")])
    if not clock_item:
        raise NoPairAvailable(f"only one position for {concept}/{tier}")
    if not pair_positions_differ(calm_item, clock_item):
        # The picker was asked to exclude the first id, so reaching here means
        # the pool holds the same position twice. Refusing is right: a pair
        # that is secretly one position cannot measure pressure at all.
        raise NoPairAvailable(f"the two positions for {concept} are the same")

    return {
        "pair_id": str(uuid.uuid4()),
        "user_id": user_id,
        "concept": concept,
        "tier": tier,
        "clock_seconds": CLOCK_SECONDS,
        "items": {CALM: calm_item, CLOCK: clock_item},
        "source_moment": source_moment or None,
        "created_at": datetime.now(timezone.utc),
    }


async def record_attempt(db: Any, *, user_id: str, pair_id: str, arm: str,
                         concept: str, puzzle_id: Optional[str],
                         correct: bool, ms: Optional[int],
                         clock_seconds: Optional[int] = None) -> bool:
    """Keep one arm's result and how long it took. Never raises.

    How long it took is the point, not a nicety: "found it calmly" means
    nothing if the calm arm was answered in two seconds, and the brief's
    whole claim is about time.
    """
    if db is None or arm not in ARMS:
        return False
    doc = {
        "user_id": user_id,
        "puzzle_id": puzzle_id,
        "correct": bool(correct),
        "source": "pressure_test",
        "attempted_at": datetime.now(timezone.utc),
        "pressure_test": {
            "pair_id": pair_id,
            "arm": arm,
            "concept": concept,
            "ms": int(ms) if isinstance(ms, (int, float)) else None,
            "clock_seconds": clock_seconds if arm == CLOCK else None,
        },
    }
    try:
        await db[COLLECTION].insert_one(doc)
        return True
    except Exception:                                          # noqa: BLE001
        logger.warning("[pressure_test] could not record %s/%s", pair_id, arm,
                       exc_info=True)
        return False


def read_pair(attempts: List[Dict[str, Any]]) -> Dict[str, Any]:
    """One pair's two arms, its verdict and the times, from stored attempts.

    The newest attempt per arm wins, so a replay of one arm does not leave the
    pair reading both ways at once.
    """
    latest: Dict[str, Dict[str, Any]] = {}
    for row in sorted(attempts, key=lambda r: r.get("attempted_at") or 0):
        arm = ((row.get("pressure_test") or {}).get("arm"))
        if arm in ARMS:
            latest[arm] = row

    def answer(arm: str) -> Optional[bool]:
        return bool(latest[arm].get("correct")) if arm in latest else None

    def took(arm: str) -> Optional[int]:
        return ((latest[arm].get("pressure_test") or {}).get("ms")) if arm in latest else None

    said = verdict(answer(CALM), answer(CLOCK))
    return {
        "calm": {"played": CALM in latest, "correct": answer(CALM), "ms": took(CALM)},
        "clock": {"played": CLOCK in latest, "correct": answer(CLOCK), "ms": took(CLOCK)},
        "verdict": said,
        "next_step": NEXT_STEP[said],
    }


async def pair_result(db: Any, user_id: str, pair_id: str) -> Dict[str, Any]:
    """The verdict for one pair, read back from the store."""
    rows = await db[COLLECTION].find(
        {"user_id": user_id, "pressure_test.pair_id": pair_id}, {"_id": 0},
    ).to_list(20)
    return read_pair(rows)
