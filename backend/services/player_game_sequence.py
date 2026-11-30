"""Put a player's games in order, and say where each one sits.

WHY THIS EXISTS
---------------
Nineteen catalogue rows need a game's POSITION, not its contents. CG-04-01
asks about quality "across consecutive losses". CG-04-06 asks whether early
games in a sitting differ from later ones. CG-04-03 asks whether he requeues
unusually fast after a loss "relative to the player's own normal requeue
timing". None of that is in a game document; it is in the ordering.

This computes the position once. The existing conditioned-rate engine then
treats those positions as ordinary game-level slices, so no second
statistical machine is needed -- same baselines, same significance test,
same refusal to fire on a difference alone.

THE SESSION BOUNDARY IS A CONVENTION, AND SAYS SO
-------------------------------------------------
Measured 2026-11-30 on 15,491 inter-game gaps across the 12 most active
players, the distribution is heavy-tailed with NO clean bimodality. Density
per minute falls monotonically from the 5-10 minute peak (867/min) through
10-15 (321), 15-20 (165), 20-30 (55), 30-45 (29), 45-60 (23), 60-90 (17)
and onward. There is no trough to put a boundary in.

The knee -- where the fall stops being steep -- is around 20 to 30 minutes.
72.4% of all gaps are under an hour.

So SESSION_GAP_MINUTES is a declared convention, not a discovered fact, and
any detector reading it must be run at more than one value to show its
verdict does not depend on the choice. `positions()` takes the gap as an
argument for exactly that reason.

DATES
-----
`played_at_utc` parses on 800 of 800 sampled games and is the field to use.
`date_played` and `played_at_raw` manage 97.8%, `date_played_iso` only
54.2%. The values are STRINGS, not datetimes.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence

# A declared convention. See the module docstring: the gap distribution does
# not contain a boundary, so this is a choice and every result that depends
# on it must be shown at other values too.
SESSION_GAP_MINUTES = 60.0

# "Unusually long" sitting, and "a break", both relative to this corpus.
LONG_SESSION_GAMES = 8
BREAK_MINUTES = 240.0

DATE_FIELDS = ("played_at_utc", "date_played", "played_at_raw",
               "date_played_iso")


def parse_played_at(value: Any) -> Optional[datetime]:
    """Parse the stored timestamp. Returns tz-aware UTC, or None."""
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S",
                    "%Y-%m-%d %H:%M:%S.%f", "%Y.%m.%d %H:%M:%S"):
            try:
                parsed = datetime.strptime(text, fmt)
                break
            except ValueError:
                continue
        else:
            return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def played_at_of(game: Mapping[str, Any]) -> Optional[datetime]:
    """First date field on this game that parses, preferring played_at_utc."""
    for field in DATE_FIELDS:
        got = parse_played_at(game.get(field))
        if got is not None:
            return got
    return None


@dataclass(frozen=True)
class Position:
    """Where one game sits in the player's history."""
    game_id: str
    played_at: datetime
    index: int                       # 0-based over all dated games
    session_id: int
    index_in_session: int
    session_size: int
    gap_before_minutes: Optional[float]
    wins_before: int                 # consecutive, immediately before
    losses_before: int
    rating: Optional[float] = None
    rating_change_before: Optional[float] = None

    @property
    def first_in_session(self) -> bool:
        return self.index_in_session == 0

    @property
    def late_in_session(self) -> bool:
        """In the back third of a sitting that is long enough to have one."""
        return (self.session_size >= 4
                and self.index_in_session >= (2 * self.session_size) // 3)

    @property
    def in_long_session(self) -> bool:
        return self.session_size >= LONG_SESSION_GAMES

    @property
    def after_break(self) -> bool:
        return (self.gap_before_minutes is not None
                and self.gap_before_minutes >= BREAK_MINUTES)


def positions(games: Sequence[Mapping[str, Any]], *,
              session_gap_minutes: float = SESSION_GAP_MINUTES
              ) -> Dict[str, Position]:
    """Order the games and position each one. Undated games are dropped.

    `games` need `game_id`, a date field, and -- for the streak fields --
    `result` and `user_color`. `user_rating` is used for the rating series
    when present.

    Dropping an undated game is deliberate: a game of unknown date cannot be
    placed in a sequence, and guessing its place would invent the very
    structure these detectors measure.
    """
    dated: List[tuple] = []
    for g in games:
        gid = g.get("game_id")
        when = played_at_of(g)
        if not gid or when is None:
            continue
        dated.append((when, str(gid), g))
    dated.sort(key=lambda row: (row[0], row[1]))

    out: Dict[str, Position] = {}
    session_id = 0
    index_in_session = 0
    session_members: List[str] = []
    sessions: Dict[int, List[str]] = {}
    wins = losses = 0
    prev_when: Optional[datetime] = None
    prev_rating: Optional[float] = None

    for index, (when, gid, g) in enumerate(dated):
        gap = None
        if prev_when is not None:
            gap = (when - prev_when).total_seconds() / 60.0
            if gap < 0:
                gap = 0.0
            if gap >= session_gap_minutes:
                sessions[session_id] = session_members
                session_id += 1
                index_in_session = 0
                session_members = []

        rating = g.get("user_rating")
        rating = float(rating) if isinstance(rating, (int, float)) else None
        change = (rating - prev_rating
                  if rating is not None and prev_rating is not None else None)

        out[gid] = Position(
            game_id=gid, played_at=when, index=index, session_id=session_id,
            index_in_session=index_in_session, session_size=0,
            gap_before_minutes=gap, wins_before=wins, losses_before=losses,
            rating=rating, rating_change_before=change)
        session_members.append(gid)
        index_in_session += 1
        prev_when = when
        if rating is not None:
            prev_rating = rating

        # streaks apply to the NEXT game, so update after recording
        result, colour = g.get("result"), g.get("user_color")
        if result in ("1-0", "0-1") and colour in ("white", "black"):
            won = (result == "1-0") == (colour == "white")
            if won:
                wins, losses = wins + 1, 0
            else:
                wins, losses = 0, losses + 1
        else:
            wins = losses = 0

    sessions[session_id] = session_members

    # session_size is only known once the session has ended
    for members in sessions.values():
        size = len(members)
        for gid in members:
            old = out[gid]
            out[gid] = Position(
                game_id=old.game_id, played_at=old.played_at,
                index=old.index, session_id=old.session_id,
                index_in_session=old.index_in_session, session_size=size,
                gap_before_minutes=old.gap_before_minutes,
                wins_before=old.wins_before, losses_before=old.losses_before,
                rating=old.rating,
                rating_change_before=old.rating_change_before)
    return out
