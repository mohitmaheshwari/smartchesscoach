"""How much time the student had when a move was made.

A stored move, and a PGN's `%clk`, both carry the clock AFTER the move. Reading
that as "how much time was left to think" calls a move short of time when the
student had minutes and spent them on it: a two-minute think that ends with 8
seconds left is a long think, not a rush. Everything that talks about the clock
asks here instead.

One plain rule: if we do not know, the answer is None, and the caller says
nothing about the clock.
"""
from __future__ import annotations

from typing import Any, Dict, Optional

# "Short of time" in anything said to the student. Two values because they
# were already two claims before this module, and changing which claim a page
# makes is not this module's business.
LOW_CLOCK_SECONDS = 60.0
VERY_LOW_CLOCK_SECONDS = 30.0


def _seconds(value: Any) -> Optional[float]:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value) if value >= 0 else None


def clock_before(left: Any, spent: Any, increment: Any = 0) -> Optional[float]:
    """Seconds on the clock when the student started thinking, or None.

    `left` is the clock after the move, `spent` the time the move took. A stored
    move does not carry its increment, so with increment 0 the answer is a few
    seconds generous: it can miss a short clock, never invent one.
    """
    after, used = _seconds(left), _seconds(spent)
    if after is None or used is None:
        return None
    return max(0.0, after + used - (_seconds(increment) or 0.0))


def row_clock_before(row: Any) -> Optional[float]:
    """The same, for a stored move observation."""
    if not isinstance(row, dict):
        return None
    return clock_before(row.get("time_left_seconds"), row.get("time_spent_seconds"))


def was_short_of_time(row: Any, below: float = VERY_LOW_CLOCK_SECONDS) -> bool:
    """True only when we KNOW the student had less than `below` to think with."""
    before = row_clock_before(row)
    return before is not None and before < below


def low_clock_expression(below: float = LOW_CLOCK_SECONDS) -> Dict[str, Any]:
    """`was_short_of_time` as a Mongo condition.

    Both clocks must be present. Mongo sorts null below every number, so a bare
    `$lt` would count every move with no clock as a move made in a hurry.
    """
    return {"$and": [
        {"$gte": ["$time_left_seconds", 0]},
        {"$gte": ["$time_spent_seconds", 0]},
        {"$lt": [{"$add": ["$time_left_seconds", "$time_spent_seconds"]}, below]},
    ]}
