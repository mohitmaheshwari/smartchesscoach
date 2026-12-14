"""The curriculum map: what to teach next (chessguru_tasks/CURRICULUM/scope.md).

One map over lessons that already exist, not a new curriculum:
  - the tactic ladder, data/daily_themes.json (32 ideas; level = the theme's
    typical Lichess puzzle rating; prerequisites = its DRAFT "after" block);
  - the Engine 2 skill tree, data/coaching/skill_tree.json (openings, endgames,
    traps; level = rating_min..rating_max; its own prerequisites).

Where a player stands on each idea uses the existing StudentState vocabulary
(services/personal_curriculum.py), read from evidence that is already stored:
his answers on the idea's puzzles (puzzle_attempts), what his games show
(services/idea_knowledge.py), and the skill tree's learned rule
(coach_memory.learning). Nothing here writes, and there is no new store.

ATTEMPTED IS NOT LEARNED. Only a correct FIRST answer on a puzzle he had never
tried counts as doing it alone: the answer is revealed with every verdict
(services/motif_drill_service.grade_themed), so a later try on the same puzzle
is not independent. The theme drill names the idea, so "alone" here means
"alone, when told which idea to look for"; recall is checked days later.

Ids: "theme:<ladder key>", "skill:<skill_tree id>". The coach-memory topic key
is "lesson:" + id (agreed with the coach-memory window, 14 Dec 2026).

Pure functions take everything they need, so the rules are unit-tested
without a database.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

from services.personal_curriculum import StudentState

DATA = Path(__file__).resolve().parent.parent / "data"

# Lessons the day card can open today (same set as daily_plan.LESSON_KINDS).
# Other skill-tree kinds stay on the map as prerequisites only.
TEACHABLE_SKILL_KINDS = ("opening", "endgame", "trap_set")

# Doing it alone: this many correct first answers, and at least this share of
# all first answers (the same thresholds as idea_knowledge.PUZZLE_*).
ALONE_MIN_CORRECT = 3
ALONE_MIN_SHARE = 0.6
# Recalled: a correct first answer at least this long after doing it alone.
RECALL_AFTER = timedelta(days=3)
# Stuck: this many days of practice without doing it alone; change the method.
STALL_DAYS = 3
# A prerequisite established this recently makes its next idea "the next step".
NEXT_STEP_WINDOW = timedelta(days=14)
# The level window for a NEW tactic idea, around his coaching rating. The floor
# matches daily_plan.THEME_FLOOR_BELOW: an idea far below him is presumed known.
FLOOR_BELOW = 400
CEILING_ABOVE = 350

ESTABLISHED = (StudentState.CAN_DO_ALONE, StudentState.USED_IN_GAMES, StudentState.RELIABLE)
IN_PROGRESS = (StudentState.LEARNING, StudentState.CAN_DO_WITH_HELP)

REASONS = {
    "continue": "We started this. Let's take it a step further.",
    "another_way": "This one has been hard. Let's try it another way, in a real game.",
    "step_back": "Before we go on with {stalled}, let's make sure of this first.",
    "next_step": "You solve {prereq} puzzles on your own now. This builds on it.",
    "opening": "Here it is in a real game in the {opening}, an opening you play.",
    "in_games": "This idea has come up in your own games.",
    "level": "A good next idea at your level.",
}
REASON_ORDER = ("next_step", "opening", "in_games", "level")


# --------------------------------------------------------------------------
# The map
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Idea:
    id: str
    family: str            # "tactic" or "knowledge"
    kind: str              # "theme", or the skill tree's kind
    title: str
    low: int
    high: int
    after: Tuple[str, ...]
    teachable: bool
    order: int             # position on the ladder / in the tree, for stable ties


def _skill_tree() -> Dict[str, dict]:
    raw = json.loads((DATA / "coaching" / "skill_tree.json").read_text(encoding="utf-8"))["skills"]
    return {k: v for k, v in raw.items() if isinstance(v, dict)}


def _ladder() -> Tuple[List[dict], Dict[str, List[str]]]:
    raw = json.loads((DATA / "daily_themes.json").read_text(encoding="utf-8"))
    after = {k: list(v) for k, v in (raw.get("after") or {}).items() if not k.startswith("_")}
    return raw["themes"], after


def build_map(themes: Sequence[Mapping[str, Any]], theme_after: Mapping[str, Sequence[str]],
              skills: Mapping[str, Mapping[str, Any]]) -> Dict[str, Idea]:
    """id -> Idea, ladder first, then the tree. A ladder prerequisite written
    'skill:<id>' points at the tree; a bare key points at the ladder."""
    out: Dict[str, Idea] = {}
    for i, row in enumerate(themes):
        pre = tuple(p if ":" in p else f"theme:{p}" for p in theme_after.get(row["key"], ()))
        out[f"theme:{row['key']}"] = Idea(
            id=f"theme:{row['key']}", family="tactic", kind="theme", title=row["title"],
            low=int(row["median"]), high=int(row["median"]), after=pre, teachable=True, order=i)
    for j, (sid, node) in enumerate(skills.items()):
        out[f"skill:{sid}"] = Idea(
            id=f"skill:{sid}", family="knowledge", kind=str(node.get("kind") or "concept"),
            title=str(node.get("label") or sid), low=int(node.get("rating_min") or 0),
            high=int(node.get("rating_max") or 9999),
            after=tuple(f"skill:{p}" for p in node.get("prerequisites") or ()),
            teachable=node.get("kind") in TEACHABLE_SKILL_KINDS, order=1000 + j)
    return out


_MAP: Dict[str, Idea] = {}


def curriculum_map() -> Dict[str, Idea]:
    if not _MAP:
        themes, after = _ladder()
        _MAP.update(build_map(themes, after, _skill_tree()))
    return _MAP


# --------------------------------------------------------------------------
# Where he stands on one idea
# --------------------------------------------------------------------------
@dataclass
class IdeaStanding:
    state: StudentState = StudentState.NEW
    established_at: Optional[datetime] = None   # when he first did it alone
    last_practised: Optional[datetime] = None
    practice_days: int = 0                      # days with answers before doing it alone
    first_tries: int = 0
    first_correct: int = 0
    recalled: bool = False
    needs_reinforcement: bool = False
    from_games: bool = False                    # established by his games, not by lessons
    tried_puzzles: frozenset = field(default_factory=frozenset)

    @property
    def established(self) -> bool:
        return self.state in ESTABLISHED


def standing_from_attempts(attempts: Iterable[Mapping[str, Any]],
                           games_row: Optional[Mapping[str, Any]] = None) -> IdeaStanding:
    """One idea's standing. `attempts`: {puzzle_id, correct, at} for this idea,
    any order. `games_row`: its idea_knowledge row ({found, missed, state})."""
    rows = sorted((a for a in attempts if a.get("at") is not None), key=lambda a: a["at"])
    s = IdeaStanding()
    seen: set = set()
    any_correct = False
    days_before_alone: set = set()
    for a in rows:
        pid = a.get("puzzle_id")
        first = pid not in seen
        seen.add(pid)
        ok = bool(a.get("correct"))
        any_correct = any_correct or ok
        s.last_practised = a["at"]
        if s.established_at is None:
            days_before_alone.add(a["at"].date())
        if not first:
            continue
        s.first_tries += 1
        if ok:
            s.first_correct += 1
        if s.established_at is None:
            if s.first_correct >= ALONE_MIN_CORRECT and s.first_correct >= ALONE_MIN_SHARE * s.first_tries:
                s.established_at = a["at"]
        else:
            if ok and a["at"] - s.established_at >= RECALL_AFTER:
                s.recalled = True
            s.needs_reinforcement = not ok      # the latest fresh answer decides
    s.tried_puzzles = frozenset(seen)
    s.practice_days = len(days_before_alone)
    if s.established_at is not None:
        s.state = StudentState.RELIABLE if s.recalled else StudentState.CAN_DO_ALONE
    elif any_correct:
        s.state = StudentState.CAN_DO_WITH_HELP
    elif rows:
        s.state = StudentState.LEARNING
    games_row = games_row or {}
    if games_row.get("state") == "knows" and s.state not in (StudentState.RELIABLE,):
        # His games show he finds it (idea_knowledge: found at least twice and
        # at least as often as missed). Not a rate; a crude "he uses it".
        s.state = StudentState.USED_IN_GAMES
        s.from_games = True
    return s


def standing_from_skill(learned: bool, seen: int) -> IdeaStanding:
    """A skill-tree lesson: the tree's own learned rule (coach_memory.is_learned)."""
    if learned:
        return IdeaStanding(state=StudentState.CAN_DO_ALONE)
    return IdeaStanding(state=StudentState.LEARNING if seen else StudentState.NEW)


# --------------------------------------------------------------------------
# The NEW rule
# --------------------------------------------------------------------------
def _presumed(idea: Idea, standing: Optional[IdeaStanding], rating: int) -> bool:
    """Far below his level and nothing says otherwise: counted as known for
    prerequisites only (never shown to him as something he has done)."""
    if standing and standing.state in IN_PROGRESS:
        return False
    if idea.family == "tactic":
        return idea.high < rating - FLOOR_BELOW
    return idea.high < rating


def _met(pid: str, ideas: Mapping[str, Idea], standings: Mapping[str, IdeaStanding], rating: int) -> bool:
    st = standings.get(pid)
    if st and st.established:
        return True
    idea = ideas.get(pid)
    return idea is not None and _presumed(idea, st, rating)


def _in_window(idea: Idea, rating: int) -> bool:
    if idea.family == "tactic":
        return rating - FLOOR_BELOW <= idea.low <= rating + CEILING_ABOVE
    return idea.low <= rating <= idea.high


def ready_ideas(ideas: Mapping[str, Idea], standings: Mapping[str, IdeaStanding], rating: int,
                family: Optional[str] = None) -> List[Idea]:
    """Not yet established, prerequisites in place, at his level, teachable."""
    out = []
    for idea in ideas.values():
        if family and idea.family != family:
            continue
        st = standings.get(idea.id)
        if not idea.teachable or (st and st.established) or not _in_window(idea, rating):
            continue
        if _presumed(idea, st, rating):
            continue
        if all(_met(p, ideas, standings, rating) for p in idea.after):
            out.append(idea)
    return out


def _payload(idea: Idea, standing: Optional[IdeaStanding], code: str, ideas: Mapping[str, Idea],
             **words: str) -> Dict[str, Any]:
    return {
        "id": idea.id, "topic_key": f"lesson:{idea.id}", "family": idea.family, "kind": idea.kind,
        "title": idea.title, "level": idea.low,
        "state": (standing.state if standing else StudentState.NEW).value,
        "reason_code": code, "reason_text": REASONS[code].format(**words),
        "after": [ideas[p].title for p in idea.after if p in ideas],
    }


def next_new(ideas: Mapping[str, Idea], standings: Mapping[str, IdeaStanding], rating: int, *,
             now: datetime, family_order: Sequence[str] = ("tactic", "knowledge"),
             opening_ideas: Optional[Mapping[str, str]] = None,
             missed: Sequence[str] = ()) -> Optional[Dict[str, Any]]:
    """The next new idea for this player, and why. None only when the map has
    nothing at all for him.

    `opening_ideas`: idea id -> an opening he plays that a real teaching game
    for the idea is in (from the prepared teaching game). `missed`: idea ids
    his games show him missing (idea_knowledge.to_teach), most missed first."""
    opening_ideas = opening_ideas or {}
    missed_set = set(missed)
    for family in family_order:
        picked = _continue(ideas, standings, rating, family)
        if picked:
            return picked
        ready = ready_ideas(ideas, standings, rating, family)
        if not ready:
            continue
        ranked = sorted((_reason(i, ideas, standings, now, opening_ideas, missed_set) + (i,) for i in ready),
                        key=lambda r: (REASON_ORDER.index(r[0]), r[2].low, r[2].order))
        code, words, idea = ranked[0]
        return _payload(idea, standings.get(idea.id), code, ideas, **words)
    return None


def _reason(idea: Idea, ideas: Mapping[str, Idea], standings: Mapping[str, IdeaStanding], now: datetime,
            opening_ideas: Mapping[str, str], missed: set) -> Tuple[str, Dict[str, str]]:
    fresh = [p for p in idea.after
             if (st := standings.get(p)) and st.established and st.established_at
             and now - st.established_at <= NEXT_STEP_WINDOW]
    if fresh:
        latest = max(fresh, key=lambda p: standings[p].established_at)
        return "next_step", {"prereq": _lower(ideas[latest].title)}
    if idea.id in opening_ideas:
        return "opening", {"opening": opening_ideas[idea.id]}
    if idea.id in missed:
        return "in_games", {}
    return "level", {}


def _continue(ideas: Mapping[str, Idea], standings: Mapping[str, IdeaStanding], rating: int,
              family: str) -> Optional[Dict[str, Any]]:
    """Stay with an idea he has started and not yet done alone. Stuck for
    STALL_DAYS: step back to a prerequisite he lacks, else change the method."""
    started = [(st.last_practised, ideas[i]) for i, st in standings.items()
               if i in ideas and ideas[i].family == family and ideas[i].teachable
               and st.state in IN_PROGRESS and st.last_practised is not None]
    if not started:
        return None
    _, idea = max(started, key=lambda t: t[0])
    st = standings[idea.id]
    if st.practice_days < STALL_DAYS:
        return _payload(idea, st, "continue", ideas)
    for p in idea.after:
        pre = ideas.get(p)
        if pre and pre.teachable and not (standings.get(p) and standings[p].established):
            return _payload(pre, standings.get(p), "step_back", ideas, stalled=_lower(idea.title))
    return {**_payload(idea, st, "another_way", ideas), "medium": "game"}


def _lower(title: str) -> str:
    return title[:1].lower() + title[1:] if title and not title[:2].isupper() else title
