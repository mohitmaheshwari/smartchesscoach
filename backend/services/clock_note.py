"""The after-game clock note: how the student's clock compared with the
opponent's, and one clock habit that the student's own games back.

Scope: chessguru_tasks/FOUNDATION/m9/9F_clock_note_scope.md, signed by Mohit
17 Dec, Version A: no numbers ever reach the student. Every figure here
chooses a sentence and never appears in one (published-text rule, 25 Sep).

Read from the PGN's `%clk` stamps only (services/pgn_clock_parser). A game
with no clocks, an untimed or daily game, or one that ends before the middle
of the game gives no note: when we do not know, we say nothing.

The numbers below were locked on the 12-student cohort copy (330 games that
reached move 25; 17 Dec, scratchpad m9f/lock.py). They are recorded in the
scope, section "Locked numbers".
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Mapping, Optional

from services.pgn_clock_parser import halfmove_index, parse_clocks_from_pgn

TOPIC = "time_management"

MIDDLE_MOVE = 25
HABIT_MOVE = 30
ENDING_MOVE = 35

# "Behind": my clock minus theirs is at least this share of the base time.
# Cohort: below it 13 of 65 games were lost on time (20%) and the mean score
# was 0.40; above it 25 of 265 (9%) and 0.53. It is about the cohort's lower
# quartile (-21%).
BEHIND_SHARE = 0.25
# "More than twice your time" at the ending.
TWICE = 2.0

# Habit "keep_a_third": still have this share of the base clock at HABIT_MOVE.
KEEP_SHARE = 1.0 / 3.0
# A habit is backed only by the student's own games. For keep_a_third: both
# groups (kept / not kept) hold at least HABIT_MIN_GAMES games and the kept
# group's mean score is at least KEEP_MIN_SCORE_GAP higher. Cohort: S07 +0.45
# (9 v 13 games) and S08 +0.31 (7 v 10) pass; the next, S05 and S12, are +0.14.
HABIT_MIN_GAMES = 5
KEEP_MIN_SCORE_GAP = 0.25
# For twice_your_time: at least TWICE_MIN_GAMES games where they had more than
# twice the student's time at ENDING_MOVE, at least TWICE_MIN_TIMEOUTS of them
# lost on time, and that rate at least TWICE_RATE_FACTOR times the rate in the
# other games. Cohort: S11 4/13 v 0/5, S07 3/12 v 0/4, S05 4/8 v 1/15 and
# S08 4/5 v 0/9 pass; S01 and S09 have only 3 such games.
TWICE_MIN_GAMES = 5
TWICE_MIN_TIMEOUTS = 3
TWICE_RATE_FACTOR = 2.0

HABITS = ("keep_a_third", "twice_your_time")

# What the student reads. No digit in any of them (test_clock_note.py).
_LINES = {
    "middle": "By the middle of the game you had used much more of your clock than they had.",
    "middle_twice": "By the middle of the game they had more than twice your time.",
    "ending": "By the ending you had used much more of your clock than they had.",
    "ending_twice": "By the ending they had more than twice your time.",
}
_HABIT_LINES = {
    "keep_a_third": "Next game: keep a third of your clock for the middle of the game. "
                    "Your good games look like that.",
    "twice_your_time": "Next game: when they have twice your time, stop hunting for the best move. "
                       "Play safe moves fast.",
}

_TC_TAG = re.compile(r'\[TimeControl\s+"([^"]*)"\]')


def base_and_increment(pgn: str, stored: Any = None) -> Optional[tuple]:
    """(base, increment) in seconds, or None for daily, untimed or unknown."""
    match = _TC_TAG.search(pgn or "")
    text = (match.group(1) if match else "") or str(stored or "")
    text = text.strip()
    if not text or "/" in text:
        return None
    parts = text.split("+")
    if len(parts) > 2 or not all(p.isdigit() for p in parts):
        return None
    base = int(parts[0])
    inc = int(parts[1]) if len(parts) == 2 else 0
    return (base, inc) if base > 0 else None


def read_game(game: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The clock facts of one game, or None when it has none to give.

    `at[n]` is (student's clock, opponent's clock) right after Black's move n,
    which is when both have made n moves.
    """
    pgn = str(game.get("pgn") or "")
    colour = str(game.get("user_color") or "")
    if "%clk" not in pgn or colour not in ("white", "black"):
        return None
    timing = base_and_increment(pgn, game.get("time_control"))
    if not timing:
        return None
    base, inc = timing
    clocks = parse_clocks_from_pgn(pgn)
    other = "black" if colour == "white" else "white"
    at: Dict[int, tuple] = {}
    for n in (MIDDLE_MOVE, HABIT_MOVE, ENDING_MOVE):
        black_idx = halfmove_index(n, "black")
        if black_idx >= len(clocks):
            break
        mine = clocks[halfmove_index(n, colour)]
        theirs = clocks[halfmove_index(n, other)]
        if mine is None or theirs is None:
            break
        at[n] = (float(mine), float(theirs))
    result = str(game.get("result") or "")
    won = result == ("1-0" if colour == "white" else "0-1")
    lost = result == ("0-1" if colour == "white" else "1-0")
    return {
        "game_id": game.get("game_id"),
        "base": base,
        "increment": inc,
        "at": at,
        "score": 1.0 if won else 0.0 if lost else 0.5,
        "lost_on_time": lost and str(game.get("termination") or "") == "timeout",
    }


def _behind(pair: tuple, base: int) -> bool:
    mine, theirs = pair
    return (mine - theirs) / base <= -BEHIND_SHARE


def _twice(pair: tuple) -> bool:
    mine, theirs = pair
    return theirs > TWICE * mine


def note_line(read: Optional[Mapping[str, Any]]) -> Optional[Dict[str, str]]:
    """The clock line for this game, or None when they were not behind.

    The ending is told when the game reached it and they were behind there,
    or the opponent had more than twice their time there: late in a game the
    share of the base can be small while the ratio is not (G-S11-03: 31
    seconds against 2:34 at move 35 is 20% of the base and five times less
    time). Otherwise the middle of the game, when they were behind there.
    """
    if not read:
        return None
    at, base = read["at"], read["base"]
    pair = at.get(ENDING_MOVE)
    if pair and (_behind(pair, base) or _twice(pair)):
        key = "ending_twice" if _twice(pair) else "ending"
        return {"key": key, "line": _LINES[key], "move": ENDING_MOVE}
    pair = at.get(MIDDLE_MOVE)
    if pair and _behind(pair, base):
        key = "middle_twice" if _twice(pair) else "middle"
        return {"key": key, "line": _LINES[key], "move": MIDDLE_MOVE}
    return None


def _mean(values: List[float]) -> float:
    return sum(values) / len(values)


def choose_habit(reads: Iterable[Optional[Mapping[str, Any]]]) -> Optional[Dict[str, Any]]:
    """The one habit the student's own games back, or None.

    keep_a_third comes first when both are backed: it acts earlier, before
    the clock is short. The returned dict carries the counts that backed it,
    for review; the student never sees them.
    """
    games = [r for r in reads if r]
    at_habit = [r for r in games if HABIT_MOVE in r["at"]]
    kept = [r for r in at_habit if r["at"][HABIT_MOVE][0] >= KEEP_SHARE * r["base"]]
    short = [r for r in at_habit if r["at"][HABIT_MOVE][0] < KEEP_SHARE * r["base"]]
    if len(kept) >= HABIT_MIN_GAMES and len(short) >= HABIT_MIN_GAMES:
        gap = _mean([r["score"] for r in kept]) - _mean([r["score"] for r in short])
        if gap >= KEEP_MIN_SCORE_GAP:
            return {"habit": "keep_a_third", "line": _HABIT_LINES["keep_a_third"],
                    "backed_by": {"kept_games": len(kept), "short_games": len(short),
                                  "score_gap": round(gap, 2)}}

    at_end = [r for r in games if ENDING_MOVE in r["at"]]
    twice = [r for r in at_end if _twice(r["at"][ENDING_MOVE])]
    rest = [r for r in at_end if not _twice(r["at"][ENDING_MOVE])]
    flagged = sum(1 for r in twice if r["lost_on_time"])
    if len(twice) >= TWICE_MIN_GAMES and flagged >= TWICE_MIN_TIMEOUTS:
        rate = flagged / len(twice)
        rest_rate = (sum(1 for r in rest if r["lost_on_time"]) / len(rest)) if rest else 0.0
        if rate >= TWICE_RATE_FACTOR * rest_rate:
            return {"habit": "twice_your_time", "line": _HABIT_LINES["twice_your_time"],
                    "backed_by": {"twice_games": len(twice), "twice_lost_on_time": flagged,
                                  "other_games": len(rest), "other_rate": round(rest_rate, 2)}}
    return None


def habit_outcome(read: Optional[Mapping[str, Any]], habit: Optional[str]) -> Optional[str]:
    """"handled", "missed", or None when this game gave no chance for the habit.

    keep_a_third     a chance when the game reached HABIT_MOVE; kept when the
                     clock there was at least KEEP_SHARE of the base.
    twice_your_time  a chance when they had more than twice the student's time
                     at ENDING_MOVE; kept when the student did not lose on time.
    None (no habit)  the clock gap itself: a chance when the game reached the
                     middle; kept when they were not behind there.
    """
    if not read:
        return None
    at, base = read["at"], read["base"]
    if habit == "keep_a_third":
        pair = at.get(HABIT_MOVE)
        if not pair:
            return None
        return "handled" if pair[0] >= KEEP_SHARE * base else "missed"
    if habit == "twice_your_time":
        pair = at.get(ENDING_MOVE)
        if not pair or not _twice(pair):
            return None
        return "missed" if read["lost_on_time"] else "handled"
    pair = at.get(MIDDLE_MOVE)
    if not pair:
        return None
    return "missed" if _behind(pair, base) else "handled"


RECENT_GAMES = 10
GAP_MIN_GAMES = 3
_GAP_LINES = {
    "most": "In most of your recent games you were well behind on the clock by the middle of the game.",
    "some": "In some of your recent games you were well behind on the clock by the middle of the game.",
    "none": "In your recent games you kept up with their clock in the middle of the game.",
}


def gap_summary(reads_newest_first: Iterable[Optional[Mapping[str, Any]]]) -> Optional[Dict[str, Any]]:
    """The time-profile panel's row: their clock against the opponent's in the
    middle of the game, over the most recent games that reached it. Words only."""
    games = [r for r in reads_newest_first if r and MIDDLE_MOVE in r["at"]][:RECENT_GAMES]
    if len(games) < GAP_MIN_GAMES:
        return None
    behind = sum(1 for r in games if _behind(r["at"][MIDDLE_MOVE], r["base"]))
    key = "most" if behind * 2 > len(games) else "some" if behind else "none"
    return {"key": key, "line": _GAP_LINES[key], "games": len(games), "behind": behind}


def habit_of_topic(doc: Optional[Mapping[str, Any]]) -> Optional[str]:
    """The habit the coach last gave on the time_management topic."""
    for ev in reversed(list((doc or {}).get("events") or [])):
        if ev.get("type") == "advice_given" and ev.get("habit") in HABITS:
            return str(ev["habit"])
    return None


def ref_ply(read: Mapping[str, Any], colour: str, move: int) -> int:
    """The student's ply at `move`, for a game_move ref (1-based half-move)."""
    return halfmove_index(move, colour) + 1


__all__ = [
    "BEHIND_SHARE", "HABITS", "TOPIC", "base_and_increment", "choose_habit", "gap_summary",
    "habit_of_topic", "habit_outcome", "note_line", "read_game", "ref_ply",
]
