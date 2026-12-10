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

# --- The clock arm's budget, measured ---------------------------------------
#
# Set from prod on 2026-12-10: 114,457 sampled move_observations rows with a
# clock and a cp_loss. Bucketed by the clock they were actually DECIDING on,
# which is `time_left_seconds + time_spent_seconds` -- smartchesscoach-93
# pointed out that time_left is what remains AFTER the move, so a student who
# had two minutes and thought for ninety seconds ends on thirty and was never
# short of time. Bucketing on the stored field alone would have mislabelled
# exactly the slow thinks this test is about. What students spend per move:
#
#   clock at start    median spent   p75     p90
#   under 15s             1.0s       1.9s    3.0s
#   15-30s                1.8s       3.1s    5.6s
#   30-60s                2.5s       5.2s   10.0s
#   60-120s               3.4s       6.9s   12.7s
#   over 300s             4.9s      11.3s   23.6s
#
# So 30 seconds -- my first guess -- was not pressure at all. A student with
# under fifteen seconds moves in about one. Ten seconds is the p90 of what
# they spend with 30-60 seconds on the clock: generous against real behaviour,
# and still inside the range where the hurry is real.
#
# One caveat, stated because it is not in the numbers: a puzzle needs
# orientation time that a move in a game they have been following does not.
# That argues for the p90 rather than the median, which is what this is.
CLOCK_SECONDS = 10

#: Never ask for a move in less than this, whatever a student's own pace says.
MIN_CLOCK_SECONDS = 6
#: And never call it a clock if it is this generous.
MAX_CLOCK_SECONDS = 20

# --- What the same data says about the WHOLE IDEA, which has to be said -----
#
# Error rate (cp_loss >= 100) by the clock they were deciding on, same sample:
#
#   under 15s  17.3%      60-120s   18.7%
#   15-30s     18.9%      120-300s  16.3%
#   30-60s     17.5%      over 300s 17.9%
#
# Across the entire clock range that is 16.3% to 18.9%, and it is not monotone:
# students with under fifteen seconds (17.3%) do BETTER than students with two
# to five minutes' worth of thinking time behind them (18.7% at 60-120s), and
# better than the 15-30s band. So "players are worse when short of time" is
# NOT visible as a population effect in our own data. The spread is two and a
# half points and the ordering does not follow the story.
#
# This does not sink the test, because the test is not a population claim: the
# brief asks for THIS student calm versus hurried, against other students at
# their level. It does bound what the test may ever say. A student whose own
# gap is the size of the population's (2-3 points) cannot be distinguished
# from noise by any number of pairs we would realistically serve, so this test
# can only ever report a LARGE personal gap, and must stay silent otherwise.
# That is what `read_student` enforces.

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


#: How many times the pool is asked before giving up on a theme. A pool with
#: no position on the theme must not spin: 388 rows in all on 2026-12-10, and
#: a dozen per concept and tier.
MAX_DRAWS = 24


class NoPairAvailable(RuntimeError):
    """The pool cannot offer two different positions of this kind."""


def has_theme(item: Dict[str, Any], theme: Optional[str]) -> bool:
    """Is this pool position actually about the thing the student got wrong?

    smartchesscoach-93's point, and it is a real one: the pool's
    `piece_safety` holds both "take their loose piece" and "save your own
    piece". They are different questions, so a pair drawn on the concept alone
    can test something the student never got wrong. `themes` comes from
    lichess and is the only thing that separates them.
    """
    if not theme:
        return True
    return theme in (item.get("themes") or [])


async def build_pair(db: Any, user_id: str, concept: str, tier: str,
                     source_moment: Optional[Dict[str, Any]] = None,
                     theme: Optional[str] = None, pick=None) -> Dict[str, Any]:
    """Two different positions of one kind: one to play calmly, one on a clock.

    `pick` is the picker, so this can be tested without a database. It
    defaults to the diagnostic's own, which already samples and already
    excludes ids it has served.

    `theme` narrows the kind further; see has_theme. A pool that cannot offer
    two positions on the theme raises rather than quietly widening to the
    concept, because a pair that tests the wrong question is worse than no
    pair: it produces a verdict about something the student never got wrong.
    """
    if pick is None:
        from routes.diagnostic import _v2_pick_puzzle as pick  # noqa: N813

    # Drawn with the ids already seen excluded, until two match the theme or
    # the pool runs out. Bounded so a pool with no matching theme cannot spin.
    seen: List[str] = []
    on_theme: List[Dict[str, Any]] = []
    for _ in range(MAX_DRAWS):
        item = await pick(concept, tier, list(seen))
        if not item:
            break
        if item.get("puzzle_id"):
            seen.append(item["puzzle_id"])
        if has_theme(item, theme):
            on_theme.append(item)
        if len(on_theme) == 2:
            break

    if len(on_theme) < 2:
        raise NoPairAvailable(
            f"the pool cannot offer two {concept}/{tier} positions"
            + (f" on {theme}" if theme else ""))
    calm_item, clock_item = on_theme[0], on_theme[1]
    if not pair_positions_differ(calm_item, clock_item):
        # The picker was asked to exclude the first id, so reaching here means
        # the pool holds the same position twice. Refusing is right: a pair
        # that is secretly one position cannot measure pressure at all.
        raise NoPairAvailable(f"the two positions for {concept} are the same")

    return {
        "pair_id": str(uuid.uuid4()),
        "user_id": user_id,
        "concept": concept,
        "theme": theme,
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


# ---------------------------------------------------------------------
# One pair is an observation. A verdict needs several that agree.
# ---------------------------------------------------------------------
#: How many agreeing pairs before the coach may say it plainly.
#:
#: Why three is enough, stated exactly rather than asserted. Take the null
#: that this student has the SAME chance q of finding the move on either arm,
#: so there is no pressure effect at all. One pair reads "pressure" only when
#: they find it calmly and miss it on the clock, which under that null has
#: probability q(1-q) -- at most 0.25, at q = 0.5. Three pairs in a row, each
#: on a different position, is therefore at most 0.25 ** 3 = 1.6%.
#:
#: That is a worst case and it needs no estimate of q, which is why three is
#: defensible where one is not: a single pair is up to a one-in-four
#: coincidence. It is a bound on THIS reading, not a p-value for the student's
#: whole profile.
PAIRS_FOR_A_VERDICT = 3

#: The bound above, for whoever writes the coach's words.
AGREEING_PAIRS_WORST_CASE_P = 0.25 ** PAIRS_FOR_A_VERDICT

SEEN_SO_FAR = "seen_so_far"


def read_student(pair_reports: List[Dict[str, Any]]) -> Dict[str, Any]:
    """What the coach may say, given every pair this student has played.

    `pair_reports` are `read_pair` outputs. Unfinished pairs and pairs that
    read "can't tell" are counted but never settle anything.

    The coach may say "I know it is the clock" only when the same reading has
    come back from PAIRS_FOR_A_VERDICT different pairs and no other reading
    has come back as often. Until then `settled` is False and the verdict is
    SEEN_SO_FAR: the coach says what it has seen and tries another pair, which
    is what the brief asks for and also all these numbers can carry.
    """
    counts: Dict[str, int] = {}
    for report in pair_reports:
        said = report.get("verdict")
        if said in (NOT_KNOWN_YET, PRESSURE, KNOWS_IT):
            counts[said] = counts.get(said, 0) + 1

    completed = sum(counts.values())
    leader, best = None, 0
    for said, n in sorted(counts.items()):
        if n > best:
            leader, best = said, n
    runner_up = max((n for said, n in counts.items() if said != leader), default=0)

    settled = bool(leader) and best >= PAIRS_FOR_A_VERDICT and best > runner_up
    return {
        "pairs_played": len(pair_reports),
        "pairs_that_said_something": completed,
        "counts": counts,
        "settled": settled,
        "verdict": leader if settled else SEEN_SO_FAR,
        "leaning": leader,
        "pairs_still_needed": 0 if settled else max(
            PAIRS_FOR_A_VERDICT - best, 1),
        "next_step": NEXT_STEP[leader] if settled else "test_again",
        "worst_case_p": AGREEING_PAIRS_WORST_CASE_P if settled else None,
    }


async def student_result(db: Any, user_id: str,
                         concept: Optional[str] = None) -> Dict[str, Any]:
    """Every pair this student has played, and what may be said about them."""
    match: Dict[str, Any] = {"user_id": user_id, "source": "pressure_test"}
    if concept:
        match["pressure_test.concept"] = concept
    rows = await db[COLLECTION].find(match, {"_id": 0}).to_list(500)

    by_pair: Dict[str, List[Dict[str, Any]]] = {}
    for row in rows:
        pair_id = (row.get("pressure_test") or {}).get("pair_id")
        if pair_id:
            by_pair.setdefault(pair_id, []).append(row)

    reports = {pair_id: read_pair(rs) for pair_id, rs in by_pair.items()}
    out = read_student(list(reports.values()))
    out["pairs"] = reports
    return out


async def clock_budget_for(db: Any, user_id: str) -> int:
    """This student's own hurry, not the average student's.

    The default above is the population's p90. A student who habitually moves
    in one second is not hurried by ten, and one who takes twenty is being
    rushed rather than tested. So the budget follows their own time spent when
    their own clock was low, capped either side.

    Falls back to the measured default whenever there is not enough of their
    own history, which is most new students.
    """
    try:
        rows = await db["move_observations"].find(
            {"user_id": user_id, "time_left_seconds": {"$lt": 60, "$ne": None}},
            {"_id": 0, "time_spent_seconds": 1},
        ).to_list(400)
    except Exception:                                          # noqa: BLE001
        return CLOCK_SECONDS

    spent = sorted(r["time_spent_seconds"] for r in rows
                   if isinstance(r.get("time_spent_seconds"), (int, float))
                   and r["time_spent_seconds"] >= 0)
    if len(spent) < 30:
        # Too little of their own evidence to prefer it to the measurement.
        return CLOCK_SECONDS
    p90 = spent[min(int(len(spent) * 0.9), len(spent) - 1)]
    return int(max(MIN_CLOCK_SECONDS, min(MAX_CLOCK_SECONDS, round(p90))))
