"""The principles the coach teaches, and which habit points to which principle.

Everything a person might want to change lives in
`backend/data/coaching_principles.json`: the sentence the student reads, the
level it starts at, when it does not apply, and the habit tags. Adding or
rewording a principle is an edit to that file and nothing else.

Mohit, 2026-12-10: a coach does not hand a beginner a puzzle, he teaches the
idea first; and a slip by a strong player is not something to "improve". So a
focus carries one of two kinds of teaching:

  weakness    he really does go wrong here
      doesnt_know   teach the idea
      didnt_see     he knows it; give him a habit to use at the board
  next_idea   nothing is really wrong; the next idea for his level

Every habit below 1000 starts as `doesnt_know`: a beginner who drops pieces
about as often as other beginners still needs the idea taught. Comparing him
with his level decides whether it is a weakness, never whether he knows it.

Pure: no database, no engine.
"""
from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional

LIBRARY_PATH = Path(__file__).resolve().parent.parent / "data" / "coaching_principles.json"

WEAKNESS = "weakness"
NEXT_IDEA = "next_idea"
DOESNT_KNOW = "doesnt_know"
DIDNT_SEE = "didnt_see"


@lru_cache(maxsize=1)
def library() -> Dict[str, Any]:
    with open(LIBRARY_PATH, encoding="utf-8") as handle:
        return json.load(handle)


@lru_cache(maxsize=1)
def _principles() -> Dict[str, Dict[str, Any]]:
    return {p["id"]: p for p in library()["principles"]}


@lru_cache(maxsize=1)
def _habits() -> Dict[str, Dict[str, Any]]:
    return {h["detector"]: h for h in library()["habits"]}


def principle(principle_id: Optional[str]) -> Optional[Dict[str, Any]]:
    return _principles().get(str(principle_id or ""))


def habit(detector_id: Optional[str]) -> Optional[Dict[str, Any]]:
    return _habits().get(str(detector_id or ""))


def habit_for_focus(topic_key: Optional[str],
                    detector_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """The habit behind a focus: the exact detector, else the topic's main one."""
    exact = habit(detector_id)
    if exact:
        return exact
    for row in library()["habits"]:
        if row.get("topic") == topic_key and row.get("topic_default"):
            return row
    return None


def level_of(rating: Any) -> str:
    """His level, on the same four bands the peer rates use.

    No rating reads as a beginner: teaching someone an idea he already has
    costs him a minute, skipping one he lacks costs him games.
    """
    from deterministic_coach_service import get_rating_band

    try:
        value = int(rating)
    except (TypeError, ValueError):
        value = 0
    return get_rating_band(max(0, value))["name"]


def _level(key: str) -> Dict[str, Any]:
    levels = library()["levels"]
    return next((row for row in levels if row["key"] == key), levels[0])


def tag(habit_row: Optional[Mapping[str, Any]], level: str,
        worse_than_level: bool = False) -> Optional[Dict[str, str]]:
    """Which principle this habit teaches at this level, and why.

    `worse_than_level` means his games show he goes wrong clearly more than
    players of his level. Then he does not know it yet, whatever we guessed.
    None when the habit has no good principle: say nothing rather than pad.
    """
    if not habit_row:
        return None
    reason = DOESNT_KNOW if worse_than_level else habit_row["guess"].get(level, DIDNT_SEE)
    principle_id = habit_row["teach"].get(reason)
    if not principle(principle_id):
        return None
    return {"reason": reason, "principle_id": principle_id}


def next_ideas(level: str, taught: Iterable[str] = ()) -> List[Dict[str, Any]]:
    """The ideas to teach at this level that he can also practise, in order.

    Ideas he has already had a turn on go last, so a student who stays with
    us moves through the list instead of being handed the first one for ever.
    A principle without a `practice_topic` is skipped: there is no position of
    his to show it on yet.
    """
    done = set(taught)
    rows = [principle(pid) for pid in _level(level)["teach_first"]]
    usable = [row for row in rows if row and row.get("practice_topic")]
    return sorted(usable, key=lambda row: row["id"] in done)


def teaching_for_focus(focus: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """What this focus teaches, in the student's words, or None.

    The focus document stores only ids, so a corrected sentence reaches every
    student at once. A focus picked before this existed has nothing stored and
    is read from its topic and rating.
    """
    stored = dict(focus.get("teaching") or {})
    level = level_of(focus.get("rating_used"))
    kind = NEXT_IDEA if stored.get("kind") == NEXT_IDEA else WEAKNESS
    reason = stored.get("reason")
    row = principle(stored.get("principle_id"))
    status = stored.get("lesson_status") or "new"
    if row and kind == WEAKNESS:
        # The focus names the habit it was picked on. An idea that habit does
        # not teach was chosen by mistake: a student who misses checkmates was
        # taught forks, then given checkmates to solve.
        exact = habit(focus.get("detector_quality_id"))
        if exact and row["id"] not in exact["teach"].values():
            row, status = None, "new"
    if row is None:
        if kind == NEXT_IDEA:
            row = next((idea for idea in next_ideas(level)
                        if idea["practice_topic"] == focus.get("topic_key")), None)
            reason = DOESNT_KNOW
        else:
            found = tag(habit_for_focus(focus.get("topic_key"),
                                        focus.get("detector_quality_id")), level)
            row = principle(found["principle_id"]) if found else None
            reason = found["reason"] if found else None
    if row is None:
        return None
    return {
        "kind": kind,
        "reason": reason or DOESNT_KNOW,
        "principle_id": row["id"],
        "principle": row["say"],
        "not_when": row.get("not_when"),
        "title": row.get("title"),
        "lesson_status": status,
    }


def puzzles_for(principle_id: Optional[str]) -> Optional[Dict[str, Any]]:
    """The puzzles that practise this idea, or None when its topic's own do.

    The lesson and the puzzles after it read the same principle, so they
    cannot be about two different things.
    """
    row = principle(principle_id) or {}
    spec = row.get("puzzles")
    if not spec:
        return None
    return {**spec, "principle_id": row["id"], "title": row.get("title"),
            "say": row["say"]}


def review_work(store: str, row: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """Which focus a piece of game-review work counts toward, or None.

    Game review keeps its own names ("threat_awareness"), and no focus is
    called that, so work done there never counted toward what the student was
    working on. `row` is a document from that store. None means it does not
    say what it was about, which is not the same as it being about nothing.
    """
    if store == "player_accepted_causes":
        name = row.get("fundamental")
    elif store == "reply_check_responses":
        named = (row.get("derived") or {}).get("reply_names_the_capture")
        name = "named_the_capture" if named is True else None
    else:
        name = None
    for entry in library()["review_names"]:
        if name and entry["store"] == store and entry["name"] == name:
            return {"topics": list(entry["topics"]),
                    "principle_id": entry.get("principle")}
    return None


__all__ = [
    "DIDNT_SEE", "DOESNT_KNOW", "NEXT_IDEA", "WEAKNESS", "habit",
    "habit_for_focus", "level_of", "library", "next_ideas", "principle",
    "puzzles_for",
    "review_work", "tag", "teaching_for_focus",
]
