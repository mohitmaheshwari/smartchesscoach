"""Which first-lesson position comes next, and what is said about it.

docs/meet_your_coach_scope.md, Scene 3. The positions and their proved
explanations are built by scripts/build_onboarding_moments.py; nothing here
decides anything about chess.
"""

from __future__ import annotations

import json
import os
from functools import lru_cache
from typing import Any, Dict, Iterable, List, Mapping, Optional

CONTEXT = "first_lesson"

# What you notice, what you would play, what you expect back.
MOMENT_ORDER = ("notice", "move", "reply")

# CHOSEN, not measured. Where the first position sits when nothing is known
# about the student, and how far each answer moves the next one. The bank's
# easiest "reply" position is 1196, so a finer step would change nothing.
START_RATING = 1000
STEP = 200
# CHOSEN, not measured. How far from the target a position of the wanted kind
# may sit before the nearest position of any kind is served instead. The bank
# has no "move" position under 1267 and no "reply" under 1196, so without it a
# student who said they play a bit got a 1267 position second, whatever they
# answered first.
REACH = 300

# What the student said they want to change (lib/coachingMotivations.js) picks
# which kind of position comes first; the other two follow in the usual order.
# Only the order: the level still comes from their games or their own answer.
LEAD_FOR_MOTIVATION = {
    "repeat_mistakes": "reply",
    "lose_winning_games": "reply",
    "stuck_rating": "move",
    "get_stronger": "move",
    "enjoy_learning": "notice",
}

_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "data", "onboarding_moments.json")


@lru_cache(maxsize=1)
def load_moments() -> Dict[str, Dict[str, Any]]:
    """item_id -> {moment, rating, why, move, and for "notice" kind and note}. Empty if the file is missing:
    the lesson then goes on without positions rather than serving one it
    cannot explain."""
    try:
        with open(_PATH, encoding="utf-8") as fh:
            return json.load(fh)["items"]
    except FileNotFoundError:
        return {}


def lesson_attempts(attempts: Iterable[Mapping[str, Any]]) -> List[Mapping[str, Any]]:
    return sorted((a for a in attempts if a.get("context") == CONTEXT),
                  key=lambda a: str(a.get("created_at") or ""))


def choose_moment(candidates: Iterable[str], attempts: Iterable[Mapping[str, Any]],
                  start_rating: Optional[int],
                  moments: Mapping[str, Mapping[str, Any]],
                  lead: Optional[str] = None) -> Optional[str]:
    """The next item_id for this student, or None when there is nothing left.

    `lead` is the kind of moment to start the rotation with (see
    LEAD_FOR_MOTIVATION); unknown or None keeps MOMENT_ORDER."""
    usable = [i for i in candidates if i in moments]
    if not usable:
        return None
    done = lesson_attempts(attempts)
    target = start_rating or START_RATING
    for a in done:
        target += {"correct": STEP, "incorrect": -STEP}.get(a.get("verdict"), 0)

    order = MOMENT_ORDER
    if lead in MOMENT_ORDER:
        at = MOMENT_ORDER.index(lead)
        order = MOMENT_ORDER[at:] + MOMENT_ORDER[:at]
    turn = len(done)
    wanted = [order[(turn + k) % len(order)] for k in range(len(order))]

    def gap(i: str) -> int:
        return abs(moments[i]["rating"] - target)

    # Within a kind of moment, a question they have not met yet comes before
    # another of the same: two knight forks in one lesson taught one idea twice.
    met: Dict[str, int] = {}
    for a in done:
        sort = (moments.get(str(a.get("item_id"))) or {}).get("kind")
        if sort:
            met[sort] = met.get(sort, 0) + 1

    for kind in wanted:
        near = [i for i in usable if moments[i]["moment"] == kind and gap(i) <= REACH]
        if near:
            return min(near, key=lambda i: (met.get(moments[i].get("kind"), 0), gap(i), i))
    # Nothing of a wanted kind is near their level: the right level matters
    # more than the variety.
    return min(usable, key=lambda i: (gap(i), wanted.index(moments[i]["moment"])
                                      if moments[i]["moment"] in wanted else len(wanted), i))
