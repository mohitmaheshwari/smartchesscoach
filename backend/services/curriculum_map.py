"""The curriculum map: what to teach next (chessguru_tasks/CURRICULUM/scope.md).

One map over lessons that already exist, not a new curriculum:
  - the tactic ladder, data/daily_themes.json (32 ideas; level = the theme's
    typical Lichess puzzle rating; prerequisites = its DRAFT "after" block);
  - the Engine 2 skill tree, data/coaching/skill_tree.json (openings, endgames,
    traps; level = rating_min..rating_max; its own prerequisites);
  - First Steps, data/first_steps_classes.json (13 classes graded by the rules
    of chess: how the pieces move, then five thinking habits). The "basics"
    family, under the ladder: a beginner's NEW pick when the ladder has none.
  - two Board Geometry lessons, data/board_geometry_lessons.json: seeing what
    a bishop, rook or queen reaches from far away (GEOMETRY_IDEAS). Tactic
    family, kind "geometry"; they take fork's place as the default NEW.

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

Ids: "theme:<ladder key>", "skill:<skill_tree id>", "steps:<class id>", "geometry:<module id>". The coach-memory topic key
is "lesson:" + id (agreed with the coach-memory window, 14 Dec 2026).

Pure functions take everything they need, so the rules are unit-tested
without a database.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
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

# Board Geometry lessons on the map: module id -> the First Steps class that
# teaches how its pieces move (the prerequisite). Long diagonals, then ranks
# and files. Mohit, 25 Dec ("yes please, go ahead on choices"): a lesson for
# everyone, in place of forks by default. The evidence is the cohort's, not
# one student's (chessguru_tasks/BLIND_SPOTS: 11 students, 40 games each,
# far-piece chances missed 29% against 23% for other chances, z 2.56; no
# student could be told apart from the rest), so they are offered at every
# level and never presumed known, and the words say nothing about his games.
GEOMETRY_IDEAS = {"diagonal_lines": "steps:bishop", "rank_file_lines": "steps:rook"}
GEOMETRY_KIND = "geometry"
# The pick a geometry lesson takes the place of, and the reasons for which it
# does: the defaults. Fork tops every cohort student's missed list (most
# chances, not most missed), so "in your games" is its default. A fork the
# coach game, a just-finished prerequisite or an objective chose stays fork.
GEOMETRY_IN_PLACE_OF = "theme:fork"
GEOMETRY_TAKES_OVER = ("in_games", "level", "opening")

REASONS = {
    "continue": "We started this. Let's take it a step further.",
    "another_way": "This one has been hard. Let's try it another way, in a real game.",
    "step_back": "Before we go on with {stalled}, let's make sure of this first.",
    "next_step": "You solve {prereq} puzzles on your own now. This builds on it.",
    # Step 9C 1b: a tactic or lesson his objective is about. REASON_ORDER
    # already ranked "focus" for every family; only First Steps had words for
    # it, so a focus tactic raised KeyError and the day lost its curriculum.
    "focus": "This is part of what we are working on: {objective}.",
    "opening": "Here it is in a real game in the {opening}, an opening you play.",
    "in_games": "This idea has come up in your own games.",
    "this_game": "It came up in our last game.",
    "level": "A good next idea at your level.",
    # A geometry lesson in fork's place: true of players in general, never a
    # claim about his own games (GEOMETRY_IDEAS).
    "lines": "Moves by a piece from far away are easy to miss. Let's train your eye for long lines.",
}
# "this_game": the idea the end of his last coach game taught as new
# (services/coach_game_idea.py), so the next day's NEW agrees with it.
REASON_ORDER = ("this_game", "next_step", "focus", "opening", "in_games", "level")

# First Steps classes: the same reasons, in a class's words. The day card puts
# the class's own rule after these, so "level" says nothing of its own: the
# rule is why it is next (coordinator, 14 Dec: no "at your level").
BASICS_REASONS = {
    "continue": "Let's finish this one.",
    "next_step": "You passed \u201c{prereq}\u201d. This builds on it.",
    "focus": "This is part of what we are working on: {objective}.",
    "this_game": "It came up in our last game.",
    "level": "",
    "practice": "You passed it {when}.",
}
# A habit's practice on real games is offered on one day only, the first day
# he opens his plan after passing it, and no later than this.
PRACTICE_DAYS = 7
# Thinking habits are taught up to this rating and presumed known above it,
# unless his own coaching says otherwise (HABIT_FOR_TOPIC). A STARTING PICK,
# not a measured number: the same ceiling as the skill tree's lowest ideas.
BASICS_HABITS_HIGH = 1199
# A habit his objective or a watched topic is about is taught whatever his
# rating (coordinator, 14 Dec). Topic keys as coaching_objective and coaching
# topics use them; coaching_relationship.same_topic folds fork/pin/skewer into
# missed_tactic and opponent_threats into king_safety first.
HABIT_FOR_TOPIC = {
    "piece_safety": "steps:loose_pieces",
    "missed_tactic": "steps:captures",
    "king_safety": "steps:threats",
    "opening_knowledge": "steps:opening_basics",
}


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
    lookable: bool = True  # has something to look back with (a class needs a recall item)
    name: str = ""         # a First Steps class as the day card names it (its "what")


def _skill_tree() -> Dict[str, dict]:
    raw = json.loads((DATA / "coaching" / "skill_tree.json").read_text(encoding="utf-8"))["skills"]
    return {k: v for k, v in raw.items() if isinstance(v, dict)}


def _ladder() -> Tuple[List[dict], Dict[str, List[str]]]:
    raw = json.loads((DATA / "daily_themes.json").read_text(encoding="utf-8"))
    after = {k: list(v) for k, v in (raw.get("after") or {}).items() if not k.startswith("_")}
    return raw["themes"], after


def _first_steps() -> List[dict]:
    raw = json.loads((DATA / "first_steps_classes.json").read_text(encoding="utf-8"))
    return sorted(raw["classes"], key=lambda c: c["order"])


def _geometry() -> List[dict]:
    raw = json.loads((DATA / "board_geometry_lessons.json").read_text(encoding="utf-8"))
    return [m for m in raw["modules"] if m.get("module_id") in GEOMETRY_IDEAS]


def build_map(themes: Sequence[Mapping[str, Any]], theme_after: Mapping[str, Sequence[str]],
              skills: Mapping[str, Mapping[str, Any]],
              classes: Sequence[Mapping[str, Any]] = (),
              geometry: Sequence[Mapping[str, Any]] = ()) -> Dict[str, Idea]:
    """id -> Idea, ladder first, then the tree, then First Steps, then the
    geometry lessons. A ladder
    prerequisite written 'skill:<id>' or 'steps:<id>' points there; a bare key
    points at the ladder. Each class follows the one before it in the
    authors' order; the first habit follows the last rules class. A geometry
    lesson has no level window (low 0, high 9999) and no look back of its
    own here: the module has its own next-day recall."""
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
    prev = None
    for c in classes:
        habit = bool(c.get("stage"))
        out[f"steps:{c['id']}"] = Idea(
            id=f"steps:{c['id']}", family="basics", kind="habit" if habit else "rules",
            title=str(c["title"]), low=0, high=BASICS_HABITS_HIGH if habit else 0,
            after=(prev,) if prev else (), teachable=True, order=2000 + int(c["order"]),
            lookable=bool(c.get("recall")), name=str(c.get("what") or c["title"]))
        prev = f"steps:{c['id']}"
    for k, m in enumerate(geometry):
        mid = str(m["module_id"])
        out[f"geometry:{mid}"] = Idea(
            id=f"geometry:{mid}", family="tactic", kind=GEOMETRY_KIND, title=str(m["title"]),
            low=0, high=9999, after=(GEOMETRY_IDEAS[mid],) if mid in GEOMETRY_IDEAS else (),
            teachable=True, order=3000 + k, lookable=False)
    return out


_MAP: Dict[str, Idea] = {}


def curriculum_map() -> Dict[str, Idea]:
    if not _MAP:
        themes, after = _ladder()
        _MAP.update(build_map(themes, after, _skill_tree(), _first_steps(), _geometry()))
    return _MAP


# --------------------------------------------------------------------------
# Where he stands on one idea
# --------------------------------------------------------------------------
@dataclass
class IdeaStanding:
    state: StudentState = StudentState.NEW
    established_at: Optional[datetime] = None   # when he first did it alone
    first_practised: Optional[datetime] = None
    last_practised: Optional[datetime] = None
    practice_days: int = 0                      # days with answers before doing it alone
    first_tries: int = 0
    first_correct: int = 0
    recalled: bool = False
    needs_reinforcement: bool = False
    from_games: bool = False                    # established by his games, not by lessons
    practised: bool = False                     # opened its practice on real games
    tried_puzzles: frozenset = field(default_factory=frozenset)
    # A First Steps class passed in the sitting that taught it (Step 6, 16 Dec):
    # he may move on to the next class, but that is not knowing it alone; a
    # right look back RECALL_AFTER later is (established_at).
    passed_at: Optional[datetime] = None

    @property
    def established(self) -> bool:
        return self.state in ESTABLISHED

    @property
    def moved_on(self) -> bool:
        """May he go on to what comes after it? Done alone, or a class passed.
        "May move on" and "knows it" are two different things (Step 6)."""
        return self.established or self.passed_at is not None

    @property
    def moved_on_at(self) -> Optional[datetime]:
        return self.established_at or self.passed_at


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
        s.first_practised = s.first_practised or a["at"]
        s.last_practised = a["at"]
        if s.established_at is None:
            days_before_alone.add(a["at"].date())
        if not first or a.get("assisted"):
            # A retry follows a revealed answer; an assisted answer had the
            # idea shown as a hint (the study page). Neither is his own work.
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
    # Only the games he played on his own may say he knows it (own_games_state,
    # idea_knowledge): a coach game is assisted practice (Step 6). A row from
    # an older caller has no own state and keeps its all-games state.
    if games_row.get("own_games_state", games_row.get("state")) == "knows" and \
            s.state not in (StudentState.RELIABLE,):
        # His games show he finds it (idea_knowledge: found at least twice and
        # at least as often as missed). Not a rate; a crude "he uses it".
        s.state = StudentState.USED_IN_GAMES
        s.from_games = True
    return s


def standing_from_skill(learned: bool, seen: int,
                        started: Optional[Tuple[bool, Optional[datetime]]] = None) -> IdeaStanding:
    """A skill-tree lesson: the tree's own learned rule (coach_memory.is_learned).

    `started`: skill_lesson_started, (graded, last_seen). "Seen" alone is not
    a start: playing an opening in a game records "seen" on its lesson
    (coach_memory, opening exposure), so a lesson he never opened looked
    begun, with no date, and was never offered again (Step 6). Only a graded
    answer starts it, dated by its last_seen so `_continue` offers it. Without
    `started` (older callers) any "seen" still counts as begun."""
    if learned:
        return IdeaStanding(state=StudentState.CAN_DO_ALONE)
    if started is None:
        return IdeaStanding(state=StudentState.LEARNING if seen else StudentState.NEW)
    graded, last = started
    if not graded:
        return IdeaStanding(state=StudentState.NEW)
    return IdeaStanding(state=StudentState.LEARNING, first_practised=last, last_practised=last,
                        practice_days=1 if last else 0)


def _aware(at: Any) -> Optional[datetime]:
    """A stored time as an aware datetime. First Steps sessions store theirs
    as ISO text (routes/academy._now), puzzle attempts as datetimes."""
    from datetime import timezone

    if isinstance(at, str):
        try:
            at = datetime.fromisoformat(at)
        except ValueError:
            return None
    if not isinstance(at, datetime):
        return None
    return at if at.tzinfo else at.replace(tzinfo=timezone.utc)


def recall_right(session: Mapping[str, Any]) -> bool:
    """A look back at a class: its one recall item, right first time."""
    states = session.get("item_state") or {}
    return any((st or {}).get("clean") and not (st or {}).get("revealed") for st in states.values())


def practice_slipped(session: Mapping[str, Any]) -> bool:
    """A finished practice on real games with PRACTICE_SLIP_WRONG or more
    positions not right first time (wrong, or the answer shown)."""
    from services import habit_positions as hp

    states = session.get("item_state") or {}
    wrong = sum(1 for r in session.get("items") or []
                if not ((states.get(r.get("item_id")) or {}).get("clean")
                        and not (states.get(r.get("item_id")) or {}).get("revealed")))
    return wrong >= hp.PRACTICE_SLIP_WRONG


def standing_from_geometry(sessions: Iterable[Mapping[str, Any]]) -> IdeaStanding:
    """One geometry lesson's standing, by the module's own rule
    (board_geometry_service.process_action), from his learning_sessions rows
    of it. A finished lesson whose last check was solved alone
    (independent_passed) is done alone; the next-day recall passed too
    (mode "delayed") makes it reliable. Started, or finished without that,
    is learning, with help once he got an answer right. The drill's rule of
    three fresh right answers does not fit a lesson with one unhelped
    check: a student could never finish it."""
    rows = sorted((r for r in sessions if _aware(r.get("created_at"))), key=lambda r: _aware(r["created_at"]))
    s = IdeaStanding()
    days_before_alone: set = set()
    for r in rows:
        started = _aware(r["created_at"])
        last = _aware(r.get("completed_at")) or _aware(r.get("updated_at")) or started
        s.first_practised = s.first_practised or started
        s.last_practised = max(s.last_practised or last, last)
        passed = r.get("status") == "completed" and bool(r.get("independent_passed"))
        if s.established_at is None:
            days_before_alone.add(started.date())
            if passed and r.get("mode", "learning") != "delayed":
                s.established_at = last
        elif passed and r.get("mode") == "delayed":
            s.recalled = True
        if any((st or {}).get("correct") for st in (r.get("item_states") or {}).values()):
            s.first_correct = max(s.first_correct, 1)
    s.practice_days = len(days_before_alone)
    if s.established_at is not None:
        s.state = StudentState.RELIABLE if s.recalled else StudentState.CAN_DO_ALONE
    elif s.first_correct:
        s.state = StudentState.CAN_DO_WITH_HELP
    elif rows:
        s.state = StudentState.LEARNING
    return s


def standing_from_sessions(sessions: Iterable[Mapping[str, Any]]) -> IdeaStanding:
    """One First Steps class's standing, from his self-serve sessions of it
    (academy_class_sessions; kind "class" or "recall").

    A passed class (every check item solved without being shown the answer,
    routes/academy.class_passed) is "can do it with help": the class names
    and teaches the idea in the same sitting, so it lets him move on
    (passed_at, IdeaStanding.moved_on) but is not knowing it alone (Mohit,
    Step 6, 16 Dec). A look back is a recall session: right first time at
    least RECALL_AFTER after the pass is "can do it alone" (established);
    another such recall after that makes it reliable. The latest look back
    being wrong means it slipped. Started or failed is "learning". A practice on real games (kind
    "practice") is help, not recall: it changes nothing, except that a
    practice that slipped (practice_slipped) brings the look back first."""
    rows = sorted((r for r in sessions if _aware(r.get("started_at"))), key=lambda r: _aware(r["started_at"]))
    s = IdeaStanding()
    days_before_alone: set = set()
    for r in rows:
        started, finished = _aware(r["started_at"]), _aware(r.get("finished_at"))
        s.first_practised = s.first_practised or started
        s.last_practised = max(d for d in (s.last_practised, started, finished) if d)
        if r.get("kind") == "class":
            if s.passed_at is None:
                days_before_alone.add(started.date())
                if r.get("passed") and finished:
                    s.passed_at = finished
        elif r.get("kind") == "recall" and finished and s.passed_at is not None:
            ok = recall_right(r)
            if ok and s.established_at is None and finished - s.passed_at >= RECALL_AFTER:
                s.established_at = finished
            elif ok and s.established_at is not None and finished - s.established_at >= RECALL_AFTER:
                s.recalled = True
            s.needs_reinforcement = not ok
        elif r.get("kind") == "practice":
            s.practised = True
            if finished and s.passed_at is not None and practice_slipped(r):
                s.needs_reinforcement = True
    s.practice_days = len(days_before_alone)
    if s.established_at is not None:
        s.state = StudentState.RELIABLE if s.recalled else StudentState.CAN_DO_ALONE
    elif s.passed_at is not None:
        s.state = StudentState.CAN_DO_WITH_HELP
    elif rows:
        s.state = StudentState.LEARNING
    return s


# --------------------------------------------------------------------------
# Who First Steps is for
# --------------------------------------------------------------------------
# His answer at /welcome when he is still learning how the pieces move
# (routes/settings.SELF_ASSESSED_LEVELS; Home reads the same answer:
# home_three.learns_the_moves).
NEW_TO_CHESS_ANSWER = "learning_moves"


def first_steps_student(said: Optional[str]) -> bool:
    """He told us at /welcome he is new to chess: the how-the-pieces-move
    classes are his (offered)."""
    return said == NEW_TO_CHESS_ANSWER


def offered(idea: Idea, rating: Optional[int], first_steps: bool = False,
            needs: Optional[Iterable[str]] = None) -> bool:
    """Whether an idea may reach him at all, on every path: NEW, continue,
    practice, LOOK BACK and the end of a coach game. First Steps:
      a rules class (how the pieces move) only for a student who told us he
      is new to chess (first_steps_student);
      a thinking habit: for that student, up to its ceiling (BASICS_HABITS_HIGH),
      the beginner path he chose; for everyone else only when his own evidence
      says he needs it (`needs`, from habit_status), at any rating. What counts
      as evidence above the ceiling is narrowed by needed_habits, not here.
    Every other idea: yes (its own window decides when it is NEW).
    `rating`: the level he is taught at (daily_plan.level_of); None = not
    known, the ceiling is not checked. `needs` None: a caller that has not
    read the evidence keeps the ceiling rule."""
    if idea.family != "basics":
        return True
    if idea.kind == "rules":
        return first_steps
    if first_steps or needs is None:
        return rating is None or rating <= idea.high
    return idea.id in set(needs)


# --------------------------------------------------------------------------
# Which habits his own evidence says he needs (Mohit, 15 Dec: "if that's not
# your weakness, it should not do that, i want you to be very adaptive")
# --------------------------------------------------------------------------
# Games: only his last HABIT_RECENT_GAMES analysed games on his own (not
# with the coach), so a miss from months ago does not decide today. The
# verdict is not a number picked here: it is the calibrated drill rule the
# coach file already uses (player_behaviour_reading.needs_drill: Mohit's own
# 25% bar, or measurably worse than players at his rating band, on a
# measured peer rate, with at least MIN_CHANCES chances). Fewer chances:
# the games cannot tell yet. And only evidence the detector-quality gate lets
# reach a plan may decide (detector_quality.can_influence(..., "plan")): a
# Shadow-grade count is not shown to the plan at all. 10 is the measured
# window of both calibrated axes below (PEER_RATES window_games).
HABIT_RECENT_GAMES = 10
# Habit -> the chance it is counted by: coach memory's own topics, read by
# its one reader (coaching_relationship.chance_outcome):
#   loose_pieces  piece_safety = destination_safety_exact, Plan grade
#   threats       opponent_threats = responded_to / ignored_opponent_threat
# captures is the free capture alone (chance_outcome "free_material"), not
# coach memory's missed_tactic, which also counts forks, skewers and mates:
# missing a fork is not missing a capture. A skipped free capture is a miss
# only when the engine graded the move and it cost more than half a pawn (one
# rule, in coaching_relationship._tactic_outcome); the stored `coachable` flag
# is not used: it reads False on every one of a real student's chances.
HABIT_CHANCE_TOPIC = {
    "steps:captures": "free_material",
    "steps:loose_pieces": "piece_safety",
    "steps:threats": "opponent_threats",
}
# Habit -> the quality id its rate is calibrated and graded under
# (player_behaviour_reading.PEER_RATES, detector_quality). Today only
# loose_pieces is Plan grade; threats and captures are Shadow, so their games
# do not decide (the diagnostic, or a class he started, still can).
HABIT_QUALITY_ID = {
    "steps:captures": "gap:missed_tactic:free_material",
    "steps:loose_pieces": "gap:piece_safety:destination_safety_exact",
    "steps:threats": "axis:threat_answered",
}
# "Checks, captures, threats" puts the three together: needed when one is.
HABIT_ROUTINE = "steps:before_you_move"
# Diagnostic idea (diagnostic_reader.IDEAS) -> the habit it is evidence for.
DIAGNOSTIC_HABIT = {
    "threat_response": "steps:threats",
    "piece_safety": "steps:loose_pieces",
    "opening": "steps:opening_basics",
}
# What the evidence says, per habit. Only NEEDS and STARTED are offered;
# NO_EVIDENCE (no read game and no diagnostic answer) and KEEPS (his
# evidence shows he does it) are kept apart, though neither is taught.
HABIT_NEEDS, HABIT_STARTED = "needs", "started"
HABIT_KEEPS, HABIT_CANNOT_TELL, HABIT_NO_EVIDENCE = "keeps", "cannot_tell", "no_evidence"
HABIT_OFFERED = (HABIT_NEEDS, HABIT_STARTED)


def habit_chances(games: Sequence[Mapping[str, Any]], rows: Sequence[Mapping[str, Any]]
                  ) -> Dict[str, Dict[str, int]]:
    """habit -> {"handled": n, "missed": n}: chances on his own moves in
    these games, games on his own only (coaching_relationship.independent_game)."""
    from services.coaching_relationship import chance_outcome, independent_game

    by_id = {str(g.get("game_id")): g for g in games or []}
    out = {h: {"handled": 0, "missed": 0} for h in HABIT_CHANCE_TOPIC}
    for row in rows or []:
        game = by_id.get(str(row.get("game_id")))
        if not game or not independent_game(game):
            continue
        colour = game.get("user_color")
        if row.get("color") and colour and row.get("color") != colour:
            continue
        for habit, topic in HABIT_CHANCE_TOPIC.items():
            outcome = chance_outcome(topic, row)
            if outcome in ("handled", "missed"):
                out[habit][outcome] += 1
    return out


def games_may_decide(habit: str) -> bool:
    """Whether his games may decide this habit: its count must be Plan grade."""
    from services import detector_quality as dq

    key = HABIT_QUALITY_ID.get(habit)
    return bool(key) and dq.can_influence(key, "plan")


def _games_say(habit: str, counts: Optional[Mapping[str, int]], games_read: int,
               band: Optional[str]) -> Optional[str]:
    """needs / keeps / cannot_tell from his games, or None when they may not
    decide this habit. needs = the calibrated drill rule fires; keeps = enough
    chances and it does not (in line with his level, or better)."""
    from services import player_behaviour_reading as pbr

    if not games_read or counts is None or not games_may_decide(habit):
        return None
    missed, handled = counts.get("missed", 0), counts.get("handled", 0)
    chances = missed + handled
    if chances < pbr.MIN_CHANCES:
        return HABIT_CANNOT_TELL
    return HABIT_NEEDS if pbr.needs_drill(HABIT_QUALITY_ID[habit], missed, chances, band) else HABIT_KEEPS


def _diagnostic_says(reading: Mapping[str, Any], habit: str) -> Optional[str]:
    for idea in reading.get("ideas") or ():
        if DIAGNOSTIC_HABIT.get(idea.get("key")) != habit:
            continue
        if idea.get("weakness"):
            return HABIT_NEEDS
        if idea.get("showed") == "alone" and idea.get("sure"):
            return HABIT_KEEPS
    return None


def proved_in_one_game(habits: Iterable[str], ideas: Mapping[str, Idea],
                       rating: Optional[int]) -> frozenset:
    """Of the habits a single game proved he missed, those that may be put
    into `needs` and so start a class.

    One missed free capture is not a reason to start a beginner class a
    player of his level is past (Mohit, 20 Dec). The game's own end screen
    may still talk about the moment; it just must not promise a class that
    Home will not show him tomorrow -- so BOTH callers, daily_plan.ready_for
    and coach_game_idea.for_session, filter through this one rule.
    """
    out = set()
    for habit in habits or ():
        idea = ideas.get(habit)
        if (rating is not None and idea is not None
                and idea.family == "basics" and rating > idea.high):
            continue
        out.add(habit)
    return frozenset(out)


def _started(st: Optional[IdeaStanding]) -> bool:
    """A class he opened and has not passed."""
    return bool(st and st.state in IN_PROGRESS and not st.moved_on)


def _started_decides(idea: Idea, rating: Optional[int]) -> bool:
    """Whether "he started it" may stand in for evidence.

    Under the habit's ceiling it may: finishing what he began is the
    beginner path. Above it, it may not, and the games and the diagnostic
    are read instead. Otherwise opening a class would TURN OFF a real need:
    a 1500 whose games show loose pieces is offered the class, opens it,
    does not pass, and from the next day his status is "started" -- which
    above the ceiling is not offered -- so his measured need would vanish
    because he clicked. Found in review, 20 Dec.
    """
    return rating is None or rating <= idea.high


def habit_status(ideas: Mapping[str, Idea], standings: Mapping[str, IdeaStanding],
                 chances: Mapping[str, Mapping[str, int]], games_read: int,
                 focus: Iterable[str] = (), diagnostic: Optional[Mapping[str, Any]] = None,
                 band: Optional[str] = None, rating: Optional[int] = None) -> Dict[str, str]:
    """habit id -> what his own evidence says (HABIT_*), for a student not on
    the beginner path. In order:
      started   a class he began and has not passed stays until he passes it,
                but only at or under its ceiling (`rating`); above it his
                games and diagnostic are read instead, so opening a class
                cannot switch off a measured need (_started_decides)
      then his games (recent chances, the calibrated drill rule, only where
      the count is Plan grade) and the diagnostic, whichever leads:
      the diagnostic while fewer than diagnostic_reader.GAMES_LEAD_AT games
      are read, the games after. The other only fills in when the first
      cannot tell.
      no_evidence  no read game and no diagnostic answer.
    `focus` (his objective and watched topics) is NOT evidence here: the
    topics fold forks and pins into "captures" (HABIT_FOR_TOPIC), which is how
    a player above the old ceiling got the captures class (15 Dec). It only
    words the reason (next_new)."""
    diagnostic = diagnostic or {}
    answered = bool(diagnostic.get("answered"))
    diag_leads = bool(diagnostic.get("leads"))
    out: Dict[str, str] = {}
    habits = [i for i in ideas.values() if i.family == "basics" and i.kind == "habit"]
    for idea in habits:
        if idea.id == HABIT_ROUTINE:
            continue
        st = standings.get(idea.id)
        if _started(st) and _started_decides(idea, rating):
            out[idea.id] = HABIT_STARTED
            continue
        games = _games_say(idea.id, chances.get(idea.id), games_read, band)
        diag = _diagnostic_says(diagnostic, idea.id)
        first, second = (diag, games) if diag_leads else (games, diag)
        said = first if first not in (None, HABIT_CANNOT_TELL) else (second or first)
        if said:
            out[idea.id] = said
        elif not games_read and not answered:
            out[idea.id] = HABIT_NO_EVIDENCE
        else:
            out[idea.id] = HABIT_CANNOT_TELL
    if HABIT_ROUTINE in ideas:
        st = standings.get(HABIT_ROUTINE)
        parts = [out.get(h) for h in HABIT_CHANCE_TOPIC]
        if _started(st) and _started_decides(ideas[HABIT_ROUTINE], rating):
            out[HABIT_ROUTINE] = HABIT_STARTED
        elif any(p == HABIT_NEEDS for p in parts):
            out[HABIT_ROUTINE] = HABIT_NEEDS
        elif all(p == HABIT_KEEPS for p in parts):
            out[HABIT_ROUTINE] = HABIT_KEEPS
        elif all(p == HABIT_NO_EVIDENCE for p in parts):
            out[HABIT_ROUTINE] = HABIT_NO_EVIDENCE
        else:
            out[HABIT_ROUTINE] = HABIT_CANNOT_TELL
    return out


def needed_habits(status: Mapping[str, str], ideas: Optional[Mapping[str, Idea]] = None,
                  rating: Optional[int] = None) -> frozenset:
    """The habits that may be offered to him (offered's `needs`).

    Above a habit's ceiling, only a MEASURED need counts. Mohit, 20 Dec: a
    1400 was given the beginner class "Spot every capture". HABIT_STARTED --
    a class he opened once and never passed -- is not evidence that he needs
    it; it came back every day because he had clicked it. A measured need
    (HABIT_NEEDS: the calibrated drill rule on a Plan-grade count, or the
    diagnostic) still reaches him at any rating, which is the rule Mohit
    asked for on 15 Dec ("if that's not your weakness, it should not do
    that, i want you to be very adaptive").

    That split is what fixes the reported bug without undoing 15 Dec.
    captures and threats are both Shadow grade (HABIT_QUALITY_ID), so their
    GAMES can never return HABIT_NEEDS -- but only captures is left with no
    route at all: threats is in DIAGNOSTIC_HABIT, so the diagnostic can still
    say he needs it, and that is a measured need and reaches him. (Corrected
    in review, 20 Dec; an earlier note here said threats had no route.)
    loose_pieces is Plan grade, so a 1500 whose own games show it still
    gets it.

    `ideas`/`rating` omitted: the old behaviour, for a caller that has not
    read his level.
    """
    out = set()
    for habit, said in status.items():
        if said not in HABIT_OFFERED:
            continue
        if said == HABIT_STARTED and ideas is not None and rating is not None:
            idea = ideas.get(habit)
            if idea is not None and idea.family == "basics" and rating > idea.high:
                continue
        out.add(habit)
    return frozenset(out)


async def said_at_welcome(db, user_id: str) -> Optional[str]:
    """His answer at /welcome (users.self_assessed_level). One indexed read."""
    doc = await db.users.find_one({"user_id": user_id}, {"_id": 0, "self_assessed_level": 1}) or {}
    return doc.get("self_assessed_level")


def new_to_chess(rating: Optional[int], said: Optional[str]) -> bool:
    """He said he is new to chess and has no rating yet: the rules classes are
    not presumed known either."""
    return not rating and first_steps_student(said)


# --------------------------------------------------------------------------
# The NEW rule
# --------------------------------------------------------------------------
def _presumed(idea: Idea, standing: Optional[IdeaStanding], rating: int,
              new_to_chess: bool = False, focus: Iterable[str] = (),
              first_steps: bool = False, needs: Optional[Iterable[str]] = None,
              missed: Iterable[str] = ()) -> bool:
    """Far below his level and nothing says otherwise: counted as known for
    prerequisites only (never shown to him as something he has done).

    First Steps: a class that is not offered to him (offered) is presumed,
    so it is never shown and never holds a ladder idea up. Otherwise the
    rules classes are presumed known once he has a rating."""
    if idea.family == "basics" and not offered(idea, rating, first_steps or new_to_chess, needs):
        return True
    if standing and standing.state in IN_PROGRESS:
        return False
    if idea.kind == GEOMETRY_KIND:
        # Offered to everyone: no rating says he sees long lines (GEOMETRY_IDEAS).
        return False
    if idea.family == "tactic":
        # Far below his rating is known, unless his games show he misses it
        # (`missed`: idea_knowledge.to_teach). Evidence beats the rating.
        return idea.high < rating - FLOOR_BELOW and idea.id not in set(missed)
    if idea.family == "basics":
        if idea.kind == "rules":
            return not new_to_chess
        return False
    # A knowledge idea too: below his level is known unless the evidence says
    # he lacks it (`missed`). Today `missed` holds tactic ids only
    # (idea_knowledge.to_teach); an objective or an investigation that
    # confirms a knowledge gap passes the idea here (9C/9D, 17 Dec).
    return idea.high < rating and idea.id not in set(missed)


def _met(pid: str, ideas: Mapping[str, Idea], standings: Mapping[str, IdeaStanding], rating: int,
         new_to_chess: bool = False, focus: Iterable[str] = (), first_steps: bool = False,
         needs: Optional[Iterable[str]] = None, missed: Iterable[str] = ()) -> bool:
    st = standings.get(pid)
    if st and st.moved_on:
        return True
    idea = ideas.get(pid)
    return idea is not None and _presumed(idea, st, rating, new_to_chess, focus, first_steps, needs, missed)


def _in_window(idea: Idea, rating: int, focus: Iterable[str] = (), needs: Optional[Iterable[str]] = None,
               missed: Iterable[str] = (), first_steps: bool = False) -> bool:
    if idea.kind == GEOMETRY_KIND:
        return True
    if idea.family == "tactic":
        if idea.id in set(missed):
            # A missed idea below his window is still his (no lower bound).
            return idea.low <= rating + CEILING_ABOVE
        return rating - FLOOR_BELOW <= idea.low <= rating + CEILING_ABOVE
    if idea.family == "basics":
        if idea.kind == "rules":
            return True
        if needs is not None and not first_steps:
            # Off the beginner path a habit is his when his evidence says so,
            # at any rating (offered).
            return idea.id in set(needs)
        # A habit in focus is still bound by its ceiling (offered).
        return idea.low <= rating <= idea.high
    if idea.id in set(missed):
        # As for a tactic: a missed knowledge idea below his window is still his.
        return idea.low <= rating + CEILING_ABOVE
    return idea.low <= rating <= idea.high


def prerequisites_shown(idea: Idea, standings: Mapping[str, IdeaStanding]) -> bool:
    """Every prerequisite of a tactic or knowledge idea is established by his
    own evidence (done alone, or used in his own games), not merely presumed
    from his rating. Then the idea is his next step whatever his rating: the
    rating window is only for when there is no evidence (Mohit, Step 6:
    "new learning by prerequisites rather than rating; prior demonstrated
    knowledge should count too"). An idea with no prerequisites, and the
    First Steps classes (their own evidence rule, needed_habits), keep the
    window."""
    if idea.family not in ("tactic", "knowledge") or not idea.after:
        return False
    return all((st := standings.get(p)) is not None and _shown(p, st) for p in idea.after)


def _shown(pid: str, st: IdeaStanding) -> bool:
    """A First Steps class opens what follows it once passed (moved_on), as it
    opens the next class: the class is done with help, and the checkmate class
    has no look back, so it could never be done alone (Step 6). Every other
    prerequisite must be done alone or used in the student's own games
    (established)."""
    return st.moved_on if pid.startswith("steps:") else st.established


def ready_ideas(ideas: Mapping[str, Idea], standings: Mapping[str, IdeaStanding], rating: int,
                family: Optional[str] = None, skip: Iterable[str] = (),
                new_to_chess: bool = False, focus: Iterable[str] = (),
                first_steps: bool = False, needs: Optional[Iterable[str]] = None,
                missed: Iterable[str] = ()) -> List[Idea]:
    """Not yet established, prerequisites in place, at his level, teachable.
    `new_to_chess`: he told us so and has no rating. `first_steps`: he told
    us so (first_steps_student); without it, or new_to_chess, no rules class
    is ready. `focus`: the habits his objective or a watched topic is about
    (habits_in_focus), for the reason only: never past a habit's ceiling.
    `needs`: the habits his evidence says he needs (needed_habits), or None
    for the ceiling rule. `missed`: idea ids his games show him missing; a
    missed tactic is never presumed known, however far below his rating."""
    skip, focus = set(skip), set(focus)
    needs = None if needs is None else frozenset(needs)
    missed = frozenset(missed)
    out = []
    for idea in ideas.values():
        if (family and idea.family != family) or idea.id in skip:
            continue
        st = standings.get(idea.id)
        if st and st.moved_on:              # passed (may move on) or done alone
            continue
        if not idea.teachable or (st and st.established):
            continue
        if not prerequisites_shown(idea, standings) and \
                not _in_window(idea, rating, focus, needs, missed, first_steps or new_to_chess):
            continue
        if _presumed(idea, st, rating, new_to_chess, focus, first_steps, needs, missed):
            continue
        if all(_met(p, ideas, standings, rating, new_to_chess, focus, first_steps, needs, missed)
               for p in idea.after):
            out.append(idea)
    return out


def habits_in_focus(objective_key: Optional[str], watched: Iterable[str] = ()) -> frozenset:
    """The First Steps habits his own coaching is about: the active
    objective's topic and every watched topic, by HABIT_FOR_TOPIC."""
    from services.coaching_relationship import same_topic

    out = set()
    for key in [objective_key, *watched]:
        for topic, habit in HABIT_FOR_TOPIC.items():
            if key and same_topic(key, topic):
                out.add(habit)
    return frozenset(out)


def _payload(idea: Idea, standing: Optional[IdeaStanding], code: str, ideas: Mapping[str, Idea],
             **words: str) -> Dict[str, Any]:
    return {
        "id": idea.id, "topic_key": f"lesson:{idea.id}", "family": idea.family, "kind": idea.kind,
        "title": idea.title, "level": idea.low,
        "state": (standing.state if standing else StudentState.NEW).value,
        "reason_code": code,
        "reason_text": (BASICS_REASONS if idea.family == "basics" else REASONS)[code].format(**words),
        "after": [ideas[p].title for p in idea.after if p in ideas],
    }


def next_new(ideas: Mapping[str, Idea], standings: Mapping[str, IdeaStanding], rating: int, *,
             now: datetime, family_order: Sequence[str] = ("tactic", "knowledge"),
             opening_ideas: Optional[Mapping[str, str]] = None,
             missed: Sequence[str] = (), skip: Iterable[str] = (),
             new_to_chess: bool = False, focus: Iterable[str] = (),
             objective: Optional[str] = None,
             practice_offered: Iterable[str] = (),
             from_game: Iterable[str] = (),
             today: Optional[date] = None,
             first_steps: bool = False,
             needs: Optional[Iterable[str]] = None) -> Optional[Dict[str, Any]]:
    """The next new idea for this player, and why. None only when the map has
    nothing at all for him.

    `opening_ideas`: idea id -> an opening he plays that a real teaching game
    for the idea is in (from the prepared teaching game). `missed`: idea ids
    his games show him missing (idea_knowledge.to_teach), most missed first.
    `skip`: ideas not to offer today (a skill-tree lesson already opened: those
    lessons record no completion of their own, so they would repeat forever).
    `new_to_chess`, `focus`, `first_steps`: see ready_ideas (a First Steps
    class he started or passed is continued or practised only while it is
    offered to him). `objective`: the objective's
    name in his words, for the "focus" reason. `practice_offered`: habit
    ideas whose practice an earlier day's plan already offered (once only:
    skipping it never holds up the next class). `today`: the plan's own day,
    for counting days (the student's local day, not the server's). `needs`:
    the habits his evidence says he needs (needed_habits); None keeps the
    ceiling rule. `missed` also stops a tactic far below him, or a knowledge
    idea below him, being presumed known (ready_ideas)."""
    opening_ideas = opening_ideas or {}
    missed_set = set(missed)
    focus = frozenset(focus)
    for family in family_order:
        picked = _continue(ideas, standings, rating, family, first_steps or new_to_chess, needs)
        if picked:
            return picked
        if family == "basics":
            picked = _practice(ideas, standings, now, set(practice_offered), today, rating,
                               first_steps or new_to_chess, needs)
            if picked:
                return picked
        ready = ready_ideas(ideas, standings, rating, family, skip, new_to_chess, focus, first_steps,
                            needs, missed_set)
        if not ready:
            continue
        # A geometry lesson is never ranked on its own reasons: it takes
        # fork's place when fork is the default pick (in_place_of_fork).
        geometry = sorted((i for i in ready if i.kind == GEOMETRY_KIND), key=lambda i: i.order)
        ranked = sorted((_reason(i, ideas, standings, now, opening_ideas, missed_set, focus, objective,
                                 frozenset(from_game)) + (i,)
                         for i in ready if i.kind != GEOMETRY_KIND),
                        key=lambda r: (REASON_ORDER.index(r[0]), r[2].low, r[2].order))
        if not ranked:
            continue
        code, words, idea = in_place_of_fork(ranked[0], geometry)
        return _payload(idea, standings.get(idea.id), code, ideas, **words)
    return None


def in_place_of_fork(top: Tuple[str, Dict[str, str], Idea], geometry: Sequence[Idea]
                     ) -> Tuple[str, Dict[str, str], Idea]:
    """The top-ranked pick, or the first ready geometry lesson in its place
    when the pick is fork for a default reason (GEOMETRY_TAKES_OVER). Fork
    comes back once both geometry lessons are done alone."""
    code, _, idea = top
    if idea.id == GEOMETRY_IN_PLACE_OF and code in GEOMETRY_TAKES_OVER and geometry:
        return "lines", {}, geometry[0]
    return top


def _reason(idea: Idea, ideas: Mapping[str, Idea], standings: Mapping[str, IdeaStanding], now: datetime,
            opening_ideas: Mapping[str, str], missed: set, focus: Iterable[str] = (),
            objective: Optional[str] = None,
            from_game: frozenset = frozenset()) -> Tuple[str, Dict[str, str]]:
    if idea.id in from_game:
        return "this_game", {}
    # "You solve X on your own now" is not true of an idea whose last look
    # back slipped: the same card asks for X again (journey proof, 14 Dec).
    # A class says "You passed X": a pass is enough (moved_on). A tactic says
    # "You solve X on your own now": only done alone is (established).
    def _done_at(st: IdeaStanding) -> Optional[datetime]:
        return st.moved_on_at if idea.family == "basics" else (st.established_at if st.established else None)

    fresh = [p for p in idea.after
             if (st := standings.get(p)) and _done_at(st)
             and not st.needs_reinforcement and now - _done_at(st) <= NEXT_STEP_WINDOW]
    if fresh:
        latest = max(fresh, key=lambda p: _done_at(standings[p]))
        # A class by the name the day card gives it, not its page title.
        prereq = (ideas[latest].name or ideas[latest].title) if idea.family == "basics" \
            else _lower(ideas[latest].title)
        return "next_step", {"prereq": prereq}
    if idea.id in set(focus) and objective:
        return "focus", {"objective": _lower(objective)}
    if idea.id in opening_ideas:
        return "opening", {"opening": opening_ideas[idea.id]}
    if idea.id in missed:
        return "in_games", {}
    return "level", {}


def _continue(ideas: Mapping[str, Idea], standings: Mapping[str, IdeaStanding], rating: int,
              family: str, first_steps: bool = False,
              needs: Optional[Iterable[str]] = None) -> Optional[Dict[str, Any]]:
    """Stay with an idea he has started and not yet done alone. Stuck for
    STALL_DAYS: step back to a prerequisite he lacks, else change the method."""
    started = [(st.last_practised, ideas[i]) for i, st in standings.items()
               if i in ideas and ideas[i].family == family and ideas[i].teachable
               and offered(ideas[i], rating, first_steps, needs)
               and st.state in IN_PROGRESS and not st.moved_on and st.last_practised is not None]
    if not started:
        return None
    _, idea = max(started, key=lambda t: t[0])
    st = standings[idea.id]
    if st.practice_days < STALL_DAYS or family == "basics":
        # A class is the same steps again, with help: no other medium to try.
        return _payload(idea, st, "continue", ideas)
    for p in idea.after:
        pre = ideas.get(p)
        if idea.kind == GEOMETRY_KIND and pre is not None and pre.family == "basics" \
                and not offered(pre, rating, first_steps, needs):
            # A geometry lesson's prerequisite is how the piece moves: never
            # step a player back to a class that is not offered to him.
            continue
        if pre and pre.teachable and not (standings.get(p) and standings[p].moved_on):
            return _payload(pre, standings.get(p), "step_back", ideas, stalled=_lower(idea.title))
    return {**_payload(idea, st, "another_way", ideas), "medium": "game"}


def _practice(ideas: Mapping[str, Idea], standings: Mapping[str, IdeaStanding], now: datetime,
              offered_before: set, today: Optional[date] = None, rating: Optional[int] = None,
              first_steps: bool = False, needs: Optional[Iterable[str]] = None) -> Optional[Dict[str, Any]]:
    """The thinking habit he passed most recently, on an earlier day within
    PRACTICE_DAYS, never practised and never offered: three positions from
    real games before the next class (habit_positions.PRACTICE_COUNT)."""
    from services import habit_positions as hp

    # Days are counted from the plan's own day when there is one: the server
    # clock's date is another day for a student far from UTC, and for a plan
    # built for a set day (tests on 14 Dec failed from the 15th).
    today = today or now.date()
    due = [(st.moved_on_at, ideas[i]) for i, st in standings.items()
           if i in ideas and ideas[i].family == "basics" and st.moved_on_at is not None
           and offered(ideas[i], rating, first_steps, needs)
           and not st.practised and i not in offered_before
           and 1 <= (today - st.moved_on_at.date()).days <= PRACTICE_DAYS
           and hp.has_positions(i.split(":", 1)[1])]
    if not due:
        return None
    passed_at, idea = max(due, key=lambda t: t[0])
    days = (today - passed_at.date()).days
    when = "yesterday" if days == 1 else f"on {passed_at.strftime('%A')}"
    return {**_payload(idea, standings[idea.id], "practice", ideas, when=when), "practice": True}


def _lower(title: str) -> str:
    return title[:1].lower() + title[1:] if title and not title[:2].isupper() else title


# --------------------------------------------------------------------------
# The LOOK BACK rule
# --------------------------------------------------------------------------
# Days after an idea was first practised that it comes back (the daily plan's
# LOOK_BACK_DAYS, kept so the schedule students know does not move).
LOOK_BACK_DAYS = (3, 10)
LOOKABLE = (StudentState.CAN_DO_WITH_HELP, StudentState.CAN_DO_ALONE, StudentState.RELIABLE)
# Families the curriculum looks back on (a class with its recall item; the
# skill tree's lessons keep their own schedule).
LOOKED_BACK = ("tactic", "basics")


def look_back_due_date(standing: IdeaStanding, done: Sequence[date]) -> Optional[date]:
    """THE due date of an idea's next look back, or None when none is owed.
    One source for the day card (due_look_back) and coach memory
    (lesson_look_back_due). `done`: days its earlier look backs were done.

      slipped (a fresh miss after doing it alone) -> the day after the slip
      otherwise -> LOOK_BACK_DAYS after he first practised it: day 3, then day 10,
                   and never sooner than the planned gap after the last one done
      A missed date stays owed: it is counted in look backs done, not days.
    Ideas he has not practised, or knows only from his games, are not owed one."""
    taught_then_used = (standing.state == StudentState.USED_IN_GAMES
                        and standing.first_practised is not None)
    if not taught_then_used and (standing.state not in LOOKABLE or standing.from_games):
        # An idea known only from his games was never taught here: no look
        # back. One he practised here and then used in games keeps its
        # retention checks (coordinator, 16 Dec).
        return None
    done = sorted(done or ())
    if standing.needs_reinforcement:
        last = max([d for d in (standing.last_practised.date() if standing.last_practised else None,
                                done[-1] if done else None) if d])
        return last + timedelta(days=1)
    if not standing.first_practised or len(done) >= len(LOOK_BACK_DAYS):
        return None
    n = len(done)
    planned = standing.first_practised.date() + timedelta(days=LOOK_BACK_DAYS[n])
    if not n:
        return planned
    # Keep the planned gap after the look back he actually did: a student away
    # for two weeks does day 3's check late and must not get day 10's the very
    # next morning.
    return max(planned, done[-1] + timedelta(days=LOOK_BACK_DAYS[n] - LOOK_BACK_DAYS[n - 1]))


def _looked_back(idea: Optional[Idea], rating: Optional[int], first_steps: bool,
                 needs: Optional[Iterable[str]] = None) -> bool:
    """A curriculum idea with a look back of its own, while it is offered to
    him (offered)."""
    return bool(idea and idea.family in LOOKED_BACK and idea.lookable
                and offered(idea, rating, first_steps, needs))


def due_look_back(ideas: Mapping[str, Idea], standings: Mapping[str, IdeaStanding],
                  looks: Mapping[str, Sequence[date]], today: date,
                  rating: Optional[int] = None, first_steps: bool = False,
                  needs: Optional[Iterable[str]] = None) -> Optional[Dict[str, Any]]:
    """The idea to look back at today, or None. `looks`: idea id -> days its
    earlier look backs were done. An idea that slipped on a fresh position
    comes back first; then the most overdue of the 3- and 10-day checks.

    The position is always a fresh one: the theme drill never serves a
    puzzle he has tried (motif_drill_service.get_themed_positions), so a
    remembered answer cannot pass for recall."""
    due = []
    for iid, st in standings.items():
        idea = ideas.get(iid)
        if not _looked_back(idea, rating, first_steps, needs):
            continue
        done = looks.get(iid) or ()
        if done and max(done) == today:
            continue
        when = look_back_due_date(st, done)
        if when is not None and when <= today:
            due.append((1 if st.needs_reinforcement else 0, (today - when).days, idea, st))
    if not due:
        return None
    slipped, _, idea, st = max(due, key=lambda d: (d[0], d[1], -d[2].order))
    return {
        "id": idea.id, "topic_key": f"lesson:{idea.id}", "title": idea.title, "state": st.state.value,
        "taught_on": st.first_practised.date().isoformat() if st.first_practised else None,
        "reason_code": "slipped" if slipped else "recall",
        "first_practised": st.first_practised,
    }


def all_due_topics(ideas: Mapping[str, Idea], standings: Mapping[str, IdeaStanding],
                   looks: Mapping[str, Sequence[date]], today: date,
                   rating: Optional[int] = None, first_steps: bool = False,
                   needs: Optional[Iterable[str]] = None) -> List[str]:
    """Every "lesson:..." topic whose look back is owed today, by
    look_back_due_date (the day card shows one of them a day)."""
    out = []
    for iid, st in standings.items():
        if not _looked_back(ideas.get(iid), rating, first_steps, needs):
            continue
        done = looks.get(iid) or ()
        if done and max(done) == today:
            continue
        when = look_back_due_date(st, done)
        if when is not None and when <= today:
            out.append(f"lesson:{iid}")
    return sorted(out)


async def lesson_look_backs_due(db, user_id: str, tz_name: Optional[str] = None) -> set:
    """For coach memory (next_conversation): the "lesson:..." topics whose look
    back is due today. Read-only.

    Normally ONE indexed read: today's daily_plans doc keeps `look_backs_due`,
    written when the day is made. When the day has not been made yet, it is
    worked out from the stores the day card reads (a handful of bounded,
    user_id-indexed reads), without writing."""
    from services import daily_plan as dp

    from datetime import timezone

    day = dp.local_day(datetime.now(timezone.utc), dp.zone(tz_name))
    doc = await db[dp.COLLECTION].find_one({"user_id": user_id, "day": day.isoformat()}, {"_id": 0, "look_backs_due": 1})
    if doc and isinstance(doc.get("look_backs_due"), list):
        return set(doc["look_backs_due"])
    rec = await dp._idea_record(db, user_id, await dp._his_games(db, user_id))
    standings = await load_standings(db, user_id, rec)
    history = await db[dp.COLLECTION].find({"user_id": user_id, "day": {"$lt": day.isoformat()}},
                                           {"_id": 0, "day": 1, "tasks": 1}).sort("day", -1).limit(60).to_list(None)
    first_steps = first_steps_student(await said_at_welcome(db, user_id))
    level = await dp.student_level(db, user_id)
    # Off the beginner path a habit is looked back at only while his own
    # evidence says he needs it, as on the day card.
    needs = None if first_steps else (await dp.habit_needs(db, user_id, standings, (), level))[0]
    return set(all_due_topics(curriculum_map(), standings, dp.look_back_days(history), day, level, first_steps,
                              needs))


async def lesson_look_back_due(db, user_id: str, topic_key: str) -> Optional[date]:
    """For coach memory: the due date of the look back on a "lesson:..." topic,
    read exactly as the day card reads it. None = no look back owed (or not a
    curriculum topic). Read-only."""
    from services import daily_plan as dp

    idea_id = str(topic_key or "")[len("lesson:"):] if str(topic_key or "").startswith("lesson:") else ""
    if idea_id not in curriculum_map():
        return None
    first_steps = first_steps_student(await said_at_welcome(db, user_id))
    rec = await dp._idea_record(db, user_id, await dp._his_games(db, user_id))
    standings = await load_standings(db, user_id, rec)
    st = standings.get(idea_id)
    if st is None:
        return None
    if curriculum_map()[idea_id].family == "basics":
        level = await dp.student_level(db, user_id)
        needs = None if first_steps else (await dp.habit_needs(db, user_id, standings, (), level))[0]
        if not offered(curriculum_map()[idea_id], level, first_steps, needs):
            return None
    history = await db[dp.COLLECTION].find({"user_id": user_id}, {"_id": 0, "day": 1, "tasks": 1}) \
        .sort("day", -1).limit(60).to_list(None)
    return look_back_due_date(st, dp.look_back_days(history).get(idea_id) or ())


# --------------------------------------------------------------------------
# Reading the evidence (read-only)
# --------------------------------------------------------------------------
ATTEMPTS_READ = 3000


def is_assisted(topic: Any) -> bool:
    """The study page shows the idea as a hint before he answers
    (frontend/src/pages/StudyGame.jsx, "Hint: ..."), and the theme drill's
    page is headed with the theme's name (MotifFindDrill.jsx, TOPIC_TITLES):
    both name the idea before the answer, so their answers are practice with
    help (H2, idea named), never independent (Mohit, Step 6, 16 Dec)."""
    return str(topic or "").startswith(("study-", "theme-"))


def idea_for_topic(topic: Any, study_ideas: Mapping[str, str]) -> Optional[str]:
    """A puzzle_attempts topic -> the idea it practised. "theme-<key>" is the
    idea's own drill; "study-<puzzle id>" is a real teaching game for one."""
    topic = str(topic or "")
    if topic.startswith("theme-"):
        return f"theme:{topic[len('theme-'):]}"
    if topic.startswith("study-"):
        key = study_ideas.get(topic[len("study-"):])
        return f"theme:{key}" if key else None
    return None


def skill_learned(learning: Mapping[str, Any], skill_id: str) -> Tuple[bool, int]:
    """(learned, seen) for a skill-tree lesson, by coach memory's own rule."""
    from services.coach_memory import SkillProgress

    for key in ("openings_learned", "traps_learned", "endgames_learned"):
        if skill_id in (learning.get(key) or ()):
            return True, 1
    for raw in learning.get("skills") or ():
        if isinstance(raw, Mapping) and raw.get("skill_id") == skill_id:
            known = SkillProgress.__dataclass_fields__
            sp = SkillProgress(**{k: v for k, v in raw.items() if k in known})
            return sp.is_learned(), max(int(sp.seen or 0), 1 if skill_id in (learning.get("concepts_mastered") or ()) else 0)
    # concepts_mastered alone is not learning: the review's "I understand"
    # click wrote to it too (Step 6). With no learned lesson behind it, seen.
    if skill_id in (learning.get("concepts_mastered") or ()):
        return False, 1
    return False, 0


# The answers services/answer_memory.py keeps in coach memory (coaching_topics):
# each event carries its evidence level as `answer`. A "completed" walk-through
# grades nothing and is not an answer here.
MEMORY_ANSWERS = ("right_alone", "right_with_help", "right_unmeasured", "wrong")
MEMORY_HELPED = ("right_with_help", "right_unmeasured")
# Coach-memory surfaces whose answers the day card already reads from their
# own store (puzzle_attempts, the First Steps sessions).
OWN_STORE_SURFACES = ("curriculum", "first_steps")


def memory_answer_rows(topics: Iterable[Mapping[str, Any]],
                       keys: Optional[Iterable[str]] = None) -> Dict[str, List[Dict[str, Any]]]:
    """Coach-memory answers as attempt rows ({puzzle_id, correct, at, assisted,
    surface}), by topic key: the same shape standing_from_attempts reads, so
    the day card (load_standings) and the coach's state (answer_memory.
    learning_state) judge one idea by one rule. One row per item and surface:
    one answer writes one or two events (introduced + what it proved), and a
    later answer to the same item is a retry. `keys`: only these topics."""
    wanted = set(keys) if keys is not None else None
    out: Dict[str, List[Dict[str, Any]]] = {}
    for doc in topics or ():
        key = str(doc.get("topic_key") or "")
        if wanted is not None and key not in wanted:
            continue
        seen: set = set()
        for ev in doc.get("events") or ():
            code = ev.get("answer")
            item = str((ev.get("ref") or {}).get("id") or "")
            at = _aware(ev.get("at"))
            if code not in MEMORY_ANSWERS or not item or at is None:
                continue
            pid = f"{ev.get('surface') or ''}:{item}"
            if pid in seen:
                continue
            seen.add(pid)
            out.setdefault(key, []).append({"puzzle_id": pid, "correct": code.startswith("right"),
                                            "at": at, "assisted": code in MEMORY_HELPED,
                                            "surface": ev.get("surface"), "item": item})
    return out


def skill_lesson_started(learning: Mapping[str, Any], skill_id: str) -> Tuple[bool, Optional[datetime]]:
    """(graded, last_seen) for a skill-tree lesson: graded = at least one right
    or wrong answer recorded on it (a lesson answer, or an in-game detector's
    grade), never "seen" alone."""
    for raw in learning.get("skills") or ():
        if isinstance(raw, Mapping) and raw.get("skill_id") == skill_id:
            graded = int(raw.get("correct") or 0) + int(raw.get("wrong") or 0) > 0
            return graded, _aware(raw.get("last_seen"))
    return False, None


def build_standings(ideas: Mapping[str, Idea], attempts: Iterable[Mapping[str, Any]],
                    study_ideas: Mapping[str, str], games_rec: Mapping[str, Mapping[str, Any]],
                    learning: Mapping[str, Any],
                    class_sessions: Iterable[Mapping[str, Any]] = (),
                    memory_topics: Iterable[Mapping[str, Any]] = (),
                    geometry_sessions: Iterable[Mapping[str, Any]] = ()) -> Dict[str, IdeaStanding]:
    """`memory_topics`: his coach-memory "lesson:..." topics. Their answers
    (find the better move, the endgame lesson, Play with Coach from his own
    position...) count toward the idea's standing with the drill's answers.
    `geometry_sessions`: his Board Geometry learning_sessions rows; a geometry
    idea's standing is theirs alone (standing_from_geometry)."""
    by_idea: Dict[str, List[Mapping[str, Any]]] = {}
    for key, rows in memory_answer_rows(memory_topics).items():
        iid = key[len("lesson:"):] if key.startswith("lesson:") else ""
        if iid in ideas and ideas[iid].family != "basics":
            # The theme drill's own answers are read from puzzle_attempts
            # below: their coach-memory copies would count twice.
            by_idea.setdefault(iid, []).extend(r for r in rows if r.get("surface") not in OWN_STORE_SURFACES)
    for a in attempts:
        iid = idea_for_topic(a.get("topic"), study_ideas)
        if iid in ideas:
            row = {**a, "assisted": True} if is_assisted(a.get("topic")) else a
            by_idea.setdefault(iid, []).append(row)
    by_class: Dict[str, List[Mapping[str, Any]]] = {}
    for r in class_sessions:
        if r.get("class_id") and r.get("kind") in ("class", "recall", "practice"):
            by_class.setdefault(f"steps:{r['class_id']}", []).append(r)
    by_module: Dict[str, List[Mapping[str, Any]]] = {}
    for r in geometry_sessions:
        if r.get("module_id"):
            by_module.setdefault(f"geometry:{r['module_id']}", []).append(r)
    out: Dict[str, IdeaStanding] = {}
    for iid, idea in ideas.items():
        if idea.kind == GEOMETRY_KIND:
            if iid in by_module:
                out[iid] = standing_from_geometry(by_module[iid])
        elif idea.family == "basics":
            if iid in by_class:
                out[iid] = standing_from_sessions(by_class[iid])
        elif idea.family == "tactic":
            key = iid.split(":", 1)[1]
            if iid in by_idea or key in games_rec:
                out[iid] = standing_from_attempts(by_idea.get(iid, ()), games_rec.get(key))
        else:
            learned, seen = skill_learned(learning, iid.split(":", 1)[1])
            if iid in by_idea:
                # His answers decide; the tree's own "learned" still counts.
                st = standing_from_attempts(by_idea[iid])
                if learned and not st.established:
                    st.state = StudentState.CAN_DO_ALONE
                out[iid] = st
            elif learned or seen:
                out[iid] = standing_from_skill(learned, seen, skill_lesson_started(learning, iid.split(":", 1)[1]))
    return out


async def load_standings(db, user_id: str, games_rec: Mapping[str, Mapping[str, Any]]) -> Dict[str, IdeaStanding]:
    """Where he stands on every idea, from what is already stored. Every query
    is by user_id or by puzzle id, with a projection."""
    attempts = await db.puzzle_attempts.find(
        {"user_id": user_id, "topic": {"$regex": "^(theme|study)-"}},
        {"_id": 1, "puzzle_id": 1, "correct": 1, "at": 1, "topic": 1}).sort("at", -1).limit(ATTEMPTS_READ).to_list(None)
    pids = sorted({str(a["topic"])[len("study-"):] for a in attempts if str(a.get("topic") or "").startswith("study-")})
    study_ideas: Dict[str, str] = {}
    if pids:
        async for d in db.teaching_games.find({"puzzle_id": {"$in": pids}}, {"_id": 0, "puzzle_id": 1, "idea": 1}):
            if d.get("idea"):
                study_ideas[d["puzzle_id"]] = d["idea"]
    mem = await db.coach_memory.find_one({"user_id": user_id}, {"_id": 0, "learning": 1}) or {}
    for a in attempts:
        if a.get("at") is not None and a["at"].tzinfo is None:
            from datetime import timezone

            a["at"] = a["at"].replace(tzinfo=timezone.utc)
    return build_standings(curriculum_map(), attempts, study_ideas, games_rec, mem.get("learning") or {},
                           await class_sessions(db, user_id), await memory_topics(db, user_id),
                           await geometry_sessions(db, user_id))


GEOMETRY_SESSIONS_READ = 200


async def geometry_sessions(db, user_id: str) -> List[Dict[str, Any]]:
    """His Board Geometry lesson sessions (learning_sessions, by user_id and
    lesson_type), only the fields standing_from_geometry reads. Never fails
    the day card: no read means no geometry standing."""
    import logging

    from services.board_geometry_service import LESSON_TYPE

    try:
        return await db.learning_sessions.find(
            {"user_id": user_id, "lesson_type": LESSON_TYPE},
            {"_id": 0, "module_id": 1, "mode": 1, "status": 1, "independent_passed": 1, "created_at": 1,
             "updated_at": 1, "completed_at": 1, "item_states": 1}).limit(GEOMETRY_SESSIONS_READ).to_list(None)
    except Exception:                                          # noqa: BLE001
        logging.getLogger(__name__).warning("geometry sessions not read for standings", exc_info=True)
        return []


MEMORY_TOPICS_READ = 500


async def memory_topics(db, user_id: str) -> List[Dict[str, Any]]:
    """His coach-memory lesson topics (unique index user_id + topic_key).
    Never fails the day card: no memory read means the old evidence alone."""
    import logging

    try:
        return await db.coaching_topics.find(
            {"user_id": user_id, "topic_key": {"$regex": "^lesson:"}},
            {"_id": 0, "topic_key": 1, "events": 1}).limit(MEMORY_TOPICS_READ).to_list(None)
    except Exception:                                          # noqa: BLE001
        logging.getLogger(__name__).warning("coach memory not read for standings", exc_info=True)
        return []


CLASS_SESSIONS_READ = 500


async def class_sessions(db, user_id: str) -> List[Dict[str, Any]]:
    """His own First Steps sessions (indexed on user_id, started_at)."""
    from services import first_steps as fs

    return await db[fs.SESSIONS].find(
        {"user_id": user_id, "self_serve": True},
        {"_id": 0, "session_id": 1, "kind": 1, "class_id": 1, "passed": 1, "started_at": 1,
         "finished_at": 1, "item_state": 1}).sort("started_at", 1).limit(CLASS_SESSIONS_READ).to_list(None)


# --------------------------------------------------------------------------
# Learning steps -> coach memory (services/coaching_relationship, one write)
# --------------------------------------------------------------------------
def learning_steps(earlier: Sequence[Mapping[str, Any]], puzzle_id: Any, correct: bool,
                   at_: datetime, assisted: bool = False) -> List[str]:
    """The learning-step events one answer proves, given his EARLIER answers
    on the same idea ({puzzle_id, correct, at}).

      introduced           - his first answer on this idea ever
      shown_independently  - the fresh right first answer that makes the idea
                             his own (ALONE_MIN_CORRECT of them, coordinator
                             14 Dec); earlier right answers are practice
      recalled             - a fresh right first answer at least RECALL_AFTER
                             after he first did the idea alone
      practised_with_help  - wrong, right only on a puzzle whose answer he
                             had already been shown, or answered with the idea
                             shown as a hint (`assisted`: the study page)

    Agreed with the coach-memory window: only a correct first answer with no
    reveal is ever sent as shown_independently or recalled."""
    steps = [] if earlier else ["introduced"]
    first_try = puzzle_id not in {a.get("puzzle_id") for a in earlier}
    if assisted or not (first_try and correct):
        return steps + ["practised_with_help"]
    before = standing_from_attempts(earlier)
    if before.established_at is not None:
        # Already done alone: a fresh right answer days later is recall;
        # sooner, it is more practice, not a new proof.
        return steps + (["recalled"] if at_ - before.established_at >= RECALL_AFTER else ["practised_with_help"])
    after = standing_from_attempts(list(earlier) + [{"puzzle_id": puzzle_id, "correct": True, "at": at_}])
    # shown_independently only when this answer makes it his own (the
    # ALONE_MIN_CORRECT-th fresh right answer); earlier ones are practice.
    return steps + (["shown_independently"] if after.established_at is not None else ["practised_with_help"])


async def record_learning_step(db, user_id: str, topic: Any, puzzle_id: Any, correct: bool,
                               attempt_id: Any, now: Optional[datetime] = None) -> List[str]:
    """Write the learning steps one graded answer proves to coach memory, with
    the attempt as the proof. Never raises: not remembering is no reason to
    fail the answer. Returns the steps written."""
    import logging
    from datetime import timezone

    try:
        from services import coaching_relationship as cr

        now = now or datetime.now(timezone.utc)
        topic = str(topic or "")
        study_ideas: Dict[str, str] = {}
        if topic.startswith("study-"):
            doc = await db.teaching_games.find_one({"puzzle_id": topic[len("study-"):]}, {"_id": 0, "idea": 1})
            if doc and doc.get("idea"):
                study_ideas[topic[len("study-"):]] = doc["idea"]
        idea_id = idea_for_topic(topic, study_ideas)
        if idea_id not in curriculum_map():
            return []
        rows = await db.puzzle_attempts.find(
            {"user_id": user_id, "topic": {"$regex": "^(theme|study)-"}},
            {"_id": 1, "puzzle_id": 1, "correct": 1, "at": 1, "topic": 1}).sort("at", -1).limit(ATTEMPTS_READ).to_list(None)
        pids = sorted({str(r["topic"])[len("study-"):] for r in rows if str(r.get("topic") or "").startswith("study-")})
        pids = [p for p in pids if p not in study_ideas]
        if pids:
            async for d in db.teaching_games.find({"puzzle_id": {"$in": pids}}, {"_id": 0, "puzzle_id": 1, "idea": 1}):
                if d.get("idea"):
                    study_ideas[d["puzzle_id"]] = d["idea"]
        earlier = []
        for r in rows:
            if str(r.get("_id")) == str(attempt_id) or idea_for_topic(r.get("topic"), study_ideas) != idea_id:
                continue
            if r.get("at") is not None and r["at"].tzinfo is None:
                r["at"] = r["at"].replace(tzinfo=timezone.utc)
            earlier.append({**r, "assisted": True} if is_assisted(r.get("topic")) else r)
        assisted = is_assisted(topic)
        steps = learning_steps(earlier, puzzle_id, bool(correct), now, assisted=assisted)
        # The puzzle is the item (a second answer to it is a retry), and the
        # answer's code rides along, so coach memory reads it as the day card
        # does (answer_memory.learning_state).
        first_try = puzzle_id not in {a.get("puzzle_id") for a in earlier}
        code = drill_answer_code(bool(correct), assisted, first_try)
        ref = {"kind": "puzzle", "id": str(puzzle_id)} if puzzle_id else None
        for step in steps:
            await cr.record_once(db, user_id, f"lesson:{idea_id}", step, "curriculum", ref=ref, now=now,
                                 answer=code, assisted=code == "right_with_help" or None)
        return steps
    except Exception:
        logging.getLogger(__name__).exception("learning step not recorded for %s", user_id)
        return []


def drill_answer_code(correct: bool, assisted: bool, first_try: bool) -> str:
    """An answer's evidence code (answer_memory's codes): wrong; right with
    the idea named or on a retry is with help; else right alone."""
    if not correct:
        return "wrong"
    return "right_with_help" if assisted or not first_try else "right_alone"


def skill_steps(outcome: str, first_time: bool) -> List[str]:
    """Learning steps for a skill-tree lesson page (/engine2/skill-seen and
    /engine2/skill-completed). A lesson walks him through the idea, so a
    completed lesson is practice with help, never independent proof; the
    independent steps come from fresh positions, not from lesson pages."""
    steps = ["introduced"] if first_time else []
    if outcome in ("correct", "wrong"):
        steps.append("practised_with_help")
    return steps


async def record_skill_step(db, user_id: str, skill_id: str, outcome: str, first_time: bool,
                            content_ref: Any = None) -> List[str]:
    """Write a skill-tree lesson's learning steps to coach memory. Never raises."""
    import logging

    try:
        from services import coaching_relationship as cr

        idea_id = f"skill:{skill_id}"
        if idea_id not in curriculum_map():
            return []
        steps = skill_steps(outcome, first_time)
        ref = {"kind": "lesson", "id": str(content_ref or skill_id)}
        for step in steps:
            await cr.record(db, user_id, f"lesson:{idea_id}", step, "curriculum", ref=ref)
        return steps
    except Exception:
        logging.getLogger(__name__).exception("skill step not recorded for %s", user_id)
        return []


def class_steps(earlier: Sequence[Mapping[str, Any]], session: Mapping[str, Any]) -> List[str]:
    """Learning steps one finished First Steps session proves, given his
    EARLIER finished sessions of the same class.

      introduced           - his first session of this class ever
      practised_with_help  - the class passed (it named the idea in the same
                             sitting: with help, Step 6), finished without
                             passing, or a look back not right first time
      shown_independently  - a look back right first time at least
                             RECALL_AFTER after the pass (alone)
      recalled             - another such look back RECALL_AFTER after that

    A practice on real games is practice whatever the answers: like a right
    puzzle answer soon after the idea was done alone (learning_steps), it is
    not a new proof."""
    steps = [] if earlier else ["introduced"]
    if session.get("kind") == "practice":
        return steps + ["practised_with_help"]
    before = standing_from_sessions(earlier)
    if session.get("kind") == "recall":
        finished = _aware(session.get("finished_at"))
        if recall_right(session) and finished and before.passed_at is not None:
            if before.established_at is None and finished - before.passed_at >= RECALL_AFTER:
                return steps + ["shown_independently"]
            if before.established_at is not None and finished - before.established_at >= RECALL_AFTER:
                return steps + ["recalled"]
        return steps + ["practised_with_help"]
    return steps + ["practised_with_help"]


def class_answer_code(session: Mapping[str, Any]) -> str:
    """A finished First Steps session's evidence code: a practice on real
    games grades nothing; a class pass is right with help (same sitting); a
    look back right first time is right alone; anything else is wrong."""
    kind = session.get("kind")
    if kind == "practice":
        return "completed"
    if kind == "recall":
        return "right_alone" if recall_right(session) else "wrong"
    return "right_with_help" if session.get("passed") else "wrong"


async def record_class_step(db, user_id: str, session: Mapping[str, Any]) -> List[str]:
    """Write one finished First Steps session's learning steps to coach
    memory, with the session as the proof. Never raises."""
    import logging

    try:
        from services import coaching_relationship as cr

        idea_id = f"steps:{session.get('class_id')}"
        if idea_id not in curriculum_map():
            return []
        earlier = [r for r in await class_sessions(db, user_id)
                   if r.get("class_id") == session.get("class_id") and r.get("finished_at")
                   and r.get("session_id") != session.get("session_id")]
        steps = class_steps(earlier, session)
        code = class_answer_code(session)
        ref = {"kind": "learning_session", "id": str(session.get("session_id"))}
        for step in steps:
            await cr.record_once(db, user_id, f"lesson:{idea_id}", step, "first_steps", ref=ref,
                                 answer=code, assisted=code == "right_with_help" or None)
        return steps
    except Exception:
        logging.getLogger(__name__).exception("class step not recorded for %s", user_id)
        return []
