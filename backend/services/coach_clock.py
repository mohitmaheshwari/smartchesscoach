"""The clock in a Play with Coach game, counted by the server.

Why this exists. Both clocks on the board were frozen. `user_time_remaining`
was lowered in exactly one place -- `coach_play/coach_game_session.py:885`,
inside `make_player_move` -- and nothing in production calls that function;
the only references are the re-export in `coach_play/__init__.py` and a test
asserting the endpoint does NOT use it. `coach_time_remaining` was lowered
nowhere at all. So a student watched two clocks sit at the starting time for
a whole game.

The server owns the time. The browser draws it and never decides it: a clock
the client can set is a clock the client can cheat, and two browsers on the
same game would disagree.

WHAT THIS DELIBERATELY DOES NOT DO: end a game. A clock that reaches zero
shows zero and play continues. Losing on time needs a rule for games a
student walks away from, and that rule is Mohit's to give. Until then nothing
here may end anything -- `test_the_clock_never_ends_the_game` holds that
shut.

Real elapsed time is charged, uncapped and unforgiven, because that is what a
chess clock does: walk away from a real board and your clock runs. The thing
that would be wrong is ending the game on it, and that is the part being
held. Capping or forgiving the gap here would be writing the missing rule in
a place nobody would look for it.
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional, Tuple

#: A coach session spells its time control in MINUTES plus seconds -- "15+10"
#: is fifteen minutes with a ten-second increment. This is NOT the PGN
#: spelling: `services/move_time_fact.py` parses "600+5", where the base is in
#: SECONDS. Two formats, two parsers, on purpose. Mixing them turns a 15-minute
#: game into a 15-second one.
DEFAULT_BASE_SECONDS = 900.0
DEFAULT_INCREMENT_SECONDS = 10.0


def base_and_increment(time_control: Optional[str]) -> Tuple[float, float]:
    """Seconds of base time and seconds of increment, from "15+10".

    Same rule as `coach_game_session.start_coach_session`, so a session and
    its clock cannot disagree about how long the game is.
    """
    if not time_control:
        return DEFAULT_BASE_SECONDS, DEFAULT_INCREMENT_SECONDS
    parts = str(time_control).split("+")
    if len(parts) != 2:
        return DEFAULT_BASE_SECONDS, DEFAULT_INCREMENT_SECONDS
    try:
        base = float(parts[0]) * 60.0
        increment = float(parts[1])
    except (TypeError, ValueError):
        return DEFAULT_BASE_SECONDS, DEFAULT_INCREMENT_SECONDS
    if base <= 0 or increment < 0:
        return DEFAULT_BASE_SECONDS, DEFAULT_INCREMENT_SECONDS
    return base, increment


def as_datetime(value: object) -> Optional[datetime]:
    """A stored timestamp as an aware datetime, or None if it is not one.

    `last_move_at` is written as an ISO string by this module and by
    `coach_game_session`, but older sessions hold a BSON date, and sessions
    older still hold null. All three arrive here.
    """
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str) and value.strip():
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
    return None


def elapsed_since(last_move_at: object, now: datetime) -> Optional[float]:
    """Seconds the side to move has been thinking, or None if unknowable.

    None is not zero and the caller must not treat it as zero-with-a-shrug:
    it means nobody ever stamped a move on this session, so there is no
    instant to measure from. Every game in flight when this ships is in that
    state. Measuring from `created_at` instead would bill a week-old session
    for the whole week on its next move.

    A negative gap means the clocks disagree, not that time ran backwards, so
    it is read as zero rather than as a refund.
    """
    started = as_datetime(last_move_at)
    if started is None:
        return None
    return max(0.0, (now - started).total_seconds())


def charge(
    remaining: object,
    last_move_at: object,
    now: datetime,
    increment: float,
) -> Tuple[float, Optional[float]]:
    """What this side's clock reads after its move, and what it was charged.

    Returns `(remaining_after, charged_seconds)`. `charged_seconds` is None
    when nothing could be measured, which is the first move of a session that
    predates this code.

    Zero is a floor AND a trapdoor. A clock at zero stays at zero: the
    increment does not bring it back to life. Without that, a student whose
    time ran out would watch their clock climb back up by the increment every
    move, which says the opposite of what a flag means.
    """
    try:
        current = float(remaining)
    except (TypeError, ValueError):
        current = DEFAULT_BASE_SECONDS
    if current <= 0:
        return 0.0, None

    spent = elapsed_since(last_move_at, now)
    if spent is None:
        # Stamp now, charge nothing, and do NOT pay the increment either: an
        # increment is payment for a move that was timed, and this one wasn't.
        return current, None

    try:
        bonus = float(increment)
    except (TypeError, ValueError):
        bonus = 0.0
    return max(0.0, current - spent + bonus), spent


def clock_fields(
    session: object,
    mover: str,
    now: datetime,
) -> dict:
    """The `$set` for one move: the mover's clock, and the new stamp.

    `mover` is "player" or "coach", spelled as `move_history[].by` spells it,
    so a caller cannot pass one vocabulary and have it silently mean the
    other.

    Only the mover's clock moves. The other side's is untouched -- that is how
    the coach's thinking time stays off the student's clock, and the one
    timestamp written here is both the end of the mover's think and the start
    of the opponent's.
    """
    if mover not in {"player", "coach"}:
        raise ValueError(f"mover must be 'player' or 'coach', not {mover!r}")

    doc = session if isinstance(session, dict) else {}
    field = "user_time_remaining" if mover == "player" else "coach_time_remaining"
    base, increment = base_and_increment(doc.get("time_control"))
    current = doc.get(field)
    if current is None:
        current = base

    after, charged = charge(current, doc.get("last_move_at"), now, increment)
    fields = {field: after, "last_move_at": now.isoformat()}
    if charged is not None:
        fields[f"{field}_charged"] = round(charged, 3)
    return fields


def shown_clocks(session: object, now: datetime) -> dict:
    """Both clocks plus the anchor the browser needs to draw a running one.

    The browser is given the numbers AND the instant they were true at, so it
    can tick the side to move without a clock of its own. `server_now` is sent
    so a browser whose own clock is wrong can measure the offset instead of
    trusting itself.

    `ticking` names the side whose clock is running, or None when the game is
    over -- a finished game must not keep counting on anyone's screen.
    """
    doc = session if isinstance(session, dict) else {}
    base, _increment = base_and_increment(doc.get("time_control"))

    def _value(field: str) -> float:
        raw = doc.get(field)
        try:
            return max(0.0, float(raw))
        except (TypeError, ValueError):
            return base

    over = bool(doc.get("game_over")) or str(doc.get("status") or "") in {
        "completed", "abandoned"
    }
    ticking = None
    if not over:
        history = doc.get("move_history") or []
        last_by = (history[-1] or {}).get("by") if history else None
        # Nobody has moved yet, or the coach moved last: the student is to
        # move. Read from the move list rather than from whose turn the FEN
        # says it is, because a session started from a chosen position can
        # begin on either side.
        ticking = "coach" if last_by == "player" else "player"

    return {
        "user_time_remaining": _value("user_time_remaining"),
        "coach_time_remaining": _value("coach_time_remaining"),
        "last_move_at": (as_datetime(doc.get("last_move_at")) or now).isoformat(),
        "clock_anchored_at": (as_datetime(doc.get("last_move_at")) or now).isoformat(),
        "server_now": now.isoformat(),
        "clock_ticking_for": ticking,
    }
