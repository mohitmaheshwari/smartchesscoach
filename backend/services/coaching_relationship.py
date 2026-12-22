"""What has happened between the coach and the student, topic by topic.

Scope: C:\\Users\\MIISCO\\chessguru_tasks\\COACH_MEMORY\\scope.md (approved by the
coordinator 14 Dec 2026). Mohit's brief: "a coach who remembers what has
happened between itself and the player, not simply a coach who remembers chess
statistics."

What this file adds, and only this:
  - `coaching_topics`: one document per (student, topic) holding the topic's
    id, pointers to the records that already exist, and a timestamped list of
    lifecycle events. No copy of an answer, a game, a move list or a score, and
    no judgement about the student.
  - the watchlist check: in games played since the advice, how many chances
    to use it were there, and were they handled or missed. Read off fields
    `move_observations` already stores; nothing here judges chess.
  - the rules that choose what Home talks about next.

Why not the coach file: `player_coach_files` is a cache rebuilt from games
after every analysed game, documented as safe to delete
(player_coach_file.py:5-7). "He answered", "he postponed it", "practice
started" cannot be rebuilt from games, so a rebuild would erase them. The
weekly plan keeps its own state collection for the same reason
(player_plan_week.py:5-8).

What it deliberately never does:
  - count the absence of chances as improvement. Zero chances is "no chance
    yet", whatever the number of games;
  - count a coach game, an unrated game, or anything found after a hint as
    independent;
  - claim that coaching caused a change. A verdict says what happened in the
    games, never why;
  - infer an event the student did not do. "seen" comes only from the page
    saying the conversation was on screen; "understood" is never written.

Pure functions take everything they need; the async ones read and write.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

COLLECTION = "coaching_topics"
# Events kept per topic. A topic that lives for months under daily use stays
# far below this; the cap only stops a runaway writer growing one document.
EVENTS_KEPT = 500
# Newest analysed games the watchlist reads per check. Bounded on purpose:
# the read is games -> move_observations by game id, never game_analyses.
WATCH_GAMES = 20

# --------------------------------------------------------------------------
# Decision numbers. STARTING PICKS, not measured thresholds: they decide what
# the coach says first and are to be tuned on real students (coordinator,
# 14 Dec). They are not a statistical claim and must not be quoted as one.
# --------------------------------------------------------------------------
# "Improving": since the advice, at least this many independent chances ...
IMPROVING_MIN_CHANCES = 3
# ... spread over at least this many games, most of them handled, and a
# smaller share handled before the advice on the same field.
IMPROVING_MIN_GAMES = 2
# "Resolved": at least this many independent chances handled since the
# advice ...
RESOLVED_MIN_HANDLED = 5
# ... across at least this many games ...
RESOLVED_MIN_GAMES = 3
# ... with none of the last this-many chances missed.
RESOLVED_CLEAN_LAST = 3
# A talk shown but not answered is carried on for this many days.
UNFINISHED_DAYS = 7
# A miss in a game analysed this recently, never selected or discussed, is
# still offered on a later visit with no new games (coordinator, 17 Dec, the
# S11 journey: D4's misses were never offered again on D5).
MISS_CARRY_DAYS = 7
# Practice assigned and not done is offered again at most this often.
PRACTICE_NUDGE_DAYS = 3
# A pattern is a new concern only when it shows up in this many of the new
# games: one slip is not a weakness (Mohit, 10 Dec).
NEW_CONCERN_MIN_GAMES = 2
# ... and only once the student has this many analysed games at all. For a
# brand-new student two games can be bad form, not a pattern (Mohit, 10 Dec):
# the same moment is offered as a teaching moment instead. STARTING PICK.
NEW_CONCERN_MIN_HISTORY = 5
# The same method is not given a third time without an applied chance.
SAME_METHOD_LIMIT = 2
# Tried and failed is not "no evidence": after this many different positions
# answered wrong on an idea he does not know, the coach steps back to a worked
# example (play_out_the_line) instead of saying the idea again (coordinator,
# 16 Dec, Milestone 1 Step 3 part M).
STEP_BACK_AFTER_WRONG = 3
# One visit: the same talk is returned on reloads until a new game is analysed
# or this many hours pass, so an answered talk does not vanish on refresh.
VISIT_HOURS = 12

# --------------------------------------------------------------------------
# Vocabulary
# --------------------------------------------------------------------------
LEARNING_EVENTS = ("introduced", "practised_with_help", "shown_independently",
                   "recalled", "applied_in_game")
EVENT_TYPES = frozenset((
    "discovered", "selected", "presented", "seen", "responded", "discussed",
    "advice_given", "practice_assigned", "practice_started", "practice_completed",
    "skipped", "postponed", "dismissed", "monitoring", "reassessed", "applied",
    "repeated", "improving", "resolved", "reopened", "checkpoint_checked",
    # A Watch stop's lines were shown ("Show me") before any try: no answer, no
    # lifecycle state (a "seen" would turn a resolved topic back), only the fact
    # that a later try there had the answer in front of it. Step 6b.
    "line_shown",
    # Coaching objectives (Step 9C, services/coaching_objective.py). History
    # only: they never move the topic's lifecycle state, so a watched topic
    # stays watched whatever the objective says.
    "objective_suspected", "objective_seen", "objective_dropped", "objective_lead",
) + LEARNING_EVENTS)
# The five strands of a coaching objective, and what kind of gap a suspected
# one is (Step 9C scope, section 3 item 4). Codes only.
STRANDS = ("repair", "learn", "develop", "apply", "retain")
OBJECTIVE_KINDS = ("does_not_know", "does_not_notice", "does_not_apply", "other")
# The only events a page may send. Every other event is written by the server
# inside the endpoint where the thing happened, so no page can record
# something that did not occur.
CLIENT_EVENTS = frozenset(("seen", "skipped", "postponed", "dismissed") + LEARNING_EVENTS)
# Events that move a topic's lifecycle state. The others (selected,
# responded, applied, ...) are history only.
STATE_EVENTS = frozenset((
    "discovered", "presented", "seen", "discussed", "practice_assigned",
    "practice_completed", "monitoring", "reassessed", "improving", "resolved",
    "reopened", "skipped", "postponed", "dismissed",
))
# A pointer to an existing record. Never the record.
REF_KINDS = frozenset(("reflection", "pwc_session", "pwc_decision",
                       "diagnostic_attempt", "solve_attempt", "learning_session",
                       "daily_task", "game_move", "lesson", "puzzle",
                       "academy_report", "academy_homework"))
PICKS = ("follow_up_applied", "follow_up_repeated", "objective_moment",
         "new_concern", "good_decision", "teaching_moment", "unfinished",
         "practice_waiting", "look_back", "teach_new")
METHODS = ("explain_idea", "own_game_positions", "play_out_the_line",
           "decision_talk", "training_game")
VERDICTS = ("no_chance", "applied", "repeated", "mixed", "improving", "resolved")

# Game-weakness topics use the keys the moments and the objective already use
# (progress_two.same_topic, coaching_objective.OBJECTIVE_TITLES). Lesson topics
# are "lesson:<curriculum id>", agreed with the curriculum window 14 Dec.
# "need:<slug>": a coaching objective with no lesson and no detector behind
# it (Step 9C: "a need may have no lesson, no idea id and no detector").
_TOPIC_RX = re.compile(r"^(?:[a-z0-9_]{1,60}|lesson:[a-z0-9_:\-]{1,120}|need:[a-z0-9_]{1,60})$")
# Topics that are the same idea when matching or ordering (same_topic): the
# moments, the objective, the curriculum habits and Home's talk read this.
_SAME_AS = {"fork": "missed_tactic", "pin": "missed_tactic", "skewer": "missed_tactic",
            "missed_fork": "missed_tactic", "opponent_threats": "king_safety"}
# The topic a chance is COUNTED and STORED under. Their threats stay their
# own topic: the threat fields count any newly attacked piece, so filing them
# under king_safety named the king for a piece left en prise (coordinator,
# 15 Dec). Matching keeps _SAME_AS so the other pages do not change.
_COUNTED_AS = {"fork": "missed_tactic", "pin": "missed_tactic", "skewer": "missed_tactic",
               "missed_fork": "missed_tactic"}


def counted_topic(key: Any) -> str:
    """The topic key a pattern is counted and stored under."""
    key = str(key or "")
    return _COUNTED_AS.get(key, key)
_NOT_INDEPENDENT_PLATFORMS = ("coach", "chessguru")

# Where a game topic's knowledge evidence lives: its own learning events, plus
# those of the curriculum lessons that teach the same chances chance_outcome
# counts. missed_tactic's chances are a mate in one, a free piece, a fork or a
# skewer, so knowing any of those four counts (coordinator, 14 Dec).
_LESSONS_FOR = {
    "missed_tactic": ("lesson:theme:mate_in_one", "lesson:theme:hanging_piece",
                      "lesson:theme:fork", "lesson:theme:skewer"),
    "fork": ("lesson:theme:fork",),
    "missed_fork": ("lesson:theme:fork",),
    "skewer": ("lesson:theme:skewer",),
}
# "Knows it": the idea was done alone (the curriculum's rule, which the
# diagnostic follows too) or recalled later.
KNOWS_EVENTS = ("shown_independently", "recalled")


def proves_knowing(ev: Mapping[str, Any]) -> bool:
    """Does this stored event show he knows the idea ALONE? A KNOWS event,
    except those written before Step 6 (Mohit, 16 Dec) by pages that name the
    idea before the answer, which are re-read as help:
      - the placement diagnostic (its puzzle is headed with the idea);
      - the theme drill (surface "curriculum", not a skill lesson);
      - a First Steps class passed in the sitting that taught it (a
        shown_independently with no answer code; a later right recall,
        written since, carries one).
    No stored row is rewritten: old rows are read under the new rule."""
    if ev.get("type") not in KNOWS_EVENTS:
        return False
    surface, kind = ev.get("surface"), (ev.get("ref") or {}).get("kind")
    if surface == _DIAGNOSTIC_SURFACE:
        return False
    if surface == "curriculum" and kind != "lesson":
        return False
    if surface == "first_steps" and ev.get("type") == "shown_independently" and not ev.get("answer"):
        return False
    return True


def valid_topic(topic_key: Any) -> bool:
    return isinstance(topic_key, str) and bool(_TOPIC_RX.match(topic_key))


def same_topic(a: Any, b: Any) -> bool:
    one, two = str(a or ""), str(b or "")
    return bool(one) and bool(two) and _SAME_AS.get(one, one) == _SAME_AS.get(two, two)


def move_ref(game_id: Any, ply: Any) -> Dict[str, str]:
    return {"kind": "game_move", "id": f"{game_id}:{ply}"}


# --------------------------------------------------------------------------
# Events
# --------------------------------------------------------------------------
# Counts an event may carry. chances/handled/missed/games: since the advice
# (the verdict's). new_*: the independent chances in the games this check saw
# for the first time, so a week can be told from its own games.
_COUNT_KEYS = ("chances", "handled", "missed", "games", "new_chances", "new_handled", "new_missed")


def make_event(event_type: str, at: datetime, surface: str, *,
               ref: Optional[Mapping[str, Any]] = None,
               assisted: Optional[bool] = None,
               games: Optional[Sequence[Any]] = None,
               counts: Optional[Mapping[str, Any]] = None,
               pick: Optional[str] = None,
               method: Optional[str] = None,
               answer: Optional[str] = None,
               concepts: Optional[Sequence[str]] = None,
               help: Optional[str] = None,
               strand: Optional[str] = None,
               kind: Optional[str] = None,
               habit: Optional[str] = None) -> Dict[str, Any]:
    """One event, built from whitelisted keys only, so no free text, answer
    or score can ride along. Raises ValueError on anything outside the
    vocabulary: a bad event is a bug in the caller, not something to keep."""
    if event_type not in EVENT_TYPES:
        raise ValueError(f"unknown event type: {event_type!r}")
    if not isinstance(at, datetime):
        raise ValueError("at must be a datetime")
    surface = str(surface or "").strip()
    if not re.match(r"^[a-z0-9_]{1,40}$", surface):
        raise ValueError(f"bad surface: {surface!r}")
    ev: Dict[str, Any] = {"type": event_type, "at": at, "surface": surface}
    if ref is not None:
        ref_kind, rid = str(ref.get("kind") or ""), str(ref.get("id") or "")
        if ref_kind not in REF_KINDS or not rid or len(rid) > 200:
            raise ValueError(f"bad ref: {ref!r}")
        ev["ref"] = {"kind": ref_kind, "id": rid}
    if assisted is not None:
        ev["assisted"] = bool(assisted)
    if games:
        ev["games"] = [str(g) for g in list(games)[:WATCH_GAMES]]
    if counts:
        ev["counts"] = {k: int(v) for k, v in counts.items()
                        if k in _COUNT_KEYS and isinstance(v, int)}
    if pick is not None:
        if pick not in PICKS:
            raise ValueError(f"bad pick: {pick!r}")
        ev["pick"] = pick
    if method is not None:
        if method not in METHODS:
            raise ValueError(f"bad method: {method!r}")
        ev["method"] = method
    if answer is not None:
        # The answer's CODE (Home 2's choice id), never the words. The words
        # stay in reflection_sessions, which `ref` points at.
        if not re.match(r"^[a-z_]{1,30}$", str(answer)):
            raise ValueError(f"bad answer code: {answer!r}")
        ev["answer"] = str(answer)
    if concepts:
        ev["concepts"] = [c for c in concepts if re.match(r"^CG-\d{2}-\d{2}$", str(c))][:20]
    if help is not None:
        # The help the student had before answering, as a CODE (answer_memory's
        # "none" or a HELP_GIVEN name), never words. Step 6b.
        if not re.match(r"^[a-z_]{1,20}$", str(help)):
            raise ValueError(f"bad help code: {help!r}")
        ev["help"] = str(help)
    if strand is not None:
        if strand not in STRANDS:
            raise ValueError(f"bad strand: {strand!r}")
        ev["strand"] = strand
    if kind is not None:
        if kind not in OBJECTIVE_KINDS:
            raise ValueError(f"bad objective kind: {kind!r}")
        ev["kind"] = kind
    if habit is not None:
        # The clock habit an advice_given names (9F clock note), from
        # clock_note.HABITS only. The watch reads it to judge the right chance.
        from services.clock_note import HABITS
        if habit not in HABITS:
            raise ValueError(f"bad habit: {habit!r}")
        ev["habit"] = str(habit)
    return ev


def state_of(events: Sequence[Mapping[str, Any]]) -> Optional[str]:
    """The lifecycle state: the newest event that moves it."""
    for ev in reversed(list(events or [])):
        if ev.get("type") in STATE_EVENTS:
            return str(ev["type"])
    return None


def on_watchlist(doc: Optional[Mapping[str, Any]]) -> bool:
    """Watched from the advice until resolved or dismissed. A reopened topic
    is watched again."""
    if not doc or not doc.get("watch"):
        return False
    return state_of(doc.get("events") or []) not in ("resolved", "dismissed")


def _last(events: Sequence[Mapping[str, Any]], types: Iterable[str]) -> Optional[Mapping[str, Any]]:
    wanted = set(types)
    for ev in reversed(list(events or [])):
        if ev.get("type") in wanted:
            return ev
    return None


def discussed_moves(topics: Iterable[Mapping[str, Any]]) -> set:
    """(game_id, ply) of every move already talked through, on any topic."""
    out = set()
    for doc in topics or []:
        for ev in doc.get("events") or []:
            ref = ev.get("ref") or {}
            if ev.get("type") in ("responded", "discussed") and ref.get("kind") == "game_move":
                gid, _, ply = str(ref.get("id") or "").rpartition(":")
                if gid:
                    out.add((gid, _int_or_str(ply)))
    return out


def selected_moves(topics: Iterable[Mapping[str, Any]]) -> set:
    """(game_id, ply) of every move a visit already picked for a talk."""
    out = set()
    for doc in topics or []:
        for ev in doc.get("events") or []:
            ref = ev.get("ref") or {}
            if ev.get("type") == "selected" and ref.get("kind") == "game_move":
                gid, _, ply = str(ref.get("id") or "").rpartition(":")
                if gid:
                    out.add((gid, _int_or_str(ply)))
    return out


def moment_topic(m: Mapping[str, Any]) -> str:
    """The topic a moment is about: a mate it allowed is king safety, else its
    pattern as counted."""
    return "king_safety" if m.get("mate") else counted_topic(m.get("pattern"))


def _int_or_str(v: Any) -> Any:
    try:
        return int(v)
    except (TypeError, ValueError):
        return v


# --------------------------------------------------------------------------
# Chances in games (the watchlist's evidence)
# --------------------------------------------------------------------------
_TACTIC_MOTIFS = ("mate_in_one", "free_material", "fork", "skewer")


def chance_outcome(topic_key: str, row: Mapping[str, Any],
                   later: Optional[Mapping[str, Any]] = None) -> Optional[str]:
    """"handled", "missed", or None when this move gave no chance for the
    topic. Read off stored, board-proved fields only:

      piece_safety            destination_safety_exact: eligible, outcome handled/miss
      opponent_threats        responded_to_threat / ignored_opponent_threat (their
                              last move newly attacked one of our pieces: a stronger
                              piece, an undefended one, or two at once; the move
                              answered it or not). Not king threats: king_safety has
                              no chance field until a king-only one exists
                              (coordinator, 15 Dec)
      missed_tactic           tactic_opportunity: a proved mate in one, free piece,
                              fork or skewer existed; taken or not
      fork / skewer /         the same, that motif only
      free_material

    A tactic chance skipped is "missed" only when skipping it cost something
    (see `_tactic_outcome`). `later` is the student's next move in the same
    game, which says whether a skipped mate in one still left a forced mate.

    Any other topic has no chance field and returns None: the watchlist then
    says it cannot count chances for it, which is never read as improvement.
    """
    key = str(topic_key or "")
    if key in ("fork", "missed_fork", "skewer"):
        motif = "skewer" if key == "skewer" else "fork"
        return _tactic_outcome(row, (motif,), later)
    if key == "free_material":
        return _tactic_outcome(row, ("free_material",), later)
    key = counted_topic(key)
    if key == "piece_safety":
        fact = row.get("destination_safety_exact") or {}
        if not isinstance(fact, Mapping) or not fact.get("eligible"):
            return None
        outcome = fact.get("outcome")
        return "handled" if outcome == "handled" else "missed" if outcome == "miss" else None
    if key == "opponent_threats":
        if row.get("ignored_opponent_threat"):
            return "missed"
        if row.get("responded_to_threat"):
            return "handled"
        return None
    if key == "missed_tactic":
        return _tactic_outcome(row, _TACTIC_MOTIFS, later)
    return None


# Stored evals put a mate at about 10,000 (services/line_board.MATE_SCORE);
# anything this far out is a forced mate, not a material count.
MATE_EVAL = 9000


def _tactic_outcome(row: Mapping[str, Any], motifs: Sequence[str],
                    later: Optional[Mapping[str, Any]] = None) -> Optional[str]:
    """`fires` means the board proved a chance and the move played was not one
    of the proved winners. That alone is not a miss: on Mohit's own games
    (15 Dec) 11 of the 13 cheapest "misses" took the same piece another way,
    won more, or were already mating (COACH_MEMORY/scope_tactic_miss_costs.md).

    So a skipped chance is "missed" only when it cost something:
      - a mate in one: only if the move gave up the forced mate, read from the
        stored mate score of the student's next move (`later`); cannot tell
        without it
      - anything else: only if the engine graded the move and it lost more
        than FOUND_WITHIN_CP (half a pawn, the same line Play with Coach uses
        to name a better move); a skip that cost less did as well as the chance
    No engine grade means cannot tell (None), never "handled": a missing
    cp_loss is stored as 0."""
    opp = row.get("tactic_opportunity") or {}
    if not isinstance(opp, Mapping):
        return None
    eligible = {m: opp[m] for m in motifs
                if isinstance(opp.get(m), Mapping) and opp[m].get("eligible")}
    if not eligible:
        return None
    if not all(v.get("fires") for v in eligible.values()):
        return "handled"
    if "mate_in_one" in eligible:
        kept = _kept_forced_mate(row, later)
        return None if kept is None else "handled" if kept else "missed"
    if not (row.get("execution_quality") or row.get("evaluation")):
        return None
    try:
        cost = float(row.get("cp_loss"))
    except (TypeError, ValueError):
        return None
    return "missed" if cost > FOUND_WITHIN_CP else "handled"


def _kept_forced_mate(row: Mapping[str, Any], later: Optional[Mapping[str, Any]]) -> Optional[bool]:
    """After skipping a mate in one, did the student still have a forced mate?
    Read from `eval_before` of his next move, which is white-relative (the
    after-move eval is not: its frame flips at the mate sentinel)."""
    colour = str(row.get("color") or "").lower()
    if not later or colour not in ("white", "black"):
        return None
    try:
        value = float(later.get("eval_before"))
    except (TypeError, ValueError):
        return None
    return value >= MATE_EVAL if colour == "white" else value <= -MATE_EVAL


def chance_field_exists(topic_key: str) -> bool:
    key = str(topic_key or "")
    return key in ("fork", "missed_fork", "skewer") or \
        counted_topic(key) in ("piece_safety", "opponent_threats", "missed_tactic", "time_management")


def independent_game(game: Mapping[str, Any]) -> bool:
    """A game the student played on his own: not against the coach, and not
    a game the platform marks unrated. Chess.com rows may carry no `rated`
    field; only an explicit False excludes a game."""
    if str(game.get("platform") or "").lower() in _NOT_INDEPENDENT_PLATFORMS:
        return False
    return game.get("rated") is not False


def chances(topic_key: str, games: Sequence[Mapping[str, Any]],
            rows: Sequence[Mapping[str, Any]], habit: Optional[str] = None) -> List[Dict[str, Any]]:
    """Every chance for the topic in these games, oldest first. Only the
    student's own moves count; each carries whether its game was independent.

    time_management is counted per game from the PGN clocks, not per move:
    one chance per game, judged by the clock habit the coach gave (`habit`,
    services/clock_note.habit_outcome). A game loaded without its PGN gives
    no chance."""
    if counted_topic(topic_key) == "time_management":
        return _clock_chances(games, habit)
    by_id = {str(g.get("game_id")): g for g in games or []}
    own: Dict[str, List[Mapping[str, Any]]] = {}
    for row in rows or []:
        game = by_id.get(str(row.get("game_id")))
        if not game:
            continue
        colour = game.get("user_color")
        if row.get("color") and colour and row.get("color") != colour:
            continue
        own.setdefault(str(row.get("game_id")), []).append(row)
    out: List[Tuple[Any, int, Dict[str, Any]]] = []
    for gid, game_rows in own.items():
        game = by_id[gid]
        game_rows.sort(key=_ply_of)
        for i, row in enumerate(game_rows):
            later = game_rows[i + 1] if i + 1 < len(game_rows) else None
            outcome = chance_outcome(topic_key, row, later)
            if not outcome:
                continue
            _add_chance(out, game, row, outcome)
    floor = datetime.min.replace(tzinfo=timezone.utc)
    out.sort(key=lambda t: (t[0] or floor, t[1]))
    return [c for _, _, c in out]


def _clock_chances(games: Sequence[Mapping[str, Any]], habit: Optional[str]) -> List[Dict[str, Any]]:
    """One clock chance per game that gives one (9F clock note), oldest first."""
    from services import clock_note

    out: List[Tuple[Any, int, Dict[str, Any]]] = []
    for game in games or []:
        read = clock_note.read_game(game)
        outcome = clock_note.habit_outcome(read, habit)
        if not outcome:
            continue
        move = clock_note.HABIT_MOVE if habit == "keep_a_third" else \
            clock_note.ENDING_MOVE if habit == "twice_your_time" else clock_note.MIDDLE_MOVE
        ply = clock_note.ref_ply(read, str(game.get("user_color")), move)
        _add_chance(out, game, {"game_id": game.get("game_id"), "ply": ply}, outcome)
    floor = datetime.min.replace(tzinfo=timezone.utc)
    out.sort(key=lambda t: (t[0] or floor, t[1]))
    return [c for _, _, c in out]


def _ply_of(row: Mapping[str, Any]) -> int:
    ply = row.get("ply") if row.get("ply") is not None else row.get("move_number")
    try:
        return int(ply or 0)
    except (TypeError, ValueError):
        return 0


def _add_chance(out: List[Tuple[Any, int, Dict[str, Any]]], game: Mapping[str, Any],
                row: Mapping[str, Any], outcome: str) -> None:
    ply = row.get("ply") if row.get("ply") is not None else row.get("move_number")
    out.append((_when(game.get("played_at_utc") or game.get("played_at")), int(ply or 0), {
        "game_id": str(row.get("game_id")), "ply": ply, "outcome": outcome,
        "independent": independent_game(game),
        # The stored board facts, so a page can draw the move without
        # another read. Not a judgement: the outcome above is the field's.
        "fen_before": row.get("fen_before"), "move_san": row.get("move_san"),
        "move_uci": row.get("move_uci"),
        # The game page's ?move= is the move number (progress_two's href).
        "move_number": row.get("move_number"),
    }))


def _when(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str) and value:
        try:
            d = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return d if d.tzinfo else d.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


def judge(since: Sequence[Mapping[str, Any]],
          before: Sequence[Mapping[str, Any]] = ()) -> Dict[str, Any]:
    """What the games since the advice show. Independent chances only.

    no_chance  the games gave no chance: NOT improvement, whatever their number
    applied    every chance handled
    repeated   every chance missed
    mixed      some of each
    improving  enough chances over enough games, most handled, and a smaller
               share handled before the advice on the same field
    resolved   many handled over several games and none of the latest missed

    Says what happened, never why: no verdict claims the lesson caused it.
    """
    mine = [c for c in since or [] if c.get("independent")]
    handled = [c for c in mine if c.get("outcome") == "handled"]
    missed = [c for c in mine if c.get("outcome") == "missed"]
    games = {c.get("game_id") for c in mine}
    result: Dict[str, Any] = {
        "chances": len(mine), "handled": len(handled), "missed": len(missed),
        "games": len(games),
        "latest_applied": dict(handled[-1]) if handled else None,
        "latest_missed": dict(missed[-1]) if missed else None,
    }
    if not mine:
        result["verdict"] = "no_chance"
        return result

    last = mine[-RESOLVED_CLEAN_LAST:]
    if (len(handled) >= RESOLVED_MIN_HANDLED and len(games) >= RESOLVED_MIN_GAMES
            and len(last) == RESOLVED_CLEAN_LAST
            and all(c.get("outcome") == "handled" for c in last)):
        result["verdict"] = "resolved"
        return result

    then = [c for c in before or [] if c.get("independent")]
    share_now = len(handled) / len(mine)
    share_then = (sum(1 for c in then if c.get("outcome") == "handled") / len(then)) if then else None
    if (len(mine) >= IMPROVING_MIN_CHANCES and len(games) >= IMPROVING_MIN_GAMES
            and share_now > 0.5 and share_then is not None and share_then < share_now):
        result["verdict"] = "improving"
        return result

    result["verdict"] = "applied" if not missed else "repeated" if not handled else "mixed"
    return result


def events_for_verdict(verdict: Mapping[str, Any], state: Optional[str]) -> List[str]:
    """The lifecycle events one watchlist check writes. `reassessed` always,
    because the check ran; the rest only from what the games showed."""
    out = ["reassessed"]
    if verdict.get("handled"):
        out.append("applied")
    if verdict.get("missed"):
        out.append("repeated")
        if state == "resolved":
            out.append("reopened")
    if verdict.get("verdict") in ("improving", "resolved"):
        out.append(str(verdict["verdict"]))
    return out


# --------------------------------------------------------------------------
# Knowledge versus application, and changing the method
# --------------------------------------------------------------------------
def knows_but_not_applying(knows: bool, game_missed: int) -> bool:
    """Done alone in practice or the diagnostic (`knows_idea`), and missed in
    real games at least twice: the coach asks why it was not seen, and does
    not teach the idea again (master §18)."""
    return bool(knows) and game_missed >= 2


def lessons_for(topic_key: Any) -> Tuple[str, ...]:
    key = str(topic_key or "")
    return _LESSONS_FOR.get(key) or _LESSONS_FOR.get(counted_topic(key)) or ()


def knows_idea(topic_key: Any, topics: Iterable[Mapping[str, Any]]) -> bool:
    """Has he done this topic's idea alone? Read on the topic itself and on the
    lessons that teach it (lessons_for): the curriculum writes its learning
    events on "lesson:..." topics, never on the game topic."""
    keys = {str(topic_key or "")} | set(lessons_for(topic_key))
    return any(proves_knowing(ev)
               for doc in topics or [] if doc.get("topic_key") in keys
               for ev in doc.get("events") or [])


# Home's answer codes, grouped by what they tell the coach. Board-built answers
# (R85) name an intention (aim_*), a threat not noticed, or a move seen and
# weighed. Agreed with the Home window 14 Dec.
def answer_kind(answer: Optional[str]) -> Optional[str]:
    code = str(answer or "")
    if code == "plan" or code.startswith("aim_"):
        return "intention"
    if code in ("missed", "missed_threat"):
        return "not_seen"
    if code in ("saw", "considered"):
        return "seen_and_weighed"
    return None


def next_method(*, answer: Optional[str], knows: bool, practice_missed: int,
                game_missed: int, line_wrong: bool,
                methods_given: Sequence[str], wrong_answers: int = 0) -> str:
    """The next way to teach this topic (master §35, §53). Two students with
    the same mistake get different ACTIVITIES, not different words.

      an intention ("I had a plan", aim_*)  -> talk about the decision, then a game
      saw it / considered it, or a wrong
      line played out                   -> play the line out on the board
      knows it in puzzles, misses games -> own-game positions with no hint, then
                                           a training game; never more puzzles
      tried and failed: STEP_BACK_AFTER_WRONG
      positions answered wrong, not known -> a worked example: the proved
                                           better line played on the board
                                           (play_out_the_line)
      "I did not see it", or misses
      everywhere                        -> explain the idea on his own position

    A method already given SAME_METHOD_LIMIT times with no applied chance moves
    one step on, so the same lesson is never given a third time.
    """
    kind = answer_kind(answer)
    if line_wrong or kind == "seen_and_weighed":
        choice = "play_out_the_line"
    elif kind == "intention":
        choice = "decision_talk"
    elif knows_but_not_applying(knows, game_missed):
        choice = "own_game_positions"
    elif not knows and int(wrong_answers or 0) >= STEP_BACK_AFTER_WRONG:
        choice = "play_out_the_line"
    else:
        choice = "explain_idea"
    ladder = ("explain_idea", "own_game_positions", "training_game")
    while list(methods_given).count(choice) >= SAME_METHOD_LIMIT:
        if choice in ladder and ladder.index(choice) < len(ladder) - 1:
            choice = ladder[ladder.index(choice) + 1]
        elif choice != "training_game":
            choice = "training_game"
        else:
            break
    return choice


# --------------------------------------------------------------------------
# What Home talks about next
# --------------------------------------------------------------------------
def choose_next(*, now: datetime,
                topics: Sequence[Mapping[str, Any]],
                verdicts: Mapping[str, Mapping[str, Any]],
                new_games: int,
                objective_key: Optional[str] = None,
                moments: Sequence[Mapping[str, Any]] = (),
                good_decisions: Sequence[Mapping[str, Any]] = (),
                analysed_games: Optional[int] = None,
                look_back_due: Optional[Iterable[str]] = None) -> Dict[str, Any]:
    """The rules of scope §3, in order. Pure.

    `verdicts`: the watchlist check per watched topic, over games new since its
    last check. `moments`: progress_two moments from the new analysed games
    (any game, not only the newest), each with game_id, ply and pattern, and
    the misses carried over from games analysed in the last MISS_CARRY_DAYS
    that no visit selected or discussed (next_conversation filters them).
    Rules 2-5 read them even with no new game.
    `good_decisions`: engine-checked good moves from the new games.
    `analysed_games`: how many analysed games the student has (None = enough).
    `look_back_due`: lesson topics the curriculum says are due for a look back.
    A lesson topic is never looked back at from here unless it is in this set:
    the curriculum owns that schedule, and no second one is kept here.

    Returns {"pick", "topic_key", "moment", "also", "reason"}. "teach_new"
    with no moment means: nothing new to discuss, offer today's NEW or LOOK
    BACK lesson. Nothing is invented to fill the gap.
    """
    by_key = {d.get("topic_key"): d for d in topics or []}
    talked = discussed_moves(topics)
    closed = {k for k, d in by_key.items()
              if state_of(d.get("events") or []) in ("dismissed",)}

    def fresh(m: Mapping[str, Any]) -> bool:
        return (str(m.get("game_id")), _int_or_str(m.get("ply"))) not in talked

    def out(pick: str, key: Optional[str], moment=None, also=None, **reason) -> Dict[str, Any]:
        return {"pick": pick, "topic_key": key, "moment": moment, "also": also, "reason": reason}

    live = [m for m in moments or [] if fresh(m)]
    if new_games > 0:
        # 1. Follow-up with new evidence. Good news first (master §34, §48);
        # the objective's topic first among equals.
        watched = [k for k in verdicts if on_watchlist(by_key.get(k))]
        watched.sort(key=lambda k: (not same_topic(k, objective_key), k))
        for key in watched:
            v = verdicts[key]
            if v.get("latest_applied") and fresh(v["latest_applied"]):
                if v.get("latest_missed") and fresh(v["latest_missed"]):
                    also, also_topic = v["latest_missed"], key
                elif live:
                    # No miss of its own (S11 journey, D4: 28 of 28 threats
                    # answered): the good news is said, then a real miss from
                    # the new games, so the visit is not a talk with no move.
                    also, also_topic = live[0], moment_topic(live[0])
                else:
                    also, also_topic = None, None
                return out("follow_up_applied", key, v["latest_applied"], also,
                           verdict=v.get("verdict"), chances=v.get("chances"),
                           handled=v.get("handled"), missed=v.get("missed"), also_topic=also_topic)
        for key in watched:
            v = verdicts[key]
            if v.get("latest_missed") and fresh(v["latest_missed"]):
                return out("follow_up_repeated", key, v["latest_missed"],
                           verdict=v.get("verdict"), chances=v.get("chances"),
                           handled=v.get("handled"), missed=v.get("missed"))

    def from_moments() -> Optional[Dict[str, Any]]:
        """Rules 2-5, over the new games' moments and the misses carried over
        from recent games that no visit spoke about."""
        # 2. The active objective's moment, from whichever game has it.
        if objective_key:
            for m in live:
                if same_topic(m.get("pattern"), objective_key):
                    return out("objective_moment", objective_key, m)
        # 3. A new concern: the same pattern in several of the games, not
        # already watched and not dismissed by the student.
        games_by_pattern: Dict[str, set] = {}
        for m in live:
            p = counted_topic(m.get("pattern"))
            if p:
                games_by_pattern.setdefault(p, set()).add(str(m.get("game_id")))
        for m in live:
            p = counted_topic(m.get("pattern"))
            enough_history = analysed_games is None or analysed_games >= NEW_CONCERN_MIN_HISTORY
            if (p and enough_history and len(games_by_pattern.get(p, ())) >= NEW_CONCERN_MIN_GAMES
                    and not on_watchlist(by_key.get(p)) and p not in closed):
                return out("new_concern", p, m, games=len(games_by_pattern[p]))
        # 4. A good decision: the praise talk is about this move. `also` is the
        # most instructive mistake of the new games, kept for a page that can
        # only hold a talk about a mistake.
        for g in good_decisions or []:
            if fresh(g):
                return out("good_decision", g.get("topic_key"), g, live[0] if live else None)
        # 5. A moment worth teaching, even when it is the only one: one slip is
        # not a weakness, but it is a lesson (Mohit, 10 Dec). Moments arrive most
        # instructive first.
        if live:
            m = live[0]
            p = moment_topic(m)
            if p:
                return out("teaching_moment", p, m)
        return None

    # With new games, 2-5 come before an unfinished talk. With none, the talk
    # the student saw and did not answer is carried on first, then a miss
    # from a recent game that no visit spoke about (S11 journey, D5).
    if new_games > 0:
        found = from_moments()
        if found:
            return found
    # 6. A talk shown and not answered, not postponed, recent.
    for key, doc in by_key.items():
        events = doc.get("events") or []
        shown = _last(events, ("presented",))
        if (not shown or (shown.get("ref") or {}).get("kind") != "game_move"
                or key in closed):
            continue
        after = [e for e in events if _when(e.get("at")) and _when(shown.get("at"))
                 and _when(e.get("at")) >= _when(shown.get("at"))]
        if any(e.get("type") in ("responded", "postponed", "skipped", "dismissed") for e in after):
            continue
        if now - (_when(shown.get("at")) or now) <= timedelta(days=UNFINISHED_DAYS):
            gid, _, ply = str(shown["ref"].get("id") or "").rpartition(":")
            return out("unfinished", key, {"game_id": gid, "ply": _int_or_str(ply)})
    if new_games <= 0:
        found = from_moments()
        if found:
            return found
    # 7. Practice assigned and not done, offered at most every few days.
    for key, doc in by_key.items():
        events = doc.get("events") or []
        assigned = _last(events, ("practice_assigned",))
        if not assigned or key in closed:
            continue
        at = _when(assigned.get("at")) or now
        if any(e.get("type") == "practice_completed" and (_when(e.get("at")) or at) >= at for e in events):
            continue
        # Just offered in the talk itself: give it time before reminding.
        if now - at < timedelta(days=PRACTICE_NUDGE_DAYS):
            continue
        nudged = [e for e in events if e.get("type") == "selected" and e.get("pick") == "practice_waiting"
                  and now - (_when(e.get("at")) or now) < timedelta(days=PRACTICE_NUDGE_DAYS)]
        if not nudged:
            return out("practice_waiting", key, None, ref=assigned.get("ref"))
    # 8. LOOK BACK on a watched topic, else something new to learn.
    due = set(look_back_due or ())
    watched_now = sorted(k for k, d in by_key.items() if on_watchlist(d)
                         and (not str(k).startswith("lesson:") or k in due))
    if watched_now:
        return out("look_back", watched_now[0])
    return out("teach_new", None)


# --------------------------------------------------------------------------
# Reading and writing
# --------------------------------------------------------------------------
async def ensure_indexes(db) -> None:
    await db[COLLECTION].create_index([("user_id", 1), ("topic_key", 1)], unique=True)
    await db[COLLECTION].create_index([("user_id", 1), ("updated_at", -1)])
    # Step 9C: which suspected objective an answered item is a checking item of.
    await db[COLLECTION].create_index([("user_id", 1), ("objective_plan.investigate_ids", 1)])


async def read_topics(db, user_id: str) -> List[Dict[str, Any]]:
    return await db[COLLECTION].find({"user_id": user_id}, {"_id": 0}).to_list(length=200)


async def record(db, user_id: str, topic_key: str, event_type: str, surface: str, *,
                 now: Optional[datetime] = None, **fields: Any) -> Optional[Dict[str, Any]]:
    """Append one event to the topic, creating the topic on first use.

    advice_given also starts the watch (and writes `monitoring`) when the
    topic is not already watched: from then on, new games are checked.
    Returns the event written, or None when the topic key is not valid.
    """
    if not user_id or not valid_topic(topic_key):
        return None
    now = now or datetime.now(timezone.utc)
    ev = make_event(event_type, now, surface, **fields)
    events = [ev]
    sets: Dict[str, Any] = {"updated_at": now}
    concepts = ev.pop("concepts", None)
    doc = await db[COLLECTION].find_one({"user_id": user_id, "topic_key": topic_key},
                                        {"_id": 0, "watch": 1, "events": {"$slice": -50}})
    if event_type in ("advice_given", "shown_independently", "applied_in_game") and not (doc or {}).get("watch"):
        events.append(make_event("monitoring", now, surface))
        sets["watch"] = {"since": now, "last_checked_game_at": None}
    if event_type == "reopened" and doc and doc.get("watch"):
        sets["watch.since"] = now
    new_state = state_of(list((doc or {}).get("events") or []) + events)
    if new_state:
        sets["state"] = new_state
    update: Dict[str, Any] = {
        "$push": {"events": {"$each": events, "$slice": -EVENTS_KEPT}},
        "$set": sets,
        "$setOnInsert": {"user_id": user_id, "topic_key": topic_key, "created_at": now},
    }
    link = ev.get("ref")
    add: Dict[str, Any] = {}
    if link and link.get("kind") != "game_move":
        # {kind, id} only, so the same record linked by two events is one link.
        add["links"] = {"kind": link["kind"], "id": link["id"]}
    if concepts:
        add["concepts"] = {"$each": concepts}
    if add:
        update["$addToSet"] = add
    query = {"user_id": user_id, "topic_key": topic_key}
    try:
        await db[COLLECTION].update_one(query, update, upsert=True)
    except Exception as exc:                                   # noqa: BLE001
        # Two first writes at once: the unique index lets one insert and the
        # other fail. The document exists now, so the retry is a plain update.
        if not _is_duplicate_key(exc):
            raise
        await db[COLLECTION].update_one(query, update, upsert=True)
    return ev


def _is_duplicate_key(exc: Exception) -> bool:
    try:
        from pymongo.errors import DuplicateKeyError
    except ImportError:                                        # pragma: no cover
        return False
    return isinstance(exc, DuplicateKeyError)


async def record_once(db, user_id: str, topic_key: str, event_type: str, surface: str, *,
                      ref: Optional[Mapping[str, Any]] = None, now: Optional[datetime] = None,
                      help_is_new: bool = False, result_is_new: bool = False,
                      **fields: Any) -> Optional[Dict[str, Any]]:
    """`record`, unless this topic already holds this event for this same
    pointer: reloading a page must not present, discuss or advise twice.
    help_is_new: the same pointer answered with other `help` is a new event, so
    a second try after more help is kept and a reload still is not (Watch,
    Step 6b). Off by default: other surfaces keep one event per pointer.
    result_is_new: an `answer` that differs from the LATEST one kept for this
    pointer is a new event, whatever the day (R148 gate run 3: a right D4 retry
    of a position answered wrong on D3 was dropped, so the plan still said it
    "got away"; a wrong-then-right retry the same day is the common case). The
    same answer again is still dropped, so a reload never writes twice."""
    if not valid_topic(topic_key):
        return None
    if ref is not None:
        doc = await db[COLLECTION].find_one(
            {"user_id": user_id, "topic_key": topic_key},
            {"_id": 0, "events": {"$slice": -100}})
        same = [ev for ev in (doc or {}).get("events") or []
                if ev.get("type") == event_type and (ev.get("ref") or {}).get("kind") == ref.get("kind")
                and (ev.get("ref") or {}).get("id") == str(ref.get("id"))]
        if result_is_new and same:
            latest = max(same, key=lambda e: _utc(e.get("at")) or datetime.min.replace(tzinfo=timezone.utc))
            if latest.get("answer") == fields.get("answer"):
                return None
        elif any(not help_is_new or ev.get("help") == fields.get("help") for ev in same):
            return None
    return await record(db, user_id, topic_key, event_type, surface, now=now, ref=ref, **fields)


def _utc(value: Any) -> Optional[datetime]:
    if not isinstance(value, datetime):
        return None
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


# --------------------------------------------------------------------------
# Home 2 hooks: called by routes/home_two.py after the page has its answer.
# They never raise: not remembering is not a reason to stop talking.
# --------------------------------------------------------------------------
_HOME = "home_2"
# The pages that hold this talk. Events carry the page the student was on; the
# reflection's id keeps "home_2", the store's key for the answer.
# home_chat: the move question in Home 1's "Ask your coach" box
# (ASK_YOUR_COACH_HOME1_scope.md, point 5).
HOME_CHAT = "home_chat"
HOME_SURFACES = ("home_2", "home_3", "my_coach", HOME_CHAT)


def home_surface(surface: Any) -> str:
    return surface if surface in HOME_SURFACES else _HOME

# Any tapped answer's code (plan, missed, aim_take, missed_threat, saw, ...);
# its meaning for the coach is answer_kind's. Typed words are never kept here.
_ANSWER_CODE = re.compile(r"^[a-z_]{1,30}$")
_HOME_TEACH_TURN = "s1r"     # home_two_student._then_a_game: the habit is said
_HOME_PLAY_TURN = "s1p"      # "Shall we put it to work?" with the lesson's game
_HOME_BOARD, _HOME_BOARD_ASK = "s1b", "s1bq"
_HOME_SHOW, _HOME_SHOW_ASK = "s1v", "s1vq"   # his idea, played on the board


def home_move_of(conversation_id: Any) -> Optional[Tuple[str, Any]]:
    """(game_id, ply) of a Home 2 talk about the student's own game. The id is
    "mine:<game_id>:<ply>[:<day>]" (home_two_student.conversation_id)."""
    bits = str(conversation_id or "").split(":")
    if len(bits) < 3 or bits[0] != "mine" or not bits[1]:
        return None
    return bits[1], _int_or_str(bits[2])


async def topic_for_move(db, user_id: str, game_id: str, ply: Any) -> Optional[str]:
    """The topic this move is being talked about under: the one that selected
    it, else the moment's own pattern (until Home 2 calls the read, the talk
    picks its moment itself)."""
    ref_id = f"{game_id}:{ply}"
    docs = await db[COLLECTION].find(
        {"user_id": user_id, "events": {"$elemMatch": {"type": "selected", "ref.id": ref_id}}},
        {"_id": 0, "topic_key": 1, "events": 1}).to_list(None)

    def only_as_also(d: Mapping[str, Any]) -> bool:
        # A follow-up that went well selects the miss beside it (`also`),
        # which is another topic's move: that topic selected it too.
        return all(e.get("pick") == "follow_up_applied" for e in d.get("events") or []
                   if e.get("type") == "selected" and (e.get("ref") or {}).get("id") == ref_id)
    doc = next((d for d in docs if not only_as_also(d)), docs[0] if docs else None)
    if doc and doc.get("topic_key"):
        return str(doc["topic_key"])
    from services import progress_two

    # Home's talk reads games with the coach too (coordinator, 14 Dec).
    for one in await progress_two.read_moments(db, user_id, most=3, order="age",
                                               with_coach_games=True):
        if str(one.get("game_id")) == str(game_id) and str(one.get("ply")) == str(ply):
            key = moment_topic(one)
            return key if valid_topic(key) else None
    return None


async def _ensure_discovered(db, user_id: str, topic_key: str, surface: str,
                             now: datetime, ref: Optional[Mapping[str, Any]] = None) -> None:
    doc = await db[COLLECTION].find_one({"user_id": user_id, "topic_key": topic_key},
                                        {"_id": 0, "topic_key": 1})
    if not doc:
        await record(db, user_id, topic_key, "discovered", surface, now=now, ref=ref)


async def home_presented(db, user_id: str, conversation: Optional[Mapping[str, Any]],
                         now: Optional[datetime] = None, surface: str = _HOME) -> None:
    surface = home_surface(surface)
    try:
        move = home_move_of((conversation or {}).get("id"))
        if not move:
            return
        topic = await topic_for_move(db, user_id, *move)
        if not topic:
            return
        now = now or datetime.now(timezone.utc)
        ref = move_ref(*move)
        await _ensure_discovered(db, user_id, topic, surface, now, ref)
        await record_once(db, user_id, topic, "presented", surface, ref=ref, now=now)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("coaching_relationship: presented not kept (%s)", str(exc)[:160])


async def home_answered(db, user_id: str, payload: Mapping[str, Any],
                        turns: Sequence[Mapping[str, Any]],
                        now: Optional[datetime] = None, surface: str = _HOME) -> Optional[str]:
    """What the answer endpoint actually did, as events, and the teaching
    method his explanation changed (None when it changed nothing), so the
    reply can tell him (home_two_student.with_method_line):
      responded           always, pointing at the reflection_sessions row
      discussed           the coach replied
      advice_given        the reply said the habit (turn s1r)
      practice_assigned   the reply offered the lesson's game (turn s1p)
    """
    surface = home_surface(surface)
    try:
        cid = payload.get("conversation_id")
        move = home_move_of(cid)
        if not move or not turns:
            return
        topic = await topic_for_move(db, user_id, *move)
        if not topic:
            return
        now = now or datetime.now(timezone.utc)
        turn_id = str(payload.get("turn_id") or "")
        if turn_id == _HOME_BOARD:
            turn_id = _HOME_BOARD_ASK
        if turn_id == _HOME_SHOW:
            turn_id = _HOME_SHOW_ASK
        choice = str(payload.get("choice") or "")
        typed = bool(str(payload.get("said") or "").strip())
        if typed:
            # His own words, as the board read them (home_two_student.read_said
            # puts the code on his turn): "I was setting up mate on f2" is an
            # intention, "I did not see it" is not seeing, so his typed answer
            # steers the next talk the way a tapped one does (section 18).
            choice = next((str(t.get("read") or "") for t in turns
                           if t.get("kind") == "student" and t.get("read")), "")
            typed = False
        await _ensure_discovered(db, user_id, topic, surface, now, move_ref(*move))
        # The same id home_two_student._remember keys the answer by.
        await record(db, user_id, topic, "responded", surface, now=now,
                     ref={"kind": "reflection", "id": f"{_HOME}_{cid}_{turn_id}_{user_id}"},
                     answer=choice if (_ANSWER_CODE.match(choice) and not typed) else None)
        ref = move_ref(*move)
        await record_once(db, user_id, topic, "discussed", surface, ref=ref, now=now)
        ids = {str(t.get("id")) for t in turns}
        if _HOME_TEACH_TURN in ids:
            await record_once(db, user_id, topic, "advice_given", surface, ref=ref, now=now)
        play = next((t for t in turns if str(t.get("id")) == _HOME_PLAY_TURN), None)
        if play:
            href = next((str(c.get("href") or "") for c in play.get("choices") or []
                         if c.get("id") == "play"), "")
            lesson = href.split("lesson=", 1)[1].split("&", 1)[0] if "lesson=" in href else ""
            await record_once(db, user_id, topic, "practice_assigned", surface, now=now,
                              ref={"kind": "lesson", "id": lesson or topic})
        # His explanation may change what the coach thinks the gap is ("I saw
        # it but had 40 seconds"): 9C phase 2, objective_reading. Never raises.
        from services.objective_reading import EXPLAIN_CODES, llm_explanation_code, read_explanation

        reading = await read_explanation(db, user_id, topic, move[0], move[1], answer=choice,
                                         said=str(payload.get("said") or ""), now=now,
                                         classify=llm_explanation_code)
        if (reading or {}).get("code") in EXPLAIN_CODES:
            # The reading, not his words, on the row the talk already wrote
            # (home_two_student._remember), so the next chat or talk can say
            # "last time you told me ..." (student_briefing.explanation_reading).
            changed = next((str(m.get("method")) for m in reading.get("method_changed") or []
                            if m.get("method")), None)
            fields: Dict[str, Any] = {"coaching.explanation": {
                "code": reading["code"], "clock_record": reading.get("clock_record")}}
            if changed:
                # The reply said so (routes/home_two.py); a reload says it again
                # (home_two_student.with_method_line reads it off the payload).
                fields["payload.method_changed"] = changed
            await db.reflection_sessions.update_one(
                {"reflection_id": f"{_HOME}_{cid}_{turn_id}_{user_id}"}, {"$set": fields})
            return changed
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("coaching_relationship: answer not kept (%s)", str(exc)[:160])
    return None


# --------------------------------------------------------------------------
# The diagnostic: a new student's first answers (routes/diagnostic.py)
# --------------------------------------------------------------------------
# Which topic a diagnostic concept's answer is evidence for. The tactic
# concepts are curriculum lessons, so the diagnostic and the daily puzzles
# speak about one idea; piece_safety and threat_response test the very thing
# the game topic counts (destination_safety_exact, responded_to_threat).
# calculation, opening, endgame and winning_technique have no topic and no
# chance in games: nothing is written for them (coordinator, 14 Dec).
_DIAGNOSTIC_TOPIC = {
    "fork": "lesson:theme:fork",
    "pin": "lesson:theme:pin",
    "skewer": "lesson:theme:skewer",
    "discovered_attack": "lesson:theme:discovered_attack",
    "piece_safety": "piece_safety",
    "threat_response": "opponent_threats",
}
# mate_patterns covers several lessons: the puzzle's own mate theme says which.
# A named pattern first, then the mate's length. The pool draws mate_patterns
# from mateIn1 and backRankMate (scripts/build_diagnostic_pool.py).
_DIAGNOSTIC_MATE_THEMES = (
    ("backRankMate", "lesson:theme:back_rank_mate"),
    ("smotheredMate", "lesson:theme:smothered_mate"),
    ("mateIn1", "lesson:theme:mate_in_one"),
    ("mateIn2", "lesson:theme:mate_in_two"),
)
_DIAGNOSTIC_SURFACE = "diagnostic"


def diagnostic_topic(concept: Any, themes: Optional[Sequence[str]] = None) -> Optional[str]:
    if concept == "mate_patterns":
        have = set(themes or ())
        return next((topic for theme, topic in _DIAGNOSTIC_MATE_THEMES if theme in have), None)
    return _DIAGNOSTIC_TOPIC.get(str(concept or ""))


def diagnostic_correct(verdict: Any) -> Optional[bool]:
    """A diagnostic answer is right only when graded UNDERSTOOD. PARTIAL is a
    playable move that is not the idea; UNGRADED is our gap, not his answer."""
    if verdict == "UNDERSTOOD":
        return True
    if verdict in ("PARTIAL", "MISSING"):
        return False
    return None


async def diagnostic_answered(db, user_id: str, session: Mapping[str, Any],
                              attempt: Mapping[str, Any],
                              themes: Optional[Sequence[str]] = None) -> List[str]:
    """Write the learning steps one finished diagnostic answer proves, by the
    curriculum's own rule (curriculum_map.learning_steps). The puzzle is
    headed with the idea it tests (DiagnosticPuzzles.jsx, concept_label), so
    every answer is with help: it never makes an idea known (Step 6). `session` is the session as it was BEFORE this answer
    was pushed; `attempt` is the attempt just stored. Never raises; returns the
    steps written."""
    try:
        from services.curriculum_map import learning_steps

        topic = diagnostic_topic(attempt.get("concept"), themes)
        correct = diagnostic_correct(attempt.get("verdict"))
        at = _when(attempt.get("attempted_at"))
        if not topic or correct is None or at is None:
            return []
        earlier_rows = [a for a in session.get("attempts") or []
                        if diagnostic_correct(a.get("verdict")) is not None]
        mate_ids = [a.get("puzzle_id") for a in earlier_rows if a.get("concept") == "mate_patterns"]
        mate_themes: Dict[str, Sequence[str]] = {}
        if mate_ids:
            async for p in db.diagnostic_pool.find({"puzzle_id": {"$in": mate_ids}},
                                                   {"_id": 0, "puzzle_id": 1, "themes": 1}):
                mate_themes[p["puzzle_id"]] = p.get("themes") or []
        earlier = [{"puzzle_id": a.get("puzzle_id"), "correct": diagnostic_correct(a.get("verdict")),
                    "at": _when(a.get("attempted_at"))}
                   for a in earlier_rows
                   if diagnostic_topic(a.get("concept"), mate_themes.get(a.get("puzzle_id"))) == topic
                   and _when(a.get("attempted_at"))]
        steps = learning_steps(earlier, attempt.get("puzzle_id"), correct, at, assisted=True)
        if "introduced" in steps:
            # Introduced once per topic, whoever introduced it first.
            doc = await db[COLLECTION].find_one({"user_id": user_id, "topic_key": topic},
                                                {"_id": 0, "events.type": 1})
            if any(e.get("type") in LEARNING_EVENTS for e in (doc or {}).get("events") or []):
                steps = [s for s in steps if s != "introduced"]
        number = len(session.get("attempts") or []) + 1
        ref = {"kind": "diagnostic_attempt", "id": f"{session.get('started_at') or 'session'}#{number}"}
        code = "right_with_help" if correct else "wrong"
        for step in steps:
            await record_once(db, user_id, topic, step, _DIAGNOSTIC_SURFACE, ref=ref, now=at,
                              answer=code, assisted=True if correct else None)
        return steps
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("coaching_relationship: diagnostic answer not kept (%s)", str(exc)[:160])
        return []


# --------------------------------------------------------------------------
# Play with Coach: the practice game Home offered
# --------------------------------------------------------------------------
# A resigned game counts as practice done only after this many plies: a game
# left at move three was not played (47% of coach games end before move 5,
# memory note 12-08). STARTING PICK, to be tuned.
PRACTICE_MIN_PLIES_IF_RESIGNED = 20


async def _topic_for_lesson(db, user_id: str, lesson_key: str) -> Optional[str]:
    doc = await db[COLLECTION].find_one(
        {"user_id": user_id, "links": {"kind": "lesson", "id": lesson_key}},
        {"_id": 0, "topic_key": 1})
    return str(doc["topic_key"]) if doc and doc.get("topic_key") else None


async def pwc_started(db, user_id: str, lesson_key: Any, session_id: Any) -> None:
    """Called at the end of POST /coach/play/start. Writes practice_started
    only when the game carries a lesson this student was given; a game
    started from anywhere else is not practice for a topic. Never raises."""
    try:
        key = str(lesson_key or "").strip()
        if not key or not session_id or len(key) > 120:
            return
        topic = await _topic_for_lesson(db, user_id, key)
        if topic:
            await record_once(db, user_id, topic, "practice_started", "pwc",
                              ref={"kind": "pwc_session", "id": str(session_id)})
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("coaching_relationship: practice start not kept (%s)", str(exc)[:160])


def game_really_finished(session: Mapping[str, Any]) -> bool:
    """A board finish (apply_game_over_to_update stamps status "completed"
    with a result), or a resignation after a real game. Abandoned never."""
    status = str(session.get("status") or "").lower()
    if status == "completed" and session.get("result"):
        return True
    if status == "resigned":
        return len(session.get("move_history") or []) >= PRACTICE_MIN_PLIES_IF_RESIGNED
    return False


# --------------------------------------------------------------------------
# Trap school hooks: called by routes/home.py. They never raise -- not
# remembering a trap is not a reason to refuse to show it.
# --------------------------------------------------------------------------
TRAP_SURFACE = "trap_school"


def trap_lesson_key(slug: Any) -> str:
    """How a trap names itself to the lesson ladder."""
    return f"trap:{str(slug or '').strip().lower()}"


def trap_topic(slug: Any) -> Optional[str]:
    """The topic one trap is remembered under, or None for a slug we will not
    store. A trap is a LESSON here rather than a kind of its own: it is linked
    with ref kind "lesson", so `_topic_for_lesson` finds this same topic when
    the student takes the trap to the board from its page, and the trap joins
    the ladder every other lesson is already on instead of starting an eighth
    store beside it."""
    key = f"lesson:{trap_lesson_key(slug)}"
    return key if str(slug or "").strip() and valid_topic(key) else None


async def trap_opened(db, user_id: str, slug: Any, now: Optional[datetime] = None) -> None:
    """He opened this trap's page, so the idea has been introduced. Written
    once per trap: re-reading a page does not teach it again."""
    topic = trap_topic(slug)
    if not topic:
        return
    try:
        await record_once(db, user_id, topic, "introduced", TRAP_SURFACE,
                          ref={"kind": "lesson", "id": trap_lesson_key(slug)}, now=now)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("coaching_relationship: trap open not kept (%s)", str(exc)[:160])


async def trap_finished(db, user_id: str, slug: Any, now: Optional[datetime] = None) -> None:
    """He stepped to the end of the trap's line.

    practised_with_help, never shown_independently: the page walks him through
    the line move by move with each move's explanation beside it, so finishing
    it shows he read it and not that he can find it himself. `proves_knowing`
    would otherwise read a page-turn as proof he knows the idea alone.
    Once per trap: reaching the end of a line that never changes a second time
    is not new evidence.
    """
    topic = trap_topic(slug)
    if not topic:
        return
    try:
        await record_once(db, user_id, topic, "practised_with_help", TRAP_SURFACE,
                          ref={"kind": "lesson", "id": trap_lesson_key(slug)}, now=now)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("coaching_relationship: trap finish not kept (%s)", str(exc)[:160])


async def pwc_completions(db, user_id: str, topics: Sequence[Mapping[str, Any]],
                          now: datetime) -> bool:
    """practice_completed for every started practice game that has since
    really finished. Read from the session itself, so nothing in the move
    path writes here and an abandoned game can never fire it."""
    changed = False
    for doc in topics:
        events = doc.get("events") or []
        done = {(e.get("ref") or {}).get("id") for e in events if e.get("type") == "practice_completed"}
        for ev in events:
            ref = ev.get("ref") or {}
            if ev.get("type") != "practice_started" or ref.get("kind") != "pwc_session" \
                    or ref.get("id") in done:
                continue
            session = await db.coach_sessions.find_one(
                {"session_id": ref["id"], "user_id": user_id},
                {"_id": 0, "status": 1, "result": 1, "move_history": 1})
            if session and game_really_finished(session):
                await record_once(db, user_id, str(doc["topic_key"]), "practice_completed", "pwc",
                                  ref={"kind": "pwc_session", "id": ref["id"]}, now=now)
                changed = True
    return changed


# --------------------------------------------------------------------------
# The read: what to talk about next, and why
# --------------------------------------------------------------------------
# `opening`: without_variants reads the pgn or the opening label ("Racing
# Kings - None"); with neither read, it let every game through.
_GAME_FIELDS = {"_id": 0, "game_id": 1, "platform": 1, "rated": 1, "user_color": 1,
                "played_at_utc": 1, "played_at": 1, "analyzed_at": 1, "variant": 1, "opening": 1,
                "coach_session_id": 1, "coach_helped": 1, "pic_evidence.evidence_mode": 1,
                # the clock chance (time_management) reads the PGN's %clk stamps
                "pgn": 1, "result": 1, "termination": 1, "time_control": 1}
_CHANCE_FIELDS = {"_id": 0, "game_id": 1, "ply": 1, "move_number": 1, "color": 1,
                  "fen_before": 1, "move_san": 1, "move_uci": 1,
                  "responded_to_threat": 1, "ignored_opponent_threat": 1,
                  "destination_safety_exact.eligible": 1, "destination_safety_exact.outcome": 1,
                  "tactic_opportunity": 1,
                  # what a skipped tactic cost: the engine grade, its loss,
                  # and (for a skipped mate) the next move's mate score
                  "execution_quality": 1, "cp_loss": 1, "eval_before": 1}


async def _recent_games_and_rows(db, user_id: str) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    """His last WATCH_GAMES analysed standard games, newest first, and their
    chance rows: what the watch judges."""
    from services.player_coach_file import dedupe_games
    from services.standard_chess import without_variants

    found = await db.games.find({"user_id": user_id, "is_analyzed": True}, _GAME_FIELDS) \
        .sort("analyzed_at", -1).limit(WATCH_GAMES + 8).to_list(None)
    games = list(dedupe_games(without_variants(found)))[:WATCH_GAMES]
    ids = [g["game_id"] for g in games]
    rows = await db.move_observations.find(
        {"user_id": user_id, "game_id": {"$in": ids}}, _CHANCE_FIELDS).to_list(None) if ids else []
    return games, rows


def last_selection(topics: Sequence[Mapping[str, Any]]) -> Tuple[Optional[str], Optional[Mapping[str, Any]]]:
    """(topic_key, event) of the newest `selected` event across topics."""
    best: Tuple[Optional[str], Optional[Mapping[str, Any]]] = (None, None)
    for d in topics:
        for e in d.get("events") or []:
            if e.get("type") == "selected" and _when(e.get("at")) and \
                    (best[1] is None or _when(e["at"]) > _when(best[1]["at"])):
                best = (str(d.get("topic_key")), e)
    return best


def same_visit(selected: Optional[Mapping[str, Any]], new_games: int, now: datetime) -> bool:
    """A reload, not a new visit: no game analysed since the last pick, and
    within VISIT_HOURS of it."""
    at = _when((selected or {}).get("at"))
    return bool(at) and new_games == 0 and now - at < timedelta(hours=VISIT_HOURS)


def _clock_habit(key: str, doc: Optional[Mapping[str, Any]]) -> Optional[str]:
    """The clock habit the coach gave, for the time_management topic only."""
    if counted_topic(key) != "time_management":
        return None
    from services import clock_note
    return clock_note.habit_of_topic(doc)


def split_for_watch(games: Sequence[Mapping[str, Any]], watch: Mapping[str, Any]
                    ) -> Tuple[List[Mapping[str, Any]], List[Mapping[str, Any]], List[Mapping[str, Any]]]:
    """(before the advice, since the advice, since and not yet checked)."""
    since_at = _when(watch.get("since"))
    checked = _when(watch.get("last_checked_game_at"))
    before, since, unchecked = [], [], []
    for g in games:
        played = _when(g.get("played_at_utc") or g.get("played_at"))
        if not since_at or not played or played <= since_at:
            before.append(g)
            continue
        since.append(g)
        if not checked or (_when(g.get("analyzed_at")) or played) > checked:
            unchecked.append(g)
    return before, since, unchecked


async def watch_check(db, user_id: str, topics: Sequence[Mapping[str, Any]],
                      games: Sequence[Mapping[str, Any]], rows: Sequence[Mapping[str, Any]],
                      now: datetime, write: bool = True) -> Dict[str, Dict[str, Any]]:
    """Check every watched topic against games it has not seen yet, write
    what the games showed (unless `write` is False), and return the verdicts
    with new evidence."""
    out: Dict[str, Dict[str, Any]] = {}
    for doc in topics:
        key = str(doc.get("topic_key") or "")
        if not on_watchlist(doc) or not chance_field_exists(key):
            continue
        before, since, unchecked = split_for_watch(games, doc.get("watch") or {})
        if not unchecked:
            continue
        habit = _clock_habit(key, doc)
        verdict = judge(chances(key, since, rows, habit), chances(key, before, rows, habit))
        out[key] = verdict
        if not write:
            continue
        state = state_of(doc.get("events") or [])
        ids = [str(g.get("game_id")) for g in unchecked]
        fresh = [c for c in chances(key, unchecked, rows, habit) if c["independent"]]
        counts = {k: verdict[k] for k in ("chances", "handled", "missed", "games")}
        counts.update({"new_chances": len(fresh),
                       "new_handled": sum(1 for c in fresh if c["outcome"] == "handled"),
                       "new_missed": sum(1 for c in fresh if c["outcome"] == "missed")})
        for event_type in events_for_verdict(verdict, state):
            await record(db, user_id, key, event_type, "watch", now=now, games=ids, counts=counts)
        # A suspected objective about noticing or applying is moved by games,
        # never by puzzles (Step 9C). Never raises.
        from services.coaching_objective import games_voted
        await games_voted(db, user_id, key, verdict, now)
        await _coach_games_seen(db, user_id, key, unchecked, rows, now)
        newest = max((_when(g.get("analyzed_at")) or _when(g.get("played_at_utc")) or now)
                     for g in unchecked)
        await db[COLLECTION].update_one({"user_id": user_id, "topic_key": key},
                                        {"$set": {"watch.last_checked_game_at": newest}})
    return out


def coach_game_mode(game: Mapping[str, Any]) -> Optional[str]:
    """How a Play with Coach game counts for coach memory, or None for any
    other game.

      assisted    coach mode, the coach named its threats (`coach_helped`),
                  or no evidence mode at all: fails closed, never "knows"
      checkpoint  a Play-mode game the student chose as an unassisted test
                  (pic_evidence.evidence_mode checkpoint_unassisted) where
                  the coach did not name threats
      None        just_play: an ordinary game against the coach, not a test
                  and not practice; nothing is written
    """
    if str(game.get("platform") or "").lower() not in _NOT_INDEPENDENT_PLATFORMS:
        return None
    mode = str(((game.get("pic_evidence") or {}).get("evidence_mode")) or "")
    if game.get("coach_helped") or mode in ("", "practice_assisted"):
        return "assisted"
    if mode == "checkpoint_unassisted":
        return "checkpoint"
    return None


def coach_game_event(mode: Optional[str], found: Sequence[Mapping[str, Any]]) -> Optional[str]:
    """The event one coach game writes for one topic, from its chances.
    Assisted success is never "knows"; an unassisted test shows the idea
    only with IMPROVING_MIN_CHANCES chances, every one kept; a miss in a
    test is information too (checkpoint_checked, coordinator 14 Dec)."""
    if not mode or not found:
        return None
    if mode == "assisted":
        return "practised_with_help"
    missed = sum(1 for c in found if c["outcome"] == "missed")
    return "shown_independently" if len(found) >= IMPROVING_MIN_CHANCES and not missed \
        else "checkpoint_checked"


async def _coach_games_seen(db, user_id: str, key: str, unchecked: Sequence[Mapping[str, Any]],
                            rows: Sequence[Mapping[str, Any]], now: datetime) -> None:
    """What the newly seen Play with Coach games showed on a watched topic.
    These chances never reach the watch's verdict or `this_week` (those are
    independent games only); they are written apart, once per game."""
    for game in unchecked:
        session = game.get("coach_session_id")
        mode = coach_game_mode(game)
        if not session or not mode:
            continue
        found = chances(key, [game], rows)
        event = coach_game_event(mode, found)
        if not event:
            continue
        counts = {"chances": len(found),
                  "handled": sum(1 for c in found if c["outcome"] == "handled"),
                  "missed": sum(1 for c in found if c["outcome"] == "missed")}
        await record_once(db, user_id, key, event, "pwc", now=now,
                          ref={"kind": "pwc_session", "id": str(session)},
                          games=[str(game.get("game_id"))], counts=counts, assisted=mode == "assisted")


async def _due_or_none(db, user_id: str, now: datetime, tz_name: Optional[str],
                       topics: Sequence[Mapping[str, Any]]) -> set:
    try:
        return await lesson_look_backs_due(db, user_id, now, tz_name, topics)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("next_conversation: look backs unread (%s)", str(exc)[:160])
        return set()


async def lesson_look_backs_due(db, user_id: str, now: datetime, tz_name: Optional[str],
                                topics: Sequence[Mapping[str, Any]]) -> set:
    """The lesson topics whose look back the curriculum says is due today.

    One indexed read of the day card's own stored set (daily_plans
    .look_backs_due, written by daily_plan.today(); curriculum window,
    14 Dec). A day not made yet means nothing is due here: the curriculum's
    fuller fallback is a heavier read than a Home load should pay, and no
    second schedule is kept in this file. The stored set is not fixed for
    the day: since the living plan (R136), daily_plan.today() picks the
    not-started steps again on every open and re-stores it, so this reads it
    fresh each call and keeps no copy. A lesson already practised today (any
    learning step on its topic) is still left out: a Home load can come
    before the plan's next re-pick, and the check costs nothing."""
    from services import daily_plan as dp

    tz = dp.zone(tz_name)
    day = dp.local_day(now, tz)
    doc = await db[dp.COLLECTION].find_one({"user_id": user_id, "day": day.isoformat()},
                                           {"_id": 0, "look_backs_due": 1})
    stored = (doc or {}).get("look_backs_due")
    due = {str(k) for k in stored if valid_topic(k) and str(k).startswith("lesson:")} \
        if isinstance(stored, list) else set()
    if not due:
        return due
    start, _ = dp.day_bounds_utc(day, tz)
    for d in topics:
        key = d.get("topic_key")
        if key in due and any(e.get("type") in LEARNING_EVENTS and (_when(e.get("at")) or start) >= start
                              for e in d.get("events") or []):
            due.discard(key)
    return due


# Picks that teach a game topic, so they carry a method. A good decision or
# an applied habit is praise, not teaching.
_METHOD_PICKS = ("follow_up_repeated", "new_concern", "teaching_moment", "objective_moment")


def _method_for(key: Any, topics: Sequence[Mapping[str, Any]], game_missed: int) -> str:
    """The next method, from the one learning state the day card shares
    (answer_memory.idea_state): he knows the idea when it is done alone or
    used in games; a slip is taught again; struggling steps back."""
    from services import answer_memory as am

    doc = next((d for d in topics or [] if d.get("topic_key") == key), None)
    events = (doc or {}).get("events") or []
    answered = _last(events, ("responded",))
    learned = am.idea_state(str(key or ""), topics)
    state = learned["state"]
    return next_method(
        answer=(answered or {}).get("answer"),
        knows=state in (am.SOLID_ALONE, am.USED_IN_GAMES),
        practice_missed=sum(1 for e in events if e.get("type") == "practised_with_help"),
        game_missed=int(game_missed or 0),
        line_wrong=False,
        methods_given=[str(e.get("method")) for e in events
                       if e.get("type") == "selected" and e.get("method")],
        wrong_answers=(learned["evidence"]["wrong_positions"] if state == am.STRUGGLING else 0),
    )


def wrong_answers(topic_key: Any, topics: Iterable[Mapping[str, Any]]) -> int:
    """How many different positions he answered wrong on this topic's idea:
    the topic and the lessons that teach it (as knows_idea reads), one per
    position whatever the number of events one answer wrote."""
    keys = {str(topic_key or "")} | set(lessons_for(topic_key))
    return len({(str((ev.get("ref") or {}).get("kind")), str((ev.get("ref") or {}).get("id")))
                for doc in topics or [] if doc.get("topic_key") in keys
                for ev in doc.get("events") or []
                if ev.get("answer") == "wrong" and (ev.get("ref") or {}).get("id")})


async def next_conversation(db, user_id: str, now: Optional[datetime] = None,
                            write: bool = True, tz_name: Optional[str] = None) -> Dict[str, Any]:
    """GET /api/coach/next-conversation. Facts for the page to put into words;
    never a finished sentence.

    `write=False` reads without writing anything: for an admin viewing a
    student, whose look must not become the student's history.
    `tz_name`: the browser's time zone, so "today" is the day card's today.

    Within one visit (same_visit) the same pick comes back on every reload,
    answered or not, so the page can show the talk with its answers. A later
    visit never asks a discussed move again (choose_next).
    """
    now = now or datetime.now(timezone.utc)
    topics = await read_topics(db, user_id)
    objective_key = None
    try:
        # The week's lead (9C phase 2, item 10: Home 1 is a moved reader). The
        # student's own visit may record a change of lead; an admin's look not.
        from services.coaching_objective import lead_objective
        objective_key = ((await lead_objective(db, user_id, now=now, write=write)) or {}).get("topic_key")
    except Exception as exc:                                   # noqa: BLE001
        logger.debug("next_conversation: objective unread (%s)", exc)

    games, rows = await _recent_games_and_rows(db, user_id)
    ids = [g["game_id"] for g in games]
    pending = await db.analysis_queue.count_documents(
        {"user_id": user_id, "status": {"$in": ["pending", "processing"]}})

    sel_key, sel = last_selection(topics)
    last_visit = _when((sel or {}).get("at"))
    new = [g for g in games if not last_visit
           or (_when(g.get("analyzed_at")) or _when(g.get("played_at_utc")) or now) > last_visit]
    new_ids = {str(g["game_id"]) for g in new}

    finished = await pwc_completions(db, user_id, topics, now) if write else False
    verdicts = await watch_check(db, user_id, topics, games, rows, now, write=write)
    read_first = None
    if write:
        from services.objective_reading import ai_reading_enabled, read_for_visit

        if ai_reading_enabled():
            # His one first reading of history, if it never ran (Mohit, 17 Dec:
            # history informs the first profile; the 7-day rule is for
            # updates), then the coach's reading of games new since his last
            # visit (only games played in the last 7 days). Never raises.
            read_first = await read_for_visit(db, user_id, now, new_ids if new else ())
    if verdicts or finished or (read_first or {}).get("proposed"):
        topics = await read_topics(db, user_id)

    if sel and same_visit(sel, len(new), now) and sel.get("pick") in PICKS:
        ref_id = str((sel.get("ref") or {}).get("id") or "")
        gid, _, ply = ref_id.rpartition(":")
        doc = next((d for d in topics if d.get("topic_key") == sel_key), None)
        # The same move as on the first load, with its board and words: the
        # selection stores only a pointer (no free text rides on an event), so
        # the move is read again (playwithcoach, 16 Dec: a reload returned a
        # bare {game_id, ply} and lost note, reason and fen).
        move = await _move_again(db, user_id, sel["pick"], sel_key, gid, _int_or_str(ply),
                                 games, rows, _clock_habit(sel_key, doc)) if gid else None
        # The selection points at the move the page talks about: for a follow-up
        # that went well it is `also` (the miss) when there was one, as on the
        # first load; a good decision is itself the move (the praise talk).
        if sel["pick"] == "follow_up_applied" and (move or {}).get("outcome") != "handled":
            moment, also = None, move
        else:
            moment, also = move, None
        return _payload(sel["pick"], sel_key, doc, verdicts, moment, also,
                        sel.get("method"), objective_key, ids, new, pending, [], same_visit=True,
                        learning=_learning_of(sel_key, topics, games, rows))

    moments: List[Dict[str, Any]] = []
    good: List[Dict[str, Any]] = []
    # Misses carried over: games analysed in the last MISS_CARRY_DAYS whose
    # misses no visit selected or discussed (the existing events say which).
    carry_from = now - timedelta(days=MISS_CARRY_DAYS)
    carried_ids = {str(g["game_id"]) for g in games if str(g["game_id"]) not in new_ids
                   and (_when(g.get("analyzed_at")) or _when(g.get("played_at_utc")) or carry_from) > carry_from}
    spoken = selected_moves(topics) | discussed_moves(topics)
    if new_ids or carried_ids:
        from services import progress_two
        try:
            # Games with the coach too: the watch already counts them, and a
            # move it picks from one must be a move the talk can show. Moves
            # already spoken about are skipped, so a game's next miss can come.
            moments = [m for m in await progress_two.read_moments(
                db, user_id, most=6, topic=objective_key or "", skip=sorted(spoken, key=str),
                order="topic", with_coach_games=True)
                if str(m.get("game_id")) in new_ids
                or (str(m.get("game_id")) in carried_ids
                    and (str(m.get("game_id")), _int_or_str(m.get("ply"))) not in spoken)]
        except Exception as exc:                               # noqa: BLE001
            logger.warning("next_conversation: moments unread (%s)", str(exc)[:160])
    if new_ids:
        from services import praise_talk
        try:
            # Good moves from the new games that the board can say why about and
            # the engine agrees with, the objective's topic first. Each carries
            # its ply and topic_key, so the praise talk can be about it.
            good = await praise_talk.praise_moves(db, user_id, sorted(new_ids),
                                                  objective_key=objective_key)
        except Exception as exc:                               # noqa: BLE001
            logger.warning("next_conversation: strengths unread (%s)", str(exc)[:160])

    pick = choose_next(now=now, topics=topics, verdicts=verdicts, new_games=len(new),
                       objective_key=objective_key, moments=moments, good_decisions=good,
                       analysed_games=len(games),
                       look_back_due=await _due_or_none(db, user_id, now, tz_name, topics))
    key = pick.get("topic_key")
    doc = next((d for d in topics if d.get("topic_key") == key), None)
    method = None
    if key and pick["pick"] in _METHOD_PICKS and not str(key).startswith("lesson:"):
        # Misses since the advice when the topic is watched; otherwise the
        # misses in the new games, independent ones only, as the watch counts.
        v = verdicts.get(key)
        missed = int(v.get("missed") or 0) if v else sum(
            1 for c in chances(key, new, rows, _clock_habit(key, doc))
            if c["independent"] and c["outcome"] == "missed")
        method = _method_for(key, topics, missed)
    # The move the page will talk about: after a follow-up that went well it is
    # `also`; a good decision is the move itself (the praise talk).
    talked = (pick.get("also") if pick["pick"] == "follow_up_applied"
              and pick.get("also") else pick.get("moment")) or {}
    ref = move_ref(talked["game_id"], talked["ply"]) \
        if talked.get("game_id") and talked.get("ply") is not None else None
    if write and key and valid_topic(key):
        if not doc:
            await record(db, user_id, key, "discovered", "home", now=now, ref=ref)
        recent = _last((doc or {}).get("events") or [], ("selected",))
        same = recent and recent.get("pick") == pick["pick"] and \
            (recent.get("ref") or {}).get("id") == (ref or {}).get("id") and \
            now - (_when(recent.get("at")) or now) < timedelta(hours=VISIT_HOURS)
        if not same:
            await record(db, user_id, key, "selected", "home", now=now, ref=ref,
                         pick=pick["pick"], method=method)
        also_topic = (pick.get("reason") or {}).get("also_topic")
        if (pick["pick"] == "follow_up_applied" and ref and also_topic and also_topic != key
                and valid_topic(also_topic)):
            # The miss beside the good news is its own topic's: selected there
            # too, so the answer is kept under the move's topic (topic_for_move)
            # and coach memory knows what was talked about. A millisecond
            # earlier, so the visit's own selection stays the newest
            # (last_selection) and a reload shows the same talk.
            before = now - timedelta(milliseconds=1)
            await _ensure_discovered(db, user_id, also_topic, "home", before, ref)
            await record_once(db, user_id, also_topic, "selected", "home", ref=ref, now=before,
                              pick="teaching_moment")
        doc = next((d for d in await read_topics(db, user_id) if d.get("topic_key") == key), doc)
    return _payload(pick["pick"], key, doc, verdicts, pick.get("moment"), pick.get("also"),
                    method, objective_key, ids, new, pending, moments,
                    learning=_learning_of(key, topics, games, rows))


_FOLLOW_UP_PICKS = ("follow_up_applied", "follow_up_repeated")


async def _move_again(db, user_id: str, pick: str, key: Optional[str], game_id: str, ply: Any,
                      games: Sequence[Mapping[str, Any]], rows: Sequence[Mapping[str, Any]],
                      habit: Optional[str] = None) -> Dict[str, Any]:
    """The picked move as the first load gave it, read again from where that
    load found it. A follow-up's move is one of the topic's chances, which
    are already loaded here; any other pick's move is a moment or a praised
    move, read the way Home 2 reads them (home_two_student.moment_at,
    praise_talk.good_move_at). A good follow-up's `also` can be another
    topic's miss (the new games' first moment, when the topic had no miss of
    its own): not one of the chances, so it is read as a moment. Never
    raises: a move not found is the bare pointer, as before."""
    pointer = {"game_id": game_id, "ply": ply}
    try:
        if pick in _FOLLOW_UP_PICKS and key:
            for c in chances(key, games, rows, habit):
                if str(c.get("game_id")) == str(game_id) and str(c.get("ply")) == str(ply):
                    return dict(c)
            if pick != "follow_up_applied":
                return pointer
        from services import praise_talk
        if pick == "good_decision":
            return await praise_talk.good_move_at(db, user_id, game_id, ply) or pointer
        from services import home_two_student
        found = await home_two_student.moment_at(db, user_id, game_id, ply)
        if found is None and pick == "unfinished":
            found = await praise_talk.good_move_at(db, user_id, game_id, ply)
        return found or pointer
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("next_conversation: move not read again (%s)", str(exc)[:160])
        return pointer


def _learning_of(key: Any, topics: Sequence[Mapping[str, Any]], games: Sequence[Mapping[str, Any]],
                 rows: Sequence[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """The picked topic's learning state (answer_memory.idea_state), or None.
    Never fails the conversation."""
    if not key:
        return None
    try:
        from services import answer_memory as am

        return am.idea_state(str(key), topics, games=games, obs_rows=rows)
    except Exception:                                          # noqa: BLE001
        logger.warning("learning state not read for %s", key, exc_info=True)
        return None


def _payload(pick: str, key: Optional[str], doc: Optional[Mapping[str, Any]],
             verdicts: Mapping[str, Mapping[str, Any]], moment: Any, also: Any,
             method: Optional[str], objective_key: Optional[str], ids: Sequence[Any],
             new: Sequence[Mapping[str, Any]], pending: int, moments: Sequence[Any],
             same_visit: bool = False, learning: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
    events = (doc or {}).get("events") or []
    advice = _last(events, ("advice_given",))
    v = verdicts.get(key or "") or {}
    return {
        "pick": pick,
        "topic": ({"key": key, "state": state_of(events), "since": (doc or {}).get("created_at"),
                   "watching": on_watchlist(doc), "concepts": (doc or {}).get("concepts") or []}
                  if key else None),
        "moment": moment,
        "also": also,
        "evidence": {"games_considered": [str(i) for i in ids], "new_games": len(new),
                     "independent_new_games": sum(1 for g in new if independent_game(g)),
                     "moments_found": len(moments), "still_being_read": int(pending or 0),
                     "chances": v.get("chances"), "handled": v.get("handled"),
                     "missed": v.get("missed"), "verdict": v.get("verdict")},
        "history": [{"type": e.get("type"), "at": e.get("at"), "surface": e.get("surface")}
                    for e in events[-10:]],
        "advice_before": (advice or {}).get("at"),
        "method": method,
        # Where he stands on the topic's idea and the coaching decision for
        # it (answer_memory.idea_state): state, decision, evidence.
        "learning_state": dict(learning) if learning else None,
        "objective": objective_key,
        "same_visit": same_visit,
    }


# --------------------------------------------------------------------------
# The week (master §33): what carries over, and the week's balance
# --------------------------------------------------------------------------
# A week shows a manageable number of priorities. STARTING PICK.
WEEK_PRIORITIES = 3
WEEK = timedelta(days=7)
# A lesson started and not done alone stays a priority this long after its
# last learning step; after that it is dropped, not carried forever.
LESSON_CARRY_DAYS = 30
WEEK_SLOTS = ("fix", "new", "retention", "practice", "application")
# Which part of the week an event is. A topic counts once per slot.
_SLOT_OF = {
    "advice_given": "fix", "discussed": "fix", "practice_assigned": "fix",
    "introduced": "new",
    "recalled": "retention",
    "practised_with_help": "practice", "shown_independently": "practice",
    "practice_started": "practice", "practice_completed": "practice",
    "applied": "application", "applied_in_game": "application",
    "checkpoint_checked": "practice",
}
# What the last 7 days of games showed for a watched topic, most urgent first.
_EVIDENCE_ORDER = {"repeated": 0, "mixed": 1, "no_chance": 2, None: 2, "applied": 3}


def _this_week(events: Sequence[Mapping[str, Any]], now: datetime) -> Optional[Dict[str, int]]:
    """The independent chances in the games first seen by the checks of the
    last 7 days (one `reassessed` per check). None when no check ran this
    week, which is "no games read", not "no chance"."""
    checks = [e for e in events if e.get("type") == "reassessed"
              and now - WEEK <= (_when(e.get("at")) or now - 2 * WEEK) <= now
              and "new_chances" in (e.get("counts") or {})]
    if not checks:
        return None
    return {k: sum(int(e["counts"].get(f"new_{k}") or 0) for e in checks)
            for k in ("chances", "handled", "missed")}


def _showed(week: Optional[Mapping[str, int]]) -> Optional[str]:
    """no_chance / applied / repeated / mixed, from this week's own games.
    Never "improving": that is a verdict over all games since the advice."""
    if week is None:
        return None
    if not week["chances"]:
        return "no_chance"
    if not week["missed"]:
        return "applied"
    if not week["handled"]:
        return "repeated"
    return "mixed"


def _weeks_since(start: Optional[datetime], now: datetime) -> int:
    """1 in the first week, 2 in the second, ..."""
    if not start:
        return 1
    return max(1, (now - start).days // 7 + 1)


def week_carry(topics: Sequence[Mapping[str, Any]], now: datetime) -> Dict[str, Any]:
    """What this week carries over, read from coach memory alone (no games).

    carry    the priorities that stay until they are resolved, never reset on a
             Monday: game topics on the watchlist (advice given, not resolved
             or dismissed), then lessons begun and not yet done alone. Each
             with how many weeks it has been worked on and what the games
             last showed. At most WEEK_PRIORITIES; `more` counts the rest.
    balance  per part of the week (fix, new, retention, practice,
             application), the topics with something done in the last 7 days.
    missing  the parts with nothing this week, for the plan to make room for:
             not every week should be spent on fixing (§33).
    Facts only; the page owns the words."""
    fix: List[Dict[str, Any]] = []
    learning: List[Dict[str, Any]] = []
    balance: Dict[str, List[str]] = {s: [] for s in WEEK_SLOTS}
    for doc in topics or []:
        key = str(doc.get("topic_key") or "")
        events = doc.get("events") or []
        state = state_of(events)
        for ev in events:
            slot = _SLOT_OF.get(str(ev.get("type")))
            if ev.get("type") == "selected" and ev.get("pick") == "look_back":
                slot = "retention"
            at = _when(ev.get("at"))
            if slot and at and now - WEEK <= at <= now and key not in balance[slot]:
                balance[slot].append(key)
        if state == "dismissed":
            continue
        if not key.startswith("lesson:"):
            if not on_watchlist(doc):
                continue
            # Since the watch began (the first advice; a reopen starts it again),
            # never the latest advice: a second report must not reset the weeks.
            first = next((e for e in events if e.get("type") == "advice_given"), None)
            since = _when((doc.get("watch") or {}).get("since")) or _when((first or {}).get("at"))
            this_week = _this_week(events, now)
            # A topic with no chance field says it cannot count (countable
            # False, no this_week), never "no chance" or nought of nought.
            countable = chance_field_exists(key)
            if not countable:
                this_week = None
            fix.append({"key": key, "part": "fix", "since": since, "weeks": _weeks_since(since, now),
                        "games_showed": _showed(this_week), "this_week": this_week,
                        "postponed": state == "postponed", "countable": countable})
            continue
        if any(proves_knowing(e) for e in events):
            continue                      # done alone: retention is the curriculum's look-back
        steps = [e for e in events if e.get("type") in LEARNING_EVENTS]
        last = _when(steps[-1].get("at")) if steps else None
        if not last or now - last > timedelta(days=LESSON_CARRY_DAYS):
            continue
        since = _when(steps[0].get("at"))
        learning.append({"key": key, "part": "new", "since": since, "weeks": _weeks_since(since, now),
                         "games_showed": None, "this_week": None, "postponed": state == "postponed",
                         "countable": False})
    floor = datetime.max.replace(tzinfo=timezone.utc)
    fix.sort(key=lambda t: (t["postponed"], _EVIDENCE_ORDER.get(t["games_showed"], 1),
                            t["since"] or floor, t["key"]))
    learning.sort(key=lambda t: (t["postponed"], t["since"] or floor, t["key"]))
    carry = fix + learning
    return {"carry": carry[:WEEK_PRIORITIES], "more": max(0, len(carry) - WEEK_PRIORITIES),
            "balance": balance, "missing": [s for s in WEEK_SLOTS if not balance[s]],
            "week_from": now - WEEK}


async def week(db, user_id: str, now: Optional[datetime] = None) -> Dict[str, Any]:
    """GET /api/coach/week. Reads coach memory; writes nothing."""
    now = now or datetime.now(timezone.utc)
    return week_carry(await read_topics(db, user_id), now)


# --------------------------------------------------------------------------
# "The line went wrong" (next_method's line_wrong): he found the idea and did
# not finish it. Two sources, pure functions; NOT yet wired into a pick: the
# game source is measured by hand on public games first (coordinator, 14 Dec).
# --------------------------------------------------------------------------
# "He found the fork" must be engine-true too: the engine's move, or this
# close to it. A missing cp_loss is stored as 0, so the engine's grade must
# be present as well.
FOUND_WITHIN_CP = 50
_LINE_MOTIFS = ("fork", "skewer")


def _found_by_engine(row: Mapping[str, Any]) -> bool:
    if not row.get("execution_quality") and not row.get("evaluation"):
        return False
    try:
        return float(row.get("cp_loss")) <= FOUND_WITHIN_CP
    except (TypeError, ValueError):
        return False


def line_not_finished(rows: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
    """Game source: he played a proved fork or skewer that the engine also
    wanted (FOUND_WITHIN_CP), and on his very next move left a proved free
    capture that the engine calls an error (free_material: fires and
    coachable, i.e. not the engine's move, graded an error, at least
    tactic_opportunity.MIN_COACHABLE_CP_LOSS). Same line: the forking piece
    is still on its square and attacks the piece left on the board.

    Not "didn't collect": a capture by the forking piece itself, which took
    one of the pieces it attacked (just not a free one).

    Every input is a stored field of move_observations; the board is only
    read to check that square. Returns one hit per unfinished line.

    PARKED, unwired (coordinator, 14 Dec: under 1 hit per 100 games). Measured
    on public Lichess games (2013-01, both players 1500 or under, Stockfish
    depth 14), read by hand: 20 hits in 966 games, 10 real, 8 false, 2
    borderline. Six of the false ones named a capture that was itself bad (the
    engine's best was something else); that check needs the next move's
    engine best, which move_observations does not store. With it and the rule
    above: 9 hits in 966 games (0.9 per 100), 8 real, 1 borderline.
    COACH_MEMORY_FOLLOWUP.md has the list."""
    import chess

    by_ply = {(str(r.get("game_id")), r.get("ply")): r for r in rows or []
              if isinstance(r.get("ply"), int)}
    hits: List[Dict[str, Any]] = []
    for (gid, ply), row in sorted(by_ply.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        opp = row.get("tactic_opportunity") or {}
        motif = next((m for m in _LINE_MOTIFS if isinstance(opp.get(m), Mapping)
                      and opp[m].get("eligible") and not opp[m].get("fires")), None)
        if not motif or not _found_by_engine(row):
            continue
        nxt = by_ply.get((gid, ply + 2))
        if not nxt or (row.get("color") and nxt.get("color") and row["color"] != nxt["color"]):
            continue
        free = (nxt.get("tactic_opportunity") or {}).get("free_material") or {}
        if not (free.get("eligible") and free.get("fires") and free.get("coachable") is True):
            continue
        try:
            square = chess.Move.from_uci(str(row.get("move_uci"))).to_square
            board = chess.Board(str(nxt.get("fen_before")))
            piece = board.piece_at(square)
            mover = chess.Board(str(row.get("fen_before"))).turn
        except (ValueError, TypeError):
            continue
        if piece is None or piece.color != mover:
            continue
        try:
            played = chess.Move.from_uci(str(nxt.get("move_uci")))
        except (ValueError, TypeError):
            played = None
        if played and played.from_square == square and board.piece_at(played.to_square):
            continue                     # he took one of the fork's pieces: collected
        reach = board.attacks(square)
        collect = [c for c in free.get("chances") or []
                   if chess.Move.from_uci(c).to_square in reach]
        if not collect:
            continue
        hits.append({"game_id": gid, "ply": ply, "motif": motif, "found_uci": row.get("move_uci"),
                     "next_ply": ply + 2, "played_uci": nxt.get("move_uci"), "collect_uci": collect})
    return hits


def diagnostic_line_wrong(attempt: Mapping[str, Any]) -> bool:
    """Diagnostic source: a multi-move puzzle whose first move was right and a
    later move was not. Each step is graded against the puzzle's precomputed
    engine evals (routes/diagnostic.py, step_verdicts); the walk only goes on
    after the exact first move, so a stored later step means he was on the
    line."""
    steps = list(attempt.get("step_verdicts") or [])
    return len(steps) >= 2 and steps[0] == "UNDERSTOOD" and \
        any(s in ("MISSING", "PARTIAL") for s in steps[1:])


# --------------------------------------------------------------------------
# The academy (routes/academy.py): the weekly parent report is the coach's
# word on a habit, so the habit becomes a topic and the watch follows it.
# Academy children never open Home, so the weekly build runs the watch.
# --------------------------------------------------------------------------
# A board-checked habit (academy_service.read_move) and the topic whose chance
# field counts the same thing: the moved piece's square is safe or not
# (destination_safety_exact). A piece left where it is attacked goes to
# opponent_threats, whose chances are their move attacking one of our pieces
# (coordinator, 15 Dec); never king_safety, which would name the king for a
# piece left en prise (14 Dec).
ACADEMY_TOPIC = {"piece_left_takeable": "piece_safety", "piece_left_attacked": "opponent_threats"}
_ACADEMY = "academy"


async def academy_report_sent(db, user_id: str, habit_id: Any, report_id: Any,
                              now: Optional[datetime] = None) -> List[str]:
    """A coach approved a report naming this habit: presented, and the advice
    that starts the watch (`record` adds monitoring). Never raises."""
    try:
        key = ACADEMY_TOPIC.get(str(habit_id or ""))
        if not key or not report_id:
            return []
        ref = {"kind": "academy_report", "id": str(report_id)}
        written = []
        for step in ("presented", "advice_given"):
            if await record_once(db, user_id, key, step, _ACADEMY, ref=ref, now=now):
                written.append(step)
        return written
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("coaching_relationship: academy report not kept (%s)", str(exc)[:160])
        return []


def academy_homework_topic(homework: Optional[Mapping[str, Any]]) -> Optional[str]:
    """The homework is the week's biggest slip from winning, not the reported
    habit. It is practice on a topic only when the slip itself is one of the
    habits, read with the academy's own board check on the slip position. The
    slip fell from winning to not winning, so it is graded a mistake."""
    if not homework or not homework.get("fen") or not homework.get("played_uci"):
        return None
    from services import academy_service as svc

    event = svc.read_move({"fen_before": homework["fen"], "move_uci": homework["played_uci"],
                           "execution_quality": "mistake"})
    habit = svc.HABIT_OF_KIND.get((event or {}).get("kind"))
    return ACADEMY_TOPIC.get(habit or "")


async def academy_homework(db, user_id: str, homework: Optional[Mapping[str, Any]], attempt_id: Any,
                           finished: bool, now: Optional[datetime] = None) -> Optional[str]:
    """A homework try started (practice_started) or ended (practice_completed).
    Returns the step written, or None. Never raises."""
    try:
        key = academy_homework_topic(homework)
        if not key or not attempt_id:
            return None
        step = "practice_completed" if finished else "practice_started"
        ev = await record_once(db, user_id, key, step, _ACADEMY,
                               ref={"kind": "academy_homework", "id": str(attempt_id)}, now=now)
        return step if ev else None
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("coaching_relationship: academy homework not kept (%s)", str(exc)[:160])
        return None


async def academy_watch(db, user_id: str, now: Optional[datetime] = None) -> Dict[str, Dict[str, Any]]:
    """Run the existing watch for a child who never opens Home: the same
    games, the same verdicts, written the same way. Never raises."""
    try:
        now = now or datetime.now(timezone.utc)
        topics = await read_topics(db, user_id)
        if not any(on_watchlist(d) for d in topics):
            return {}
        games, rows = await _recent_games_and_rows(db, user_id)
        return await watch_check(db, user_id, topics, games, rows, now, write=True)
    except Exception as exc:                                   # noqa: BLE001
        logger.warning("coaching_relationship: academy watch not run (%s)", str(exc)[:160])
        return {}
