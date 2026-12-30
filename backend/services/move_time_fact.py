"""One plain fact about the clock, on one big mistake (SCOPE_STEP2.md).

The review already carries a clock line about the WHOLE game
(`clock_practice.review_line`, four sentences in `clock_note.py`). This adds a
fact about a single move, and only on a move graded mistake or blunder.

Two sentences, and nothing else:

    "You were nearly out of time when you played this."
    "You spent a long time on this move."

Both are facts. Neither says the clock caused the mistake, and neither gives
the student a label. That restraint is measured, not stylistic:

  * The cohort is NOT worse when low on time -- error rate 0.119 on a low
    clock against 0.127 otherwise, z = -0.75, and no student clears a
    threshold corrected for eleven comparisons. So "time pressure is your
    weakness" is unsupported and is out of scope.
  * The draft's third sentence ended "and still chose this". Those words imply
    the thinking caused the mistake. `conditioned_rate_definitions.py`
    CG-02-12 records the opposite confound: people think longer on harder
    positions, so a slow move going wrong may be difficulty. The words were
    cut.
  * A sentence for "plenty of time, played at once" was dropped: it fires on
    1.2-3.9 per cent of big mistakes, because these students rarely blunder
    fast while they still have time.

THRESHOLDS ARE PERCENTILES, NOT SECONDS. A fixed number of seconds means a
different thing in each time control: spending two seconds is 45.9 per cent of
all blitz moves but 4.7 per cent of rapid-with-increment moves, where the
median move already takes 16.7 seconds. Absolute cuts covered 27.5 / 35.5 /
70.1 / 11.4 per cent across the four families -- not one product. p10/p90
covers 27.9 / 30.4 / 34.8 / 28.6. Measured in
`chessguru_tasks/TIME_CONTEXT/logs/step2_coverage_run1.log` over 14,704 moves.

Per student, from their own play. A shared cut can be badly wrong for one
person: S03's own cut covers 25.1 per cent of their big mistakes where the
cohort cut covers 10.7, and S11's own covers 27.0 against the cohort's 54.8.
Where a student has their own cut, own and cohort pick the same fact 89.6 per
cent of the time, which is why the scope treats a shared cut as a reasonable
stand-in rather than a different feature.

V1 HAS NO STAND-IN. A student without enough of their own play in a family
gets silence, not a borrowed cut. `facts_for_game` carries the reason.

NO FLOOR. A one-second floor was considered for the dropped sentence and
measured to do the opposite of its purpose: it RAISED blitz coverage from 30.4
to 32.7 per cent. With that sentence gone it protects nothing.

Nothing here reads the engine, and nothing here is written to a store.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

# The two sentences. No digits, ever: a student-facing string with a number in
# it is a project-wide rule, locked by test_time_fact_says_no_numbers.py.
NEARLY_OUT = "You were nearly out of time when you played this."
LONG_TIME = "You spent a long time on this move."

SENTENCES: Dict[str, str] = {
    "nearly_out_of_time": NEARLY_OUT,
    "long_time": LONG_TIME,
}

#: Only these two grades get a time fact.
BIG_MISTAKES = frozenset({"mistake", "blunder"})

LOW_PERCENTILE = 10
HIGH_PERCENTILE = 90

#: Below this many of a student's own moves in a family, V1 says nothing at
#: all. The scope asks for a cohort cut here; see `facts_for_game` for why
#: this version stays silent instead.
MIN_MOVES_FOR_OWN = 200

#: A base time under this many seconds is blitz, at or above it is rapid.
BLITZ_UNDER_SECONDS = 600


def family_of(base_seconds: Optional[float], increment_seconds: Optional[float]) -> Optional[str]:
    """Which time-control family a game belongs to, or None if unparsed.

    Same rule as the measurement run, so the cuts computed there mean the same
    thing here: under ten minutes is blitz, and any increment at all is its own
    family, because an increment changes how a move is spent far more than the
    base does.
    """
    if base_seconds is None:
        return None
    try:
        base = float(base_seconds)
    except (TypeError, ValueError):
        return None
    if base <= 0:
        return None
    try:
        inc = float(increment_seconds or 0)
    except (TypeError, ValueError):
        inc = 0.0
    return ("blitz" if base < BLITZ_UNDER_SECONDS else "rapid") + ("_inc" if inc > 0 else "")


def percentile(sorted_values: Sequence[float], p: float) -> Optional[float]:
    """The p-th percentile by nearest rank on an already sorted sequence.

    Deliberately the same arithmetic as `step2_coverage.py:35`, down to the
    rounding, so the thresholds this ships with are the ones that produced the
    measured coverage. A different interpolation would quietly move every cut.
    """
    if not sorted_values:
        return None
    last = len(sorted_values) - 1
    i = min(last, max(0, int(round(p / 100.0 * last))))
    return sorted_values[i]


def _numbers(values: Iterable[Any]) -> List[float]:
    out: List[float] = []
    for v in values:
        if v is None or isinstance(v, bool):
            continue
        try:
            f = float(v)
        except (TypeError, ValueError):
            continue
        if f >= 0:
            out.append(f)
    return out


def cuts_from(
    time_left: Iterable[Any],
    time_spent: Iterable[Any],
) -> Optional[Dict[str, Any]]:
    """The two thresholds for one (student, family), or None if too little data.

    `time_left` and `time_spent` are every move of that student in that family
    -- not only their mistakes. The cut describes how this person normally
    plays this time control; judging a mistake against only other mistakes
    would make the fact circular.
    """
    lefts = sorted(_numbers(time_left))
    spents = sorted(_numbers(time_spent))
    n = min(len(lefts), len(spents))
    if n == 0:
        return None
    low = percentile(lefts, LOW_PERCENTILE)
    high = percentile(spents, HIGH_PERCENTILE)
    if low is None or high is None:
        return None
    return {
        "left_below": low,
        "spent_above": high,
        "moves": n,
        "own": n >= MIN_MOVES_FOR_OWN,
    }


def fact_key(
    grade: Optional[str],
    time_left: Optional[float],
    time_spent: Optional[float],
    cuts: Optional[Mapping[str, Any]],
) -> Optional[str]:
    """Which fact this move earns, or None for silence.

    Silence is the default and the common case: roughly two thirds of big
    mistakes get nothing. A move with no clock, or a game whose time control
    did not parse, gets no line and no placeholder.

    "Nearly out of time" wins when both are true. Being almost out of time is
    the more concrete thing to tell someone, and saying two clock sentences
    about one move would read as a lecture.
    """
    if not cuts:
        return None
    if (grade or "").strip().lower() not in BIG_MISTAKES:
        return None

    left = _numbers([time_left])
    spent = _numbers([time_spent])

    if left and cuts.get("left_below") is not None and left[0] < float(cuts["left_below"]):
        return "nearly_out_of_time"
    if spent and cuts.get("spent_above") is not None and spent[0] > float(cuts["spent_above"]):
        return "long_time"
    return None


def fact_for(
    grade: Optional[str],
    time_left: Optional[float],
    time_spent: Optional[float],
    cuts: Optional[Mapping[str, Any]],
) -> Optional[Dict[str, str]]:
    """`{"key", "text"}` for one move, or None.

    The caller renders `text` as-is. It never contains a number, so there is
    nothing to format and nothing a student can read as a score.
    """
    key = fact_key(grade, time_left, time_spent, cuts)
    if not key:
        return None
    return {"key": key, "text": SENTENCES[key]}


#: Everything the two reads below need, and nothing else.
_MOVE_FIELDS = {
    "_id": 0, "game_id": 1, "move_number": 1, "execution_quality": 1,
    "time_left_seconds": 1, "time_spent_seconds": 1,
}
_GAME_FIELDS = {"_id": 0, "game_id": 1, "time_control": 1}

#: Hard cap on rows pulled for one page load.
_MAX_MOVES = 60000


def parse_time_control(value: Any) -> Tuple[Optional[float], Optional[float]]:
    """"600+5" or "600" -> (base seconds, increment seconds)."""
    if value is None:
        return None, None
    text = str(value).strip().lower()
    if not text or text in {"-", "unlimited", "none"}:
        return None, None
    base, _, inc = text.partition("+")
    try:
        base_s = float(base.strip())
    except (TypeError, ValueError):
        return None, None
    try:
        inc_s = float(inc.strip()) if inc.strip() else 0.0
    except (TypeError, ValueError):
        inc_s = 0.0
    return base_s, inc_s


async def facts_for_game(db, user_id: str, game_id: str) -> List[Dict[str, Any]]:
    """The time facts for one game's big mistakes, newest data, no cache.

    Two indexed reads and no engine call:

      * `games` for this student, projected to game_id and time_control, to
        learn which of their games share this game's time-control family.
      * `move_observations` for this student, projected to five fields. This
        is the same read `behaviour_profile.py:238` already makes on a request
        path, over the same collection, and `user_id` is indexed
        (`scripts/backfill_move_observations.py:74`).

    One read serves both jobs: this game's graded moves, and the whole family's
    clock spread that the cuts come from. `game_analyses` is never touched --
    those documents are ~301 KB each and must not be read on a request.

    V1 LIMIT, deliberate and flagged: a student without MIN_MOVES_FOR_OWN moves
    in this family gets SILENCE, not a cohort cut. The scope asks for a cohort
    fallback, and that is right, but a trustworthy cohort cut has to be
    precomputed over this product's own players; the only cohort numbers that
    exist today come from eleven research students, and borrowing another
    population's pace to tell a child they were "nearly out of time" would be
    a claim about them made from somebody else's clock. Silence is the honest
    default until that cut is computed here.
    """
    if not user_id or not game_id:
        return []

    games = await db.games.find({"user_id": user_id}, _GAME_FIELDS).to_list(5000)
    family_by_game: Dict[str, Optional[str]] = {}
    for g in games:
        gid = g.get("game_id")
        if gid:
            family_by_game[gid] = family_of(*parse_time_control(g.get("time_control")))

    this_family = family_by_game.get(game_id)
    if not this_family:
        return []

    moves = await db.move_observations.find(
        {"user_id": user_id}, _MOVE_FIELDS
    ).to_list(_MAX_MOVES)

    here: List[Mapping[str, Any]] = []
    lefts: List[Any] = []
    spents: List[Any] = []
    for row in moves:
        gid = row.get("game_id")
        if gid == game_id:
            here.append(row)
        if family_by_game.get(gid) == this_family:
            lefts.append(row.get("time_left_seconds"))
            spents.append(row.get("time_spent_seconds"))

    if not here:
        return []
    cuts = cuts_from(lefts, spents)
    if not cuts or not cuts.get("own"):
        return []
    return facts_for_moves(here, cuts)


def facts_for_moves(
    moves: Iterable[Mapping[str, Any]],
    cuts: Optional[Mapping[str, Any]],
) -> List[Dict[str, Any]]:
    """One entry per qualifying move, in move order.

    Each input row needs `move_number`, a grade, and the two clock fields --
    the names `move_observations` already uses. Rows without a move number are
    dropped rather than guessed at, because the review attaches these by move
    number and a wrong attachment would put the sentence on someone else's
    move.
    """
    out: List[Dict[str, Any]] = []
    for row in moves or []:
        number = row.get("move_number")
        if number is None:
            continue
        try:
            number = int(number)
        except (TypeError, ValueError):
            continue
        fact = fact_for(
            row.get("execution_quality"),
            row.get("time_left_seconds"),
            row.get("time_spent_seconds"),
            cuts,
        )
        if fact:
            out.append({"move_number": number, **fact})
    out.sort(key=lambda r: r["move_number"])
    return out
