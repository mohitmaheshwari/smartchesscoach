"""
Time Management — what the player's own clock says
==================================================

A clock problem cannot be practised with puzzles. `/training/pattern/
time_collapse` used to render an empty puzzle board while Progress called time
discipline the player's number one focus, so a focus was promoted with nothing
behind it. This module supplies the thing that is actually true: the player's
own clock behaviour, read from the `[%clk]` stamps their games already carry.

Nothing here estimates or infers. Every number is a sum over stamps the
platform recorded, so the page can never make a claim the clock does not
support. See docs/time_management_practice_scope.md.

The design input is `long_thinks_per_game`. On the player this was built from
it is 1.2 — they are not slow, they play at a normal pace and then one or two
decisions balloon. That is what practice has to change; "play faster" would be
the wrong instruction.
"""

import logging
import re
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

_CLK = re.compile(r"\[%clk\s+([0-9:.]+)\]")
_TC_TAG = re.compile(r'\[TimeControl\s+"([^"]*)"\]')

# A think worth naming. Below this the move is ordinary play, not a decision
# that ate the clock.
LONG_THINK_SECONDS = 60

# Games needed before any of this is worth showing. Under this the numbers are
# noise and the surface should stay silent rather than coach from three games.
MIN_GAMES_FOR_PROFILE = 5


def _clock_to_seconds(stamp: str) -> Optional[float]:
    """'0:14:58.3' -> 898.3. None when the stamp is not parseable."""
    try:
        parts = [float(p) for p in str(stamp).split(":")]
    except (TypeError, ValueError):
        return None
    if not parts or len(parts) > 3:
        return None
    while len(parts) < 3:
        parts.insert(0, 0.0)
    hours, minutes, seconds = parts
    return hours * 3600 + minutes * 60 + seconds


def _increment_seconds(time_control: Any) -> int:
    """'900+10' -> 10. Increment has to be added back or every move looks
    faster than it was."""
    text = str(time_control or "")
    if "+" not in text:
        return 0
    try:
        return int(text.split("+", 1)[1].strip())
    except (ValueError, IndexError):
        return 0


def _time_control(game: Dict[str, Any]) -> str:
    """The game's real time control, e.g. '900+10'.

    `games.time_control` mostly holds the platform's category ("rapid",
    "blitz"): 458 of the cohort's 480 games, 17 Dec. The control itself is in
    the PGN tag, so the tag comes first; without it the increment was never
    added back and every think in a 900+10 game read ten seconds short.
    """
    match = _TC_TAG.search(str(game.get("pgn") or ""))
    return ((match.group(1) if match else "") or str(game.get("time_control") or "")).strip()


def _is_daily(time_control: str) -> bool:
    """'1/86400' is a day per move: its "thinks" are hours away from the board.
    Same rule as clock_note.base_and_increment."""
    return "/" in time_control


def _user_lost_on_time(game: Dict[str, Any]) -> bool:
    """Only a real flag-fall counts.

    Results are stored as '1-0'/'0-1', never as prose, so a substring search
    for "time" finds nothing -- a mistake made while building this. The result
    has to be read against the player's colour.
    """
    if str(game.get("termination") or "").lower() != "timeout":
        return False
    result = str(game.get("result") or "")
    is_white = str(game.get("user_color") or "").lower().startswith("w")
    if result == "1-0":
        return not is_white
    if result == "0-1":
        return is_white
    return False


def extract_own_move_times(
    pgn: str, user_is_white: bool, time_control: Any
) -> List[float]:
    """Seconds spent on each of the player's own moves, in order.

    The stamps alternate White, Black, so the player's own readings are every
    other one; time spent on a move is the drop between two consecutive
    readings plus the increment they got back.
    """
    stamps = [_clock_to_seconds(s) for s in _CLK.findall(pgn or "")]
    stamps = [s for s in stamps if s is not None]
    if len(stamps) < 4:
        return []
    mine = stamps[0::2] if user_is_white else stamps[1::2]
    if len(mine) < 2:
        return []
    increment = _increment_seconds(time_control)
    spent: List[float] = []
    for index in range(1, len(mine)):
        delta = mine[index - 1] - mine[index] + increment
        # A negative delta means the platform gave time back (or the stamps are
        # inconsistent); clamp rather than invent a negative think.
        spent.append(max(0.0, delta))
    return spent


def _phase(move_number: int) -> str:
    if move_number <= 10:
        return "moves_1_10"
    if move_number <= 20:
        return "moves_11_20"
    if move_number <= 30:
        return "moves_21_30"
    return "moves_31_plus"


def summarise_game(game: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """One game's clock story, or None when it has no usable stamps."""
    user_is_white = str(game.get("user_color") or "").lower().startswith("w")
    time_control = _time_control(game)
    if _is_daily(time_control):
        return None
    spent = extract_own_move_times(game.get("pgn") or "", user_is_white, time_control)
    if len(spent) < 8:
        return None
    total = sum(spent)
    if total <= 0:
        return None
    longest = max(spent)
    longest_at = spent.index(longest) + 2  # own-move numbering, first delta is move 2
    return {
        "game_id": game.get("game_id"),
        "lost_on_time": _user_lost_on_time(game),
        "seconds_used": round(total),
        "seconds_by_move_10": round(sum(spent[:10])),
        "seconds_by_move_20": round(sum(spent[:20])),
        "longest_think_seconds": round(longest),
        "longest_think_move": longest_at,
        "long_thinks": sum(1 for s in spent if s >= LONG_THINK_SECONDS),
        "moves_counted": len(spent),
    }


def build_time_profile(games: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Aggregate clock behaviour. Pure function so it is testable without a DB.

    `eligible` is False when there is not enough clock data to say anything,
    and the surface must stay silent in that case rather than coach from noise.
    """
    summaries = [s for s in (summarise_game(g) for g in games) if s]
    if len(summaries) < MIN_GAMES_FOR_PROFILE:
        return {
            "eligible": False,
            "reason": "not_enough_clock_data",
            "games_with_clock_data": len(summaries),
            "games_needed": MIN_GAMES_FOR_PROFILE,
            "words": {"not_enough": NOT_ENOUGH_WORDS},
        }

    timeout_losses = [s for s in summaries if s["lost_on_time"]]
    # The timeout losses are the interesting population; fall back to all games
    # when the sample has none, so the numbers still describe something real.
    focus = timeout_losses or summaries

    def _mean(values: List[float]) -> float:
        return (sum(values) / len(values)) if values else 0.0

    pct_by_10 = _mean([
        s["seconds_by_move_10"] / s["seconds_used"] * 100
        for s in focus if s["seconds_used"] > 0
    ])
    pct_by_20 = _mean([
        s["seconds_by_move_20"] / s["seconds_used"] * 100
        for s in focus if s["seconds_used"] > 0
    ])

    phases: Dict[str, int] = {
        "moves_1_10": 0, "moves_11_20": 0, "moves_21_30": 0, "moves_31_plus": 0,
    }
    for s in focus:
        phases[_phase(s["longest_think_move"])] += 1

    burn_moments = sorted(
        (
            {
                "game_id": s["game_id"],
                "move_number": s["longest_think_move"],
                "seconds": s["longest_think_seconds"],
                "lost_on_time": s["lost_on_time"],
            }
            for s in focus
            if s["longest_think_seconds"] >= LONG_THINK_SECONDS
        ),
        key=lambda m: -m["seconds"],
    )

    long_counts = sorted(s["long_thinks"] for s in focus)
    profile = {
        "eligible": True,
        "games_with_clock_data": len(summaries),
        "timeout_losses": len(timeout_losses),
        "timeout_loss_rate_pct": round(len(timeout_losses) / len(summaries) * 100, 1),
        "sample": "timeout_losses" if timeout_losses else "all_games",
        "sample_size": len(focus),
        "pct_clock_by_move_10": round(pct_by_10, 1),
        "pct_clock_by_move_20": round(pct_by_20, 1),
        "avg_longest_think_seconds": round(_mean([s["longest_think_seconds"] for s in focus])),
        "worst_think_seconds": max(s["longest_think_seconds"] for s in focus),
        "long_thinks_per_game": round(_mean([s["long_thinks"] for s in focus]), 1),
        "longest_think_phase": phases,
        "burn_moments": burn_moments[:10],
        # Their clock against the opponent's in the middle of the game, in
        # words (9F clock note scope). `games` must arrive newest first, as
        # get_time_profile sorts them.
        "clock_gap": _clock_gap(games),
        "games_with_long_think": sum(1 for c in long_counts if c >= 1),
        "median_long_thinks": long_counts[len(long_counts) // 2],
    }
    profile["words"] = time_profile_words(profile)
    return profile


# ---------------------------------------------------------------------------
# What the student reads. No digit in any of it (Mohit, 25 Sep: no numbers,
# ever). The numbers above stay in the reply; they only choose the sentence.
# Every cut-off is the plain meaning of its word -- "most" is more than half,
# "many games" is at least half -- so the sentence is true by itself, not
# tuned. Counts behind them, 12 cohort students, 17 Dec:
# chessguru_tasks/FOUNDATION/m9/time_profile_numbers_note.md.
# test_time_profile_words.py walks every sentence below.
# ---------------------------------------------------------------------------
NOT_ENOUGH_WORDS = ("I need a few more games with a clock before I can say anything useful "
                    "about your time. Play a few more and this will fill in on its own.")
FLAG_WORDS = {
    "none": "None of your recent games ended with your clock running out. Here is where your time goes anyway.",
    "some": "Some of your recent games ended with your clock running out.",
    "many": "Many of your recent games ended with your clock running out.",
}
SAMPLE_WORDS = {
    "timeout_losses": "What follows comes from the games you lost on time, so it is your own clock, "
                      "not an average player's.",
    "all_games": "What follows comes from your own recent games, so it is your own clock, "
                 "not an average player's.",
}
# Shares of the time the student USED in the game, not of their clock: a
# student who ends with time left has used less than their clock.
PACE_WORDS = {
    "opening": "You spend most of your time in the opening.",
    "middle": "By the middle of the game, most of the time you use is already gone.",
    "later": "You keep most of your time for the later part of the game.",
}
LONG_THINK_WORDS = {
    "none": "In most of your games, no move takes you a long time.",
    "one": "In many of your games, a move takes you a long time.",
    "few": "In many of your games, a few moves take you a long time.",
    "many": "In many of your games, lots of moves take you a long time.",
}
# No number words either (coordinator, 18 Dec: "one or two", "over a minute"
# went the way of "Three positions").
LONG_THINK_NOTE = "You are not slow. A few decisions per game run long."
THINK_LENGTH_WORDS = {
    "under_a_minute": "a short time",
    "over_a_minute": "a long time",
    "few_minutes": "a very long time",
    "many_minutes": "far longer than any other move",
}
LONGEST_WORDS = "Your longest think took {length}."
WHERE_WORDS = {
    "opening": "In the opening",
    "middle": "In the middle of the game",
    "late": "Late in the game",
}


def think_length(seconds: Any) -> str:
    s = float(seconds or 0)
    if s < 60:
        return "under_a_minute"
    if s < 180:
        return "over_a_minute"
    if s < 600:
        return "few_minutes"
    return "many_minutes"


def where_in_game(move_number: Any) -> str:
    n = int(move_number or 0)
    if n <= 10:
        return "opening"
    if n <= 30:
        return "middle"
    return "late"


def flag_key(timeout_losses: int, games: int) -> str:
    if timeout_losses <= 0:
        return "none"
    return "many" if timeout_losses * 2 >= games else "some"


def pace_key(pct_by_10: float, pct_by_20: float) -> str:
    if pct_by_10 > 50:
        return "opening"
    if pct_by_20 > 50:
        return "middle"
    return "later"


def long_think_key(games_with_long: int, sample: int, median: int) -> str:
    if games_with_long * 2 < sample:
        return "none"
    if median >= 3:
        return "many"
    return "few" if median == 2 else "one"


def time_profile_words(profile: Dict[str, Any]) -> Dict[str, Any]:
    """The sentences the panel shows, chosen from the profile's numbers."""
    long_key = long_think_key(profile["games_with_long_think"], profile["sample_size"],
                              profile["median_long_thinks"])
    return {
        "summary": f'{FLAG_WORDS[flag_key(profile["timeout_losses"], profile["games_with_clock_data"])]} '
                   f'{SAMPLE_WORDS[profile["sample"]]}',
        "pace": PACE_WORDS[pace_key(profile["pct_clock_by_move_10"], profile["pct_clock_by_move_20"])],
        "long_thinks": LONG_THINK_WORDS[long_key],
        "long_thinks_note": LONG_THINK_NOTE if long_key in ("one", "few") else None,
        "longest": LONGEST_WORDS.format(length=THINK_LENGTH_WORDS[think_length(profile["worst_think_seconds"])]),
        "moments": [
            {
                "where": WHERE_WORDS[where_in_game(m["move_number"])],
                "length": THINK_LENGTH_WORDS[think_length(m["seconds"])],
                "lost_on_time": bool(m.get("lost_on_time")),
                "href": f'/game/{m["game_id"]}?move={int(m["move_number"])}',
            }
            for m in profile.get("burn_moments") or []
        ],
    }


def _clock_gap(games: List[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    from services import clock_note

    try:
        return clock_note.gap_summary(clock_note.read_game(g) for g in games)
    except Exception as err:                                   # noqa: BLE001
        logger.warning(f"clock gap could not be read: {err}")
        return None


async def get_time_profile(db, user_id: str, limit: int = 60) -> Dict[str, Any]:
    """Read the player's recent games and summarise their clock use.

    This used to `.sort("date_played_iso", -1)` in Mongo, which was wrong twice
    over: that field is written by a one-off backfill rather than the importer
    (so it froze at 2026-08-31 while games kept arriving), and a descending
    sort puts the rows that lack it last. On the reporting account 155 of 787
    games have no date_played_iso, so "the 60 most recent games" silently
    excluded the newest ones and capped the window at 2026-08-30. Sort in
    Python through the canonical parser instead -- see services/game_dates.py.
    """
    from services.game_dates import sort_games_by_played_at

    try:
        candidates = await db.games.find(
            {"user_id": user_id, "pgn": {"$regex": r"%clk"}},
            {
                "_id": 0, "game_id": 1, "pgn": 1, "user_color": 1,
                "result": 1, "termination": 1, "time_control": 1,
                "date_played": 1, "date_played_iso": 1,
            },
        ).to_list(length=None)
    except Exception as err:
        logger.warning(f"time profile query failed for {user_id}: {err}")
        return {"eligible": False, "reason": "query_failed"}
    games = sort_games_by_played_at(candidates, newest_first=True)[:limit]
    return build_time_profile(games)
