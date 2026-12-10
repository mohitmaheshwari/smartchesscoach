"""The moments a student went wrong with the clock running down.

The one reader for this. The calm-then-clock test starts from what it returns,
and "why does this person lose" counts the same moments.

It says what happened, never why: a miss on a low clock is a reason to ask and
to test, not a reason to tell a student they panic.

THE CLOCK. `move_observations` already stores both clocks for every move with
one in its PGN: `time_left_seconds` and `time_spent_seconds`. The first is what
was left AFTER the move, so it is not the clock he was looking at: a student
who starts with two minutes and thinks for ninety seconds ends on thirty, and
was not short of time. What he had is the two added together (an increment makes
that a few seconds generous, so it errs towards leaving a move out).

THE CONCEPT is `diagnostic_pool`'s own name, with the puzzle theme that asks the
same question. Each kind is a fact about the board that was proved when the game
was read. A kind with no honest match in the pool says so with `concept: None`:
putting a piece where it can be taken is a mistake about your own move, and
every piece_safety puzzle asks you to find a move instead.

Read-only, and bounded by the student's last few games.
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Mapping, Optional

LOW_CLOCK_S = 60       # "mistakes under a minute", the line already measured
CALM_CLOCK_S = 120
RECENT_GAMES = 40
#: Every move of a bullet game is short of time, and a daily game has no clock to feel.
NO_CLOCK_TO_FEEL = ("bullet", "ultrabullet", "daily", "correspondence")

#: kind -> (diagnostic_pool.concept, the theme the puzzle must carry)
CONCEPTS: Dict[str, tuple] = {
    "free_piece": ("piece_safety", "hangingPiece"),
    "mate_in_one": ("mate_patterns", "mateIn1"),
    "unsafe_square": (None, None),
}

FIELDS = {
    "_id": 0, "game_id": 1, "move_number": 1, "move_san": 1,
    "time_left_seconds": 1, "time_spent_seconds": 1,
    "destination_safety_exact.eligible": 1, "destination_safety_exact.fires": 1,
    "destination_safety_exact.outcome": 1,
    "tactic_opportunity.free_material.eligible": 1, "tactic_opportunity.free_material.fires": 1,
    "tactic_opportunity.free_material.coachable": 1,
    "tactic_opportunity.mate_in_one.eligible": 1, "tactic_opportunity.mate_in_one.fires": 1,
    "tactic_opportunity.mate_in_one.coachable": 1,
}


def clock_before(row: Mapping[str, Any]) -> Optional[float]:
    """Seconds on his clock when he started thinking. None when it is not known."""
    left, spent = row.get("time_left_seconds"), row.get("time_spent_seconds")
    if not isinstance(left, (int, float)) or not isinstance(spent, (int, float)):
        return None
    return round(left + spent, 1)


def what_happened(row: Mapping[str, Any]) -> Optional[tuple]:
    """(kind, "missed" | "found") for the one decision this move was, or None.

    A chance passed over for something at least as good is neither: he did not
    miss it, and it does not show he saw it."""
    chances = row.get("tactic_opportunity") or {}
    for kind, name in (("mate_in_one", "mate_in_one"), ("free_piece", "free_material")):
        one = chances.get(name) or {}
        if one.get("eligible") is True:
            if one.get("fires") is False:
                return kind, "found"
            return (kind, "missed") if one.get("coachable") is True else None
    safe = row.get("destination_safety_exact") or {}
    if safe.get("eligible") is True:
        if safe.get("fires") is True:
            return "unsafe_square", "missed"
        return ("unsafe_square", "found") if safe.get("outcome") == "handled" else None
    return None


def moments_from(rows: Iterable[Mapping[str, Any]], games: Iterable[Mapping[str, Any]],
                 kind: Optional[str] = None) -> Dict[str, Any]:
    """`low_clock_misses`, with the reads done. `games` newest first."""
    order = {str(g["game_id"]): (n, g) for n, g in enumerate(games)
             if str(g.get("time_control") or "").lower() not in NO_CLOCK_TO_FEEL}
    missed: List[Dict[str, Any]] = []
    calm: Dict[str, List[Dict[str, Any]]] = {}
    counts = {"games": len(order), "with_clock": 0, "low_clock_chances": 0, "low_clock_missed": 0}
    for row in rows:
        at = order.get(str(row.get("game_id")))
        had, seen = clock_before(row), what_happened(row)
        if at is None or had is None:
            continue
        counts["with_clock"] += 1
        if not seen or (kind and seen[0] != kind):
            continue
        n, game = at
        color = "black" if game.get("user_color") == "black" else "white"
        number = int(row.get("move_number") or 0)
        moment = {
            "game_id": str(row["game_id"]), "move_number": number,
            "ply": number * 2 - (color == "white"), "color": color, "played": row.get("move_san"),
            "clock_seconds": had, "spent_seconds": row["time_spent_seconds"],
            "kind": seen[0], "concept": CONCEPTS[seen[0]][0], "theme": CONCEPTS[seen[0]][1], "_order": n,
        }
        if had < LOW_CLOCK_S:
            counts["low_clock_chances"] += 1
            if seen[1] == "missed":
                counts["low_clock_missed"] += 1
                missed.append(moment)
        elif had >= CALM_CLOCK_S and seen[1] == "found":
            calm.setdefault(seen[0], []).append(moment)
    newest = lambda m: (m["_order"], -m["move_number"])  # noqa: E731
    for m in missed:
        m["found_calmly"] = [{k: c[k] for k in ("game_id", "move_number", "clock_seconds", "played")}
                             for c in sorted(calm.get(m["kind"], []), key=newest)[:3]]
    # One he has shown he can do comes first: only there can the clock be the reason.
    missed.sort(key=lambda m: (not m["concept"], not m["found_calmly"], newest(m)))
    for m in missed:
        m.pop("_order")
    return {"moments": missed, "counts": counts}


async def low_clock_misses(db: Any, user_id: str, *, kind: Optional[str] = None,
                           limit: int = 3) -> Dict[str, Any]:
    """{"moments": [...], "counts": {...}}: the best starting point first, or none.

    Each moment: game_id, move_number, ply, color, played, clock_seconds (what he
    had when he started thinking), spent_seconds, kind, concept, theme, and
    found_calmly, up to three times he found the same kind with time to think.
    `counts` is how much was looked at, so "none" is never read as "never".
    """
    games = await db.games.find(
        {"user_id": user_id, "is_analyzed": True, "platform": {"$ne": "coach"}, "played_at_utc": {"$ne": None}},
        {"_id": 0, "game_id": 1, "user_color": 1, "time_control": 1},
    ).sort("played_at_utc", -1).to_list(length=RECENT_GAMES)
    ids = [str(g["game_id"]) for g in games]
    rows = await db.move_observations.find(
        {"user_id": user_id, "game_id": {"$in": ids}}, FIELDS).to_list(length=RECENT_GAMES * 150) if ids else []
    out = moments_from(rows, games, kind)
    return {**out, "moments": out["moments"][:limit]}


__all__ = ["CONCEPTS", "clock_before", "low_clock_misses", "moments_from", "what_happened"]
