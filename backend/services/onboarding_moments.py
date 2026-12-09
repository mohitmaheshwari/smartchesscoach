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

_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "data", "onboarding_moments.json")


@lru_cache(maxsize=1)
def load_moments() -> Dict[str, Dict[str, Any]]:
    """item_id -> {moment, rating, why, move}. Empty if the file is missing:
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
                  moments: Mapping[str, Mapping[str, Any]]) -> Optional[str]:
    """The next item_id for this student, or None when there is nothing left."""
    usable = [i for i in candidates if i in moments]
    if not usable:
        return None
    done = lesson_attempts(attempts)
    target = start_rating or START_RATING
    for a in done:
        target += {"correct": STEP, "incorrect": -STEP}.get(a.get("verdict"), 0)

    turn = len(done)
    wanted = [MOMENT_ORDER[(turn + k) % len(MOMENT_ORDER)] for k in range(len(MOMENT_ORDER))]
    for kind in wanted:
        of_kind = [i for i in usable if moments[i]["moment"] == kind]
        if of_kind:
            return min(of_kind, key=lambda i: (abs(moments[i]["rating"] - target), i))
    return None
