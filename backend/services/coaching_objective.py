"""The one answer to "what is this student working on, and in what words".

Why this module exists
----------------------
There were two answers and they disagreed.

`services.focus_bridge` holds the canonical assignment: a locked focus with
`started_at`, `locked_until`, an `instruction_id` set once at assign time, and
several consumers. `services.objective_practice.select_practice_situation`
reads it, so it decides which positions a student is served.

The coach, meanwhile, resolved its own objective from the student's measured
habit. Measured in a sandbox against production on 2026-12-09, over the 82
students who have a `player_coach_files` document:

  * 61 have an authorized focus, but only **2** carry an `instruction_text`;
  * 70 have a habit;
  * where both existed (60 students) the two stores named the SAME objective
    for 26 and a DIFFERENT one for **34**.

So 34 students would have been taught one objective and handed practice for
another. Home made it a third answer: `routes/home.py` built its "one thing to
fix" from a last-game `estimated_rating_gain` projection, falling back to the
highest-count motif in `player_profiles.motif_profile` -- neither of which is
what the coach teaches or what practice serves.

The fix is not a new store. It is one function that every surface calls, so the
surfaces cannot drift: the focus decides WHICH objective, the habit decides the
WORDS, and an objective nothing can practise never wins over one that can.

This module deliberately holds no I/O of its own beyond the two readers it
composes, and no scoring, classification or inference about the student.
"""
from __future__ import annotations

import logging
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)


# The one sentence that may never reach a student again.
#
# The reviewer rejected it on 2026-12-09 as chess-incorrect: the number of
# enemy pieces standing near a king does not determine whether that king is
# threatened. `coach_plan_service.RULES`/`SIGNS` and
# `session_goal_service._FOCUS_GOALS` were corrected, but the sentence was
# already WRITTEN INTO stored coach files, and those are what this module
# reads. Measured against production the same day: 24 of the 83
# `player_coach_files` documents still carry it.
#
# Regenerating those documents is the durable fix and is a separate job. This
# guard exists because a stale file will keep turning up until every one has
# been rebuilt, and a known-wrong rule must not be the sentence a student is
# handed in the meantime. It is deliberately one literal pattern, not a rule
# validator -- the reviewer asked for no rule-validation project.
_REJECTED_RULE_RX = re.compile(
    r"count\s+(?:their|his|her|the\s+opponent's)\s+pieces", re.I)


def _usable_habit_rule(rule: Optional[str]) -> Optional[str]:
    """The habit's own words, unless they are the rejected sentence.

    Returning None sends the caller to the focus topic's corrected goal, which
    says the practical, board-checkable thing instead: look for the check or
    the capture coming at your king before getting on with your own plan.
    """
    text = (rule or "").strip()
    if not text:
        return None
    if _REJECTED_RULE_RX.search(text):
        logger.info("objective: suppressed the rejected piece-counting rule; "
                    "this coach file needs rebuilding")
        return None
    return text


# What each objective is CALLED, on every page. Home's focus rail said
# "Piece Safety" while Learn headed the same objective with a whole sentence,
# so a student reading both could not tell they were the same thing.
OBJECTIVE_TITLES: Dict[str, str] = {
    "piece_safety": "Keeping your pieces safe",
    "king_safety": "Answering threats to your king",
    # Their move attacks one of your pieces (coaching_relationship counts it
    # from responded_to_threat / ignored_opponent_threat; coordinator, 15 Dec).
    "opponent_threats": "Answering their threats",
    "missed_tactic": "Spotting what you can win",
    "time_management": "Giving the hard moves more time",
}


def objective_title(topic_key: Optional[str], habit_label: Optional[str] = None) -> Optional[str]:
    """The objective's name in the student's words, or None if it has none."""
    return OBJECTIVE_TITLES.get(str(topic_key or "").strip()) or habit_label or None


def habit_is_about(habit: Optional[Mapping[str, Any]], topic_key: Optional[str]) -> bool:
    """Are this habit's examples examples OF this objective?

    The habit's own `kind` is a different vocabulary ("landing", "king_attack"),
    so comparing it with a topic key answered no for 44 of the 47 students
    (measured 2026-12-09) whose examples WERE their objective. The detector id
    carries the topic ("gap:piece_safety:destination_safety_exact").
    """
    if not habit or not topic_key:
        return False
    parts = str(habit.get("quality_id") or "").split(":")
    if len(parts) == 3 and parts[0] == "gap":
        return parts[1] == topic_key
    return topic_key in (habit.get("practice_key"), habit.get("kind"))


def _practisable(key: Optional[str]) -> bool:
    """Can `objective_practice` actually serve a position for this topic?

    `practice_objective_for` resolves the aliases (`king_safety` ->
    `opponent_threats`) and returns None for a topic with no board source.
    This is the test that keeps the objective a student is TAUGHT and the
    objective they PRACTISE the same one.
    """
    if not key:
        return False
    try:
        from services.objective_practice import practice_objective_for
        return practice_objective_for(key) is not None
    except Exception:                                          # noqa: BLE001
        return False


def _same_practice_objective(a: Optional[str], b: Optional[str]) -> bool:
    """Do two topic keys resolve to the same practice objective?

    Used so the habit's words are only ever attached to the focus they really
    belong to. A habit rule filed under an unrelated focus topic produced an
    objective that read "look at every check you can give" while filed under
    `king_safety` -- words and practice pulling apart, which is what a student
    feels as a coach not paying attention.
    """
    try:
        from services.objective_practice import practice_objective_for
        po_a = practice_objective_for(a)
        po_b = practice_objective_for(b)
        return bool(po_a and po_b and po_a.topic_key == po_b.topic_key)
    except Exception:                                          # noqa: BLE001
        return False


def resolve_objective(
    focus: Optional[Mapping[str, Any]],
    game_read: Optional[Mapping[str, Any]],
) -> Optional[Dict[str, Any]]:
    """The one objective, with the name every page shows it under."""
    out = _resolve(focus, game_read)
    if out:
        out["title"] = objective_title(out.get("topic_key"), out.get("habit_label"))
    return out


def _resolve(
    focus: Optional[Mapping[str, Any]],
    game_read: Optional[Mapping[str, Any]],
) -> Optional[Dict[str, Any]]:
    """The precedence, with no I/O. `focus` and `game_read` are already read.

    Returns None when there is nothing to work on, which is honest: inventing
    an objective is worse than having none.

    Order, and the reason for each step:

    1. A focus with a written instruction. Someone wrote that sentence for this
       student's focus; nothing here beats it.
    2. A focus whose topic can be practised. The canonical assignment decides
       WHICH objective, so the taught one and the served one agree. The habit
       still supplies the WORDS when it resolves to the same objective, which
       is where per-student specificity belongs -- `_FOCUS_GOALS` has four
       entries for the whole catalogue, so without this two students with
       different mistakes get the same sentence.
    3. A habit that can be practised. Reached when there is no focus, or when
       the focus topic has no board source: `time_management` is the focus for
       11 of the 82 and is the one entry in `NO_BOARD_SOURCE`, so without this
       step those students hold an objective nothing can practise.
    4. A focus that cannot be practised, then 5. a habit that cannot. Still
       worth telling the student; `select_practice_situation` refuses by name
       rather than inventing a position.
    """
    from services.session_goal_service import _FOCUS_GOALS

    habit = dict((game_read or {}).get("habit") or {})
    habit_rule = _usable_habit_rule(habit.get("rule"))
    habit_practice = (habit.get("practice_key") or habit.get("kind") or "")

    topic = (focus or {}).get("topic_key")
    instruction = ((focus or {}).get("instruction_text") or "").strip()
    started = (focus or {}).get("started_at")

    if topic and instruction:
        return {"topic_key": topic, "what_to_do": instruction,
                "since": started, "chosen_from": "focus_instruction"}

    if topic and _practisable(topic):
        same = _same_practice_objective(topic, habit_practice)
        return {
            "topic_key": topic,
            "what_to_do": (habit_rule if (same and habit_rule)
                           else (_FOCUS_GOALS.get(topic) or "")),
            "since": started,
            "from_game_read": bool(same and habit_rule),
            "habit_label": habit.get("label") if same else None,
            "chosen_from": "focus",
        }

    if habit_rule and _practisable(habit_practice):
        return {
            "topic_key": habit_practice or topic or "habit",
            "what_to_do": habit_rule,
            "since": habit.get("since") or started,
            "from_game_read": True,
            "habit_label": habit.get("label"),
            "chosen_from": "game_read",
        }

    if topic:
        return {
            "topic_key": topic,
            # What to DO, not the internal label: `coaching_label` reads
            # "Missed tactic (81% critical)", which is a fact about our
            # taxonomy and not something a student can act on.
            "what_to_do": _FOCUS_GOALS.get(topic) or "",
            "since": started,
            "chosen_from": "focus_unpractisable",
        }

    if habit_rule:
        return {
            "topic_key": habit_practice or "habit",
            "what_to_do": habit_rule,
            "since": habit.get("since"),
            "from_game_read": True,
            "habit_label": habit.get("label"),
            "chosen_from": "game_read_unpractisable",
        }

    return None


async def _read_focus_and_file(db, user_id: str):
    """The two reads the lead is resolved from. Never raises."""
    focus = None
    game_read = None
    try:
        from services.focus_bridge import get_active_focus_bundle
        focus = await get_active_focus_bundle(db, user_id)
    except Exception as exc:                                   # noqa: BLE001
        logger.debug("objective: focus read failed: %s", exc)
    try:
        from services.player_coach_file import read_student
        game_read = await read_student(db, user_id)
    except Exception as exc:                                   # noqa: BLE001
        logger.debug("objective: coach file read failed: %s", exc)
    return focus, game_read


def _lead_from(focus, game_read) -> Optional[Dict[str, Any]]:
    if focus is None and game_read is None:
        return None
    try:
        return resolve_objective(focus, game_read)
    except Exception as exc:                                   # noqa: BLE001
        logger.debug("objective: resolve failed: %s", exc)
        return None


async def active_objective(db, user_id: str) -> Optional[Dict[str, Any]]:
    """The LEAD objective: `objectives(...)["lead"]`, with only the two reads
    the lead needs.

    Both reads are cheap: one `player_coach_files` document and one focus
    document. Nothing here aggregates, so a page may call it per request.
    Never raises -- a surface that cannot read the objective shows the rest of
    itself rather than failing.

    Step 9C phase 1 (signed 17 Dec): the lead is exactly what `_resolve`
    returned before, so every caller sees the same dict as before.
    """
    focus, game_read = await _read_focus_and_file(db, user_id)
    return _lead_from(focus, game_read)


# ==========================================================================
# Step 9C: up to five objectives, one per strand, above the picker
# (chessguru_tasks/FOUNDATION/m9/9C_scope.md, phase 1 signed by Mohit 17 Dec)
#
# An objective lives on the coaching_topics document of the topic it is
# about (a game topic, "lesson:<idea>", or "need:<slug>" when nothing in the
# catalogue or the detectors names it). Its STATUS comes from events only
# (objective_suspected / objective_seen / objective_dropped; the newest
# wins). Its words and plan sit in two fields only write_objective sets:
#   objective_words  {title, why, what_to_do}       the coach's words
#   objective_plan   {strand, kind, evidence, investigate, decide, votes,
#                     proposed_by, claims_checked}
# No new collection, and no number decides anything here that the
# objective itself does not carry (its own `decide`) or that the watchlist
# does not already decide (judge's repeated / resolved).
# ==========================================================================
from services.coaching_relationship import OBJECTIVE_KINDS, STRANDS  # noqa: E402

STATUSES = ("seen", "suspected", "dropped")
PROPOSERS = ("coach_pass", "ai_reading", "code")
# Which reading proposed it: "first" = the one reading of his analysed
# history (objective_reading.first_reading); none = a reading of new games.
READINGS = ("first",)
# How he says the objective goes wrong, from his own explanation
# (objective_reading.read_explanation; Mohit, 17 Dec: "Keeping the same goal
# does not mean keeping the same training activity"). The method picks the
# activity of a SEEN objective; the objective and the lead stay.
METHODS = ("did_not_see", "miscalculated", "clock")
# The Develop kind (daily_plan.DEVELOP_KINDS) each method is taught with:
# not seeing it -> "What will they play?" (probe); seeing it and judging it
# wrong -> "Work out a line in your head" (calculation). The clock is taught
# by clock practice (9H) once it holds positions for him (CLOCK_ACTIVITY);
# until then the current activity stays.
METHOD_DEVELOP = {"did_not_see": "probe", "miscalculated": "calculation"}
# The card's reason when the method changed: plain words, no numbers.
METHOD_REASONS = {
    "did_not_see": "You said you did not see it. So the practice changes: first look at what your opponent can play.",
    "miscalculated": "You said you saw it, but it went wrong after that. So the practice changes: work out the line before you move.",
    "clock": "You said the clock was the problem. Practice for that is not ready yet, so the practice stays the same.",
}
# The reason once clock practice is ready for him (activity kind clock_practice).
METHOD_REASONS_READY = {
    "clock": "You said the clock was the problem. So the practice changes: find a safe move, then play it fast.",
}


def clock_activity(run: int, method: Optional[str] = None) -> Dict[str, Any]:
    """Clock practice (9H) as an objective's activity, in the develop slot:
    a habit, like the Develop rows (the play slot is re-picked under a kept
    NEW, daily_plan.refresh). `run`: clock_practice_ready(topics), the tries
    that finish a run, so the day card ticks it by his tries."""
    from services.clock_practice import ENTRY_URL

    act = {"slot": "develop", "kind": "clock_practice", "url": ENTRY_URL, "count": max(int(run), 1)}
    return {**act, "method": method} if method else act
_STATUS_OF_EVENT = {"objective_suspected": "suspected", "objective_seen": "seen",
                    "objective_dropped": "dropped"}
_EVENT_OF_STATUS = {v: k for k, v in _STATUS_OF_EVENT.items()}
WORD_FIELDS = ("title", "why", "what_to_do")
# Longest a coach sentence may be. A cap on runaway text, not a judgement.
WORD_MAX = 400
# Scores never reach a student's words (published text: simple, no numbers).
_SCORE_RX = re.compile(r"(?<![\w.])[+-]\d+(?:\.\d+)?\b|\b\d+\s*(?:cp|centipawns?)\b", re.I)
# A piece move, a capture or castling written in the words must be one a
# checked claim plays. Plain squares ("c4") are names, not claims.
# Words that say a move wins or loses material need a board claim that
# proves it (line_gain or captures); words that say mate need a mates or
# mate_in_two claim. Words that say a position is winning or lost are an
# engine judgement, and no engine check is built into the writer yet
# (phase 1a), so they are refused.
_MATERIAL_RX = re.compile(r"\b(?:wins?|loses?|winning|losing|drops?|hangs?|takes?)\s+(?:a|an|the|his|her|their|your|my)?\s*"
                          r"(?:pawn|knight|bishop|rook|queen|piece|exchange)s?\b", re.I)
_MATE_RX = re.compile(r"\b(?:check)?mat(?:e|es|ed|ing)\b", re.I)
_VERDICT_RX = re.compile(r"\b(?:is|was|were|are|stands?)\s+(?:clearly\s+|completely\s+)?(?:winning|lost|won|better|worse)\b", re.I)
_MATERIAL_CLAIMS = ("line_gain", "captures")
_MATE_CLAIMS = ("mates", "mate_in_two")
_SAN_RX = re.compile(r"(?<![\w])(?:O-O(?:-O)?|[KQRBN][a-h]?[1-8]?x?[a-h][1-8]|[a-h]x[a-h][1-8])(?:=[QRBN])?[+#]?")
# Answers to "find the move" positions test KNOWING only. Noticing and
# applying are moved by games (scope, section 3 item 4: S01 finds forks 6 of
# 7 when asked and misses them in games).
_ANSWERS_VOTE_FOR = ("does_not_know",)
_GAMES_VOTE_FOR = ("does_not_notice", "does_not_apply")
_VOTES = ("confirm", "drop")


# --------------------------------------------------------------------------
# Words read away from the board (coordinator, 23 Dec, R170 live check)
#
# A title is shown where no board is: the focus card, the day card's step and
# its reason, "Before your next game", the coach's chat. An AI reading's title
# was its whole idea, cut at READING_TITLE_MAX, so Home said "...In this
# position, the king is vulnerable and a clear defensive move is…" in three
# places. A sentence that only makes sense at the board ("this position",
# "here", "this move", a square) never goes into a title, and neither does a
# sentence that was cut. Done when the words are READ (objective_of), so a
# stored objective shows right with no write, and when they are written
# (coach_reading.objective_words).
# A title of one sentence is left as it is: there is nothing to choose from.
#
# Only for the words the whole-game letter wrote (coordinator, 23 Dec):
# objective_of runs for every student, and a catalogue or detector objective's
# what_to_do can rightly name a square ("Before you move, check what defends
# f7."). "ai_reading" alone is not enough: objective_reading.PROPOSER is also
# "ai_reading", with code-written words for many students. The letter's
# objectives are the only ones with a "need:" topic (coach_reading.need_topic,
# its one maker), so both must hold.
# --------------------------------------------------------------------------
LETTER_PROPOSER = "ai_reading"
LETTER_TOPIC_PREFIX = "need:"


def from_a_letter(topic_key: Any, plan: Mapping[str, Any]) -> bool:
    """The objective came from the whole-game letter (coach_reading.lead_from_reading)."""
    return (str(topic_key or "").startswith(LETTER_TOPIC_PREFIX)
            and (plan or {}).get("proposed_by") == LETTER_PROPOSER)
_SENTENCE_END_RX = re.compile(r"(?<=[.!?\u2026])\s+")
_AT_THE_BOARD_RX = re.compile(r"\b(?:in this position|this position|here|this move|that move|this square|"
                              r"right now|on the board)\b", re.I)
_SQUARE_RX = re.compile(r"(?<![\w])[a-h][1-8](?![\w])")


def sentences(text: Any) -> List[str]:
    """The text's sentences, spaces normalised."""
    words = " ".join(str(text or "").split())
    return [s for s in _SENTENCE_END_RX.split(words) if s] if words else []


def is_cut(sentence: str) -> bool:
    return sentence.rstrip().endswith(("\u2026", "..."))


def needs_the_board(sentence: str) -> bool:
    """A sentence that only makes sense next to a position."""
    return bool(_AT_THE_BOARD_RX.search(sentence) or _SQUARE_RX.search(sentence) or _SAN_RX.search(sentence))


def away_from_board(title: Any, what_to_do: Any = None) -> Tuple[Optional[str], Optional[str]]:
    """(title, what_to_do) as words read where no board is.

    title       its first whole sentence that does not need the board, with
                no closing full stop (titles never carry one: headline_of and
                "remember our focus: ...." add their own). One sentence, or
                none that qualifies: the title as it is.
    what_to_do  the title's other whole sentences that do not need the board,
                then what_to_do's own, with board-only and cut sentences left
                out when it has more than one sentence. None when nothing is
                left."""
    raw_title = " ".join(str(title or "").split()) or None
    parts = sentences(raw_title)
    keep = [s for s in parts if not is_cut(s) and not needs_the_board(s)]
    if len(parts) > 1 and keep:
        new_title, rest = keep[0].rstrip(".").rstrip(), keep[1:]
    else:
        new_title, rest = raw_title, []
    todo = sentences(what_to_do)
    if len(todo) > 1:
        todo = [s for s in todo if not is_cut(s) and not needs_the_board(s)]
    out = " ".join(rest + todo).strip()
    return new_title, (out or None)


def objective_status(events: Any) -> Optional[str]:
    """seen / suspected / dropped: the newest objective event, or None."""
    for ev in reversed(list(events or [])):
        status = _STATUS_OF_EVENT.get(str(ev.get("type")))
        if status:
            return status
    return None


def _since(events: Any) -> Any:
    first = next((e for e in events or [] if str(e.get("type")) in _STATUS_OF_EVENT), None)
    return (first or {}).get("at")


def objective_of(doc: Mapping[str, Any]) -> Optional[Dict[str, Any]]:
    """The objective one coaching_topics document holds, or None."""
    plan = doc.get("objective_plan") or {}
    events = doc.get("events") or []
    status = objective_status(events)
    if not plan or plan.get("strand") not in STRANDS or status is None:
        return None
    words = doc.get("objective_words") or {}
    title, what_to_do = words.get("title"), words.get("what_to_do")
    if from_a_letter(doc.get("topic_key"), plan):
        # Read as words shown away from the board; the stored words are not changed.
        title, what_to_do = away_from_board(title, what_to_do)
    return {
        "topic_key": doc.get("topic_key"), "strand": plan["strand"], "status": status,
        "kind": plan.get("kind"), "title": title, "why": words.get("why"),
        "what_to_do": what_to_do, "since": _since(events),
        "evidence": list(plan.get("evidence") or []),
        # Moves in his games where the topic's chance was handled (the
        # coach's reading of new games): progress, never evidence of the gap.
        "progress": list(plan.get("progress") or []),
        "investigate": list(plan.get("investigate") or []),
        "votes": list(plan.get("votes") or []),
        "proposed_by": plan.get("proposed_by"),
        "coach_lead": bool(plan.get("coach_lead")),
        "teach": plan.get("teach"),
        "decide": plan.get("decide"),
        "detector_key": plan.get("detector_key"),
        "reading": plan.get("reading"),
        # His own explanation of how it goes wrong: {"why", "at"} (METHODS).
        "method": plan.get("method"),
        # Scope item 7: an objective with no checking items is "not built";
        # its what_to_do names the smallest thing that would teach it.
        "taught_by": "checking_items" if plan.get("investigate") else "not_built",
    }


def _rank(obj: Mapping[str, Any]) -> tuple:
    """Within a strand: seen before suspected, then the newer one."""
    since = obj.get("since")
    stamp = since.timestamp() if isinstance(since, datetime) else 0.0
    return (obj.get("status") == "seen", stamp)


def _lead_as_repair(lead: Mapping[str, Any]) -> Dict[str, Any]:
    """Today's one objective, read as the Repair strand: it comes from the
    detectors over his games (the focus) or the habit in them, so it is seen."""
    return {
        "topic_key": lead.get("topic_key"), "strand": "repair", "status": "seen",
        "kind": None, "title": lead.get("title"), "why": None,
        "what_to_do": lead.get("what_to_do"), "since": lead.get("since"),
        "evidence": [], "investigate": [], "proposed_by": "code", "taught_by": None,
        "chosen_from": lead.get("chosen_from"),
    }


def _completed_focus_as_retain(done: Mapping[str, Any], games_after: int) -> Dict[str, Any]:
    """A focus marked completed with games played since: whether it held is
    open. 4 of the first 5 coach files (S07, S10, S11, S12) found a
    "completed" focus that did not hold (coordinator, 17 Dec). Suspected and
    `does_not_apply` until games or the coach say more."""
    key = done.get("topic_key")
    return {
        "topic_key": key, "strand": "retain", "status": "suspected",
        "kind": "does_not_apply", "title": objective_title(key), "why": None,
        "what_to_do": None, "since": done.get("closed_at") or done.get("updated_at"),
        "evidence": [], "investigate": [], "proposed_by": "code", "taught_by": None,
        "completed_focus": {"closed_at": done.get("closed_at"), "games_after": games_after},
    }


def objectives_from(lead: Optional[Mapping[str, Any]], topics: Sequence[Mapping[str, Any]],
                    completed: Sequence[Tuple[Mapping[str, Any], int]] = ()) -> Dict[str, Any]:
    """Pure: {"lead": <today's dict>, "strands": {strand: objective or None}}.

    A strand holds the objective coach memory keeps for it (seen before
    suspected, then the newest; dropped ones never). Repair holds the lead
    unless a stored seen Repair objective exists; Retain falls back to a
    completed focus with games after it.
    The lead is passed through untouched (phase 1)."""
    strands: Dict[str, Optional[Dict[str, Any]]] = {s: None for s in STRANDS}
    for doc in topics or ():
        obj = objective_of(doc)
        if not obj or obj["status"] == "dropped":
            continue
        cur = strands[obj["strand"]]
        if cur is None or _rank(obj) > _rank(cur):
            strands[obj["strand"]] = obj
    if lead and lead.get("topic_key"):
        # The lead is seen (it comes from his games), so it holds Repair over a
        # stored objective that is only suspected; a stored seen one keeps it.
        cur = strands["repair"]
        if cur is None or cur.get("status") != "seen":
            strands["repair"] = _lead_as_repair(lead)
    if strands["retain"] is None:
        for done, games_after in completed or ():
            if games_after > 0 and done.get("topic_key"):
                strands["retain"] = _completed_focus_as_retain(done, games_after)
                break
    return {"lead": dict(lead) if lead else None, "strands": strands}


# Completed focus records read for Retain, newest first.
COMPLETED_READ = 10
# Game dates read per student to count games after a completed focus.
GAMES_DATES_READ = 500


async def _completed_with_games(db, user_id: str) -> List[Tuple[Dict[str, Any], int]]:
    """[(completed focus, games played after it)], newest completion first."""
    from services.focus_bridge import COLLECTION as FOCUS, _to_dt

    done = await db[FOCUS].find({"user_id": user_id, "status": "completed"},
                                {"_id": 0, "topic_key": 1, "closed_at": 1, "updated_at": 1}
                                ).to_list(length=COMPLETED_READ)
    if not done:
        return []
    played = [t for g in await db.games.find({"user_id": user_id}, {"_id": 0, "played_at_utc": 1}
                                             ).to_list(length=GAMES_DATES_READ)
              if (t := _to_dt(g.get("played_at_utc")))]
    out = []
    for d in done:
        closed = _to_dt(d.get("closed_at") or d.get("updated_at"))
        out.append((d, sum(1 for t in played if closed and t > closed)))
    floor = datetime.min.replace(tzinfo=timezone.utc)
    out.sort(key=lambda p: _to_dt(p[0].get("closed_at") or p[0].get("updated_at")) or floor, reverse=True)
    return out


async def objectives(db, user_id: str, *, now: Optional[datetime] = None,
                     write: bool = False) -> Dict[str, Any]:
    """The one answer, widened. Never raises.

    {"lead": the week's lead (phase 2, `choose_lead`),
     "lead_today": what `active_objective` returns (the old answer),
     "lead_rule": "coach" when the coach's lead holds, else "today",
     "strands": up to five objectives, one per strand}

    `write`: record an `objective_lead` event when the lead changes, so the
    next change waits a week. Only a student's own visit writes (Home, the
    day card); a read for a page that only shows the lead passes False and
    still sees the held lead."""
    # Today's answer IS active_objective: the one place the old answer
    # comes from.
    today = await active_objective(db, user_id)
    topics: List[Dict[str, Any]] = []
    completed: List[Tuple[Dict[str, Any], int]] = []
    try:
        from services.coaching_relationship import read_topics
        topics = await read_topics(db, user_id)
    except Exception as exc:                                   # noqa: BLE001
        logger.debug("objectives: coach memory unread: %s", exc)
    try:
        completed = await _completed_with_games(db, user_id)
    except Exception as exc:                                   # noqa: BLE001
        logger.debug("objectives: completed focus unread: %s", exc)
    try:
        out = objectives_from(today, topics, completed)
    except Exception as exc:                                   # noqa: BLE001
        logger.debug("objectives: strands failed: %s", exc)
        out = {"lead": today, "strands": {s: None for s in STRANDS}}
    out["lead_today"] = dict(today) if today else None
    try:
        lead, change = choose_lead(today, topics, now or datetime.now(timezone.utc))
    except Exception as exc:                                   # noqa: BLE001
        logger.debug("objectives: lead rule failed: %s", exc)
        lead, change = (dict(today) if today else None), None
    out["lead"] = lead
    out["lead_rule"] = "coach" if (lead or {}).get("chosen_from") == "coach_lead" else "today"
    if write and change:
        try:
            from services import coaching_relationship as cr
            await cr.record(db, user_id, change["topic_key"], "objective_lead", "objectives",
                            now=now, strand=change["strand"])
        except Exception as exc:                               # noqa: BLE001
            logger.debug("objectives: lead not recorded: %s", exc)
    return out


async def lead_objective(db, user_id: str, *, now: Optional[datetime] = None,
                         write: bool = False) -> Optional[Dict[str, Any]]:
    """The week's lead: what a MOVED reader shows (item 10). An unmoved
    reader keeps `active_objective`, the old answer, which is the guard."""
    return (await objectives(db, user_id, now=now, write=write)).get("lead")


# --------------------------------------------------------------------------
# Phase 2: the lead may differ from today's answer
# (9C_scope.md, PHASE 2 signed by Mohit 17 Dec: rule Y plus a guard)
#
# The lead is the coach's lead objective when it is SEEN, or SUSPECTED with
# its checking items ready, AND a built teaching activity reaches it from its
# strand's slot on the day card. Otherwise it is today's answer. It changes
# at most once a week: an `objective_lead` event marks each change.
# A student with no stored objective never gets an event, so for him nothing
# changes.
# --------------------------------------------------------------------------
from datetime import timedelta  # noqa: E402

# Item 11: the slot of the day card a strand's step takes.
STRAND_SLOT = {"repair": "fix", "learn": "new", "retain": "look_back",
               "apply": "play", "develop": "develop"}
LEAD_HOLD = timedelta(days=7)


def coach_lead_of(topics: Sequence[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """The proposer's lead objective (`coach_lead`), newest first, never a
    dropped one."""
    best = None
    for doc in topics or ():
        obj = objective_of(doc)
        if not obj or not obj.get("coach_lead") or obj["status"] == "dropped":
            continue
        if best is None or _rank(obj)[1] > _rank(best)[1]:
            best = obj
    return best


def current_lesson(topics: Sequence[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """The lesson the coach is teaching now, or None: the topic of the newest
    objective_lead event while its objective is still a proposer's lead
    (coach_lead), not dropped, and has an exercise; before any lead event,
    the proposer's lead (coach_lead_of) on the same terms. Pure, no model call.

    The one memory every lesson writer reads before it proposes
    (docs/coach_keeps_its_lesson_scope.md). A new letter may not replace it
    (coach_reading.lead_from_reading); the reading of new games still keeps
    its suspected concerns beside it, logged as behind the lesson."""
    # Only a lesson that can still give an exercise (activity_of): one that
    # cannot is not on his Home (choose_lead lets it go), and a lesson nobody
    # is shown must not block the next letter (coordinator, 23 Dec). Until the
    # scope's fallback exercise (Q3) and end rules (Q1/Q4) exist, running out
    # of exercises ends a lesson in V1.
    ready = clock_practice_ready(topics)
    last = last_lead(topics)
    if last:
        doc = next((d for d in topics or () if d.get("topic_key") == last["topic_key"]), None)
        obj = objective_of(doc) if doc else None
        if obj and obj.get("coach_lead") and obj["status"] != "dropped" and activity_of(obj, ready):
            return obj
    lead = coach_lead_of(topics)
    return lead if lead and activity_of(lead, ready) else None


def held_by_lesson(topics: Sequence[Mapping[str, Any]], topic_key: Any,
                   strand: Any) -> Optional[Dict[str, Any]]:
    """The current lesson when it holds `strand` with another topic, or None
    (no lesson, the same topic, or another strand). A new letter's lesson
    there is not written while it lasts."""
    lesson = current_lesson(topics)
    if not lesson or lesson.get("strand") != strand:
        return None
    from services import coaching_relationship as cr

    if cr.same_topic(lesson.get("topic_key"), topic_key):
        return None
    return lesson


def ready_items(obj: Mapping[str, Any]) -> List[Dict[str, Any]]:
    """Checking items the app can serve (they carry a url), not yet answered."""
    voted = {v.get("item") for v in obj.get("votes") or []}
    return [i for i in obj.get("investigate") or []
            if i.get("url") and (i.get("ref") or {}).get("id") not in voted]


def lesson_idea(obj: Mapping[str, Any]) -> Optional[str]:
    """The map idea that teaches the objective: its own topic
    (lesson:<idea>) or its `teach` pointer."""
    key = str(obj.get("topic_key") or "")
    if key.startswith("lesson:") and _IDEA_RX.match(key.split(":", 1)[1]):
        return key.split(":", 1)[1]
    return ((obj.get("teach") or {}).get("idea")) or None


def clock_linked(obj: Optional[Mapping[str, Any]]) -> bool:
    """The objective is about his clock: the clock note's own topic, or a
    teach pointer to it."""
    obj = obj or {}
    return obj.get("topic_key") == "time_management" or (obj.get("teach") or {}).get("habit") == "clock"


def clock_practice_ready(topics: Sequence[Mapping[str, Any]]) -> int:
    """9H's clock practice is built for him when his time_management topic
    holds kept positions (services/clock_practice.keep). Returns the length
    of one run (0: not built). Read from the topics already in hand, so the
    guard stays pure."""
    from services.clock_practice import DRILL_SIZE, TOPIC

    kept = max((len(d.get("clock_positions") or []) for d in topics or ()
                if d.get("topic_key") == TOPIC), default=0)
    return min(kept, DRILL_SIZE)


def activity_of(obj: Mapping[str, Any], clock_ready: int = 0) -> Optional[Dict[str, Any]]:
    """The built teaching activity for an objective, or None ("not built"):
    its own (_built_activity), then as his explanation says to teach it
    (_method_activity). clock_ready: clock_practice_ready(topics)."""
    return _method_activity(obj, _built_activity(obj, clock_ready), clock_ready)


def _built_activity(obj: Mapping[str, Any], clock_ready: int = 0) -> Optional[Dict[str, Any]]:
    """The built teaching activity for an objective, or None ("not built").

    - suspected: its checking items, when at least one is ready (its
      strand's slot);
    - seen, in this order:
        the lesson of a map idea the day card can open (a theme drill, a
        First Steps class, a skill-tree lesson), in its strand's slot;
        the Develop row kind its teach pointer names, in the develop slot.
    The slot must exist on the day card.

    A clock objective with no lesson is never taught by the clock note:
    the note finds the problem, and teaching it needs practice, feedback and
    then a game review (Mohit, 17 Dec). It stays named, not led, until clock
    practice (9H) holds positions for him (clock_ready)."""
    from services import daily_plan as dp

    slot = STRAND_SLOT.get(str(obj.get("strand")))
    if obj.get("status") == "seen":
        develop = (obj.get("teach") or {}).get("develop")
        if develop:
            ok = develop in dp.DEVELOP_KINDS and "develop" in dp.SLOT_ORDER
            return {"slot": "develop", "kind": "develop", "develop": develop} if ok else None
        if clock_linked(obj) and not lesson_idea(obj):
            # 9H: the clock is taught by clock practice (positions from his
            # own games, safe and fast), once it has positions for him.
            if clock_ready and "develop" in dp.SLOT_ORDER:
                return clock_activity(clock_ready)
            return None
    if slot not in dp.SLOT_ORDER:
        return None
    if obj.get("status") == "suspected":
        items = ready_items(obj)
        if not items:
            return None
        return {"slot": slot, "kind": "checking_items",
                "items": [{"id": i["ref"]["id"], "url": i["url"]} for i in items],
                "of": sum(1 for i in obj.get("investigate") or [] if i.get("url"))}
    if obj.get("status") != "seen":
        return None
    idea = lesson_idea(obj)
    if idea and dp.idea_has_task(idea):
        return {"slot": slot, "kind": "lesson", "idea": idea}
    return None


def _method_activity(obj: Mapping[str, Any], current: Optional[Dict[str, Any]],
                     clock_ready: int = 0) -> Optional[Dict[str, Any]]:
    """A seen objective's activity after his explanation (`method`): the
    Develop kind the method is taught with (METHOD_DEVELOP), else the
    current one, marked with the method so the card says why. Only an
    objective that is already taught changes how: one with nothing built
    stays not built, so the lead never moves because of what he said."""
    from services import daily_plan as dp

    why = (obj.get("method") or {}).get("why") if obj.get("status") == "seen" else None
    if not current or why not in METHODS:
        return current
    # When he said it: a Develop row already done this week comes back once
    # after a newer explanation (daily_plan.objective_task, 9G-R148 gate).
    said_at = (obj.get("method") or {}).get("at")
    if why == "clock" and clock_ready and "develop" in dp.SLOT_ORDER:
        return {**clock_activity(clock_ready, why), "said_at": said_at}
    develop = METHOD_DEVELOP.get(why)
    if develop and develop in dp.DEVELOP_KINDS and "develop" in dp.SLOT_ORDER:
        if current.get("kind") == "develop" and current.get("develop") == develop:
            return {**current, "method": why, "said_at": said_at}
        return {"slot": "develop", "kind": "develop", "develop": develop, "method": why, "said_at": said_at}
    return {**current, "method": why, "said_at": said_at}


async def set_method(db, user_id: str, topic_key: str, why: str, *, now: Optional[datetime] = None) -> bool:
    """Keep how he says the objective goes wrong (METHODS). The status, the
    kind and the lead stay. False when nothing changed."""
    from services import coaching_relationship as cr

    if why not in METHODS:
        raise ObjectiveRefused(f"bad method: {why!r}")
    doc = await db[cr.COLLECTION].find_one({"user_id": user_id, "topic_key": topic_key},
                                           {"_id": 0, "events": 1, "objective_plan": 1})
    obj = objective_of(doc or {})
    if not obj or obj["status"] == "dropped" or (obj.get("method") or {}).get("why") == why:
        return False
    await db[cr.COLLECTION].update_one({"user_id": user_id, "topic_key": topic_key}, {"$set": {
        "objective_plan.method": {"why": why, "at": now or datetime.now(timezone.utc)}}})
    return True


def _as_lead(obj: Mapping[str, Any], activity: Mapping[str, Any]) -> Dict[str, Any]:
    """The coach's objective in the lead's shape (the keys every reader of
    `active_objective` uses), plus what the day card needs."""
    return {"topic_key": obj.get("topic_key"), "what_to_do": obj.get("what_to_do") or "",
            "title": obj.get("title"), "since": obj.get("since"), "chosen_from": "coach_lead",
            "strand": obj.get("strand"), "status": obj.get("status"), "kind": obj.get("kind"),
            "why": obj.get("why"), "activity": dict(activity),
            "detector_key": obj.get("detector_key")}


def last_lead(topics: Sequence[Mapping[str, Any]]) -> Optional[Dict[str, Any]]:
    """The newest objective_lead event: {"topic_key", "at"}, or None."""
    best = None
    for doc in topics or ():
        for ev in doc.get("events") or []:
            if ev.get("type") != "objective_lead" or not isinstance(ev.get("at"), datetime):
                continue
            if best is None or _aware(ev["at"]) > best["at"]:
                best = {"topic_key": doc.get("topic_key"), "at": _aware(ev["at"])}
    return best


def _aware(t: datetime) -> datetime:
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def choose_lead(today: Optional[Mapping[str, Any]], topics: Sequence[Mapping[str, Any]],
                now: datetime) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, str]]]:
    """Pure: (the week's lead, the change to record or None). A lead that is
    today's answer (no stored objective leads) carries the activity his own
    explanation asks for, if he gave one on its topic (_with_lead_method)."""
    lead, change = _choose_lead(today, topics, now)
    if lead and lead.get("chosen_from") != "coach_lead":
        lead = _with_lead_method(lead, topics)
    return lead, change


# The field an explanation writes on the topic document of a lead that has no
# stored objective (S11's shape: the lead comes from focus). Not a store: one
# field on the coach-memory document the talk already wrote.
LEAD_METHOD_FIELD = "lead_method"


def _with_lead_method(lead: Dict[str, Any], topics: Sequence[Mapping[str, Any]]) -> Dict[str, Any]:
    """Today's answer, with the Develop kind his explanation of a move on its
    topic is taught with (METHOD_DEVELOP), newest explanation first. The lead
    topic stays; the clock gets clock practice once it is ready for him;
    without such an explanation the lead is returned as it was."""
    from services import coaching_relationship as cr
    from services import daily_plan as dp

    said = [d.get(LEAD_METHOD_FIELD) for d in topics or ()
            if cr.same_topic(d.get("topic_key"), lead.get("topic_key"))
            and (d.get(LEAD_METHOD_FIELD) or {}).get("why") in METHODS]
    if not said:
        return lead
    newest = max(said, key=lambda m: _aware(m["at"]).timestamp() if isinstance(m.get("at"), datetime) else 0.0)
    run = clock_practice_ready(topics)
    if newest["why"] == "clock" and run and "develop" in dp.SLOT_ORDER:
        return {**lead, "activity": {**clock_activity(run, "clock"), "said_at": newest.get("at")}}
    develop = METHOD_DEVELOP.get(newest["why"])
    if not develop or develop not in dp.DEVELOP_KINDS or "develop" not in dp.SLOT_ORDER:
        return lead
    return {**lead, "activity": {"slot": "develop", "kind": "develop", "develop": develop,
                                 "method": newest["why"], "said_at": newest.get("at")}}


async def set_lead_method(db, user_id: str, topic_key: str, why: str, *,
                          now: Optional[datetime] = None) -> bool:
    """Keep his explanation on the topic document of a lead with no stored
    objective. Only an existing document (the talk wrote it). False when
    nothing changed."""
    from services import coaching_relationship as cr

    if why not in METHODS:
        raise ObjectiveRefused(f"bad method: {why!r}")
    doc = await db[cr.COLLECTION].find_one({"user_id": user_id, "topic_key": topic_key},
                                           {"_id": 0, "topic_key": 1, LEAD_METHOD_FIELD: 1})
    if not doc or (doc.get(LEAD_METHOD_FIELD) or {}).get("why") == why:
        return False
    await db[cr.COLLECTION].update_one({"user_id": user_id, "topic_key": topic_key}, {"$set": {
        LEAD_METHOD_FIELD: {"why": why, "at": now or datetime.now(timezone.utc)}}})
    return True


def _choose_lead(today: Optional[Mapping[str, Any]], topics: Sequence[Mapping[str, Any]],
                 now: datetime) -> Tuple[Optional[Dict[str, Any]], Optional[Dict[str, str]]]:
    """Pure: (the week's lead, the change to record or None).

    Rule Y plus the guard, then the week: a lead named less than LEAD_HOLD
    ago stays while it still holds. It is let go early only when it no
    longer holds (dropped, or its activity is gone), because keeping an
    objective the evidence dropped would be teaching the wrong thing."""
    today = dict(today) if today else None
    has_objectives = any(objective_of(d) for d in topics or ())
    coach = coach_lead_of(topics)
    ready = clock_practice_ready(topics)
    act = activity_of(coach, ready) if coach else None
    target = _as_lead(coach, act) if (coach and act) else today
    if not has_objectives:
        return today, None
    last = last_lead(topics)
    target_key = (target or {}).get("topic_key")
    if last and last["topic_key"] != target_key and _aware(now) - last["at"] < LEAD_HOLD:
        if today and last["topic_key"] == today.get("topic_key"):
            return today, None
        held = next((objective_of(d) for d in topics or () if d.get("topic_key") == last["topic_key"]), None)
        held_act = activity_of(held, ready) if held and held["status"] != "dropped" else None
        if held and held_act:
            return _as_lead(held, held_act), None
    if not target_key or (last and last["topic_key"] == target_key):
        return target, None
    if not last and target is today:
        # Nothing was ever led by a stored objective, and nothing changes now.
        return target, None
    strand = (target or {}).get("strand") or "repair"
    return target, {"topic_key": target_key, "strand": strand}


# --------------------------------------------------------------------------
# The one writer
# --------------------------------------------------------------------------
class ObjectiveRefused(ValueError):
    """The objective was not written; the message says why."""


def _check_words(words: Mapping[str, Any], claims: Sequence[Mapping[str, Any]]) -> Dict[str, str]:
    from services.board_claims import check

    out: Dict[str, str] = {}
    for field in WORD_FIELDS:
        text = str(words.get(field) or "").strip()
        if len(text) > WORD_MAX:
            raise ObjectiveRefused(f"{field} is longer than {WORD_MAX} characters")
        if _SCORE_RX.search(text):
            raise ObjectiveRefused(f"{field} carries a score; words never do")
        if text:
            out[field] = text
    if not out.get("title"):
        raise ObjectiveRefused("an objective needs a title")
    types = {str((c or {}).get("type")) for c in claims or ()}
    for field, text in out.items():
        if _VERDICT_RX.search(text):
            raise ObjectiveRefused(f"{field} judges the position; no engine check backs it")
        if _MATERIAL_RX.search(text) and not types & set(_MATERIAL_CLAIMS):
            raise ObjectiveRefused(f"{field} claims material with no line_gain or captures claim")
        if _MATE_RX.search(text) and not types & set(_MATE_CLAIMS):
            raise ObjectiveRefused(f"{field} claims mate with no mates or mate_in_two claim")
    played: set = set()
    for claim in claims or ():
        ok, detail = check(dict(claim))
        if not ok:
            raise ObjectiveRefused(f"chess claim failed: {detail}")
        for mv in [claim.get("move")] + list(claim.get("line") or []):
            if mv:
                played.add(str(mv).split()[0].rstrip("+#"))
    for field, text in out.items():
        for san in _SAN_RX.findall(text):
            if san.rstrip("+#") not in played:
                raise ObjectiveRefused(f"{field} names {san}, which no checked claim plays")
    return out


def _clean_refs(refs: Any, what: str) -> List[Dict[str, str]]:
    from services.coaching_relationship import REF_KINDS

    out = []
    for r in refs or ():
        kind, rid = str((r or {}).get("kind") or ""), str((r or {}).get("id") or "")
        if kind not in REF_KINDS or not rid or len(rid) > 200:
            raise ObjectiveRefused(f"bad {what} ref: {r!r}")
        out.append({"kind": kind, "id": rid})
    return out


# The curriculum-map idea a checking item tests ("skill:endgame_philidor").
# When the objective is confirmed, the ideas of the items he missed go to the
# picker as missed (daily_plan.objective_picks; agreed with 9D, 17 Dec).
_IDEA_RX = re.compile(r"^(?:theme|skill|steps):[a-z0-9_]{1,80}$")


def _clean_investigate(items: Any) -> List[Dict[str, Any]]:
    out = []
    for it in items or ():
        ref = _clean_refs([(it or {}).get("ref")], "investigate")[0]
        votes = {k: (it or {}).get(k) for k in ("if_right", "if_wrong")}
        for k, v in votes.items():
            if v is not None and v not in _VOTES:
                raise ObjectiveRefused(f"{k} must be confirm, drop or empty, not {v!r}")
        item = {"ref": ref, **votes}
        idea = (it or {}).get("idea")
        if idea is not None:
            if not _IDEA_RX.match(str(idea)):
                raise ObjectiveRefused(f"bad idea id: {idea!r}")
            item["idea"] = str(idea)
        url = (it or {}).get("url")
        if url is not None:
            # Where the app serves this item (phase 2: an item with a page is
            # "ready", and the day card links it). A path on this site only.
            if not _URL_RX.match(str(url)):
                raise ObjectiveRefused(f"bad item url: {url!r}")
            item["url"] = str(url)
        out.append(item)
    return out


_URL_RX = re.compile(r"^/(?!/)[A-Za-z0-9_\-./?=&%:,]{0,300}$")


TEACH_HABITS = ("clock",)


def _clean_teach(teach: Any) -> Optional[Dict[str, str]]:
    """The built activity that teaches an objective whose topic does not name
    one (a need:). One of:
      {"idea": <map idea id>}           a lesson on the day card
      {"develop": "calculation"|"probe"} the day card's Develop row
      {"habit": "clock"}                links the objective to the clock note;
                                        the note names the problem, it does
                                        not teach it (activity_of)
    Checked against what exists when the lead is chosen, not here."""
    if not teach:
        return None
    teach = dict(teach)
    if "develop" in teach:
        kind = str(teach.get("develop") or "")
        if not re.match(r"^[a-z_]{1,30}$", kind):
            raise ObjectiveRefused(f"bad teach develop: {kind!r}")
        return {"develop": kind}
    if "habit" in teach:
        habit = str(teach.get("habit") or "")
        if habit not in TEACH_HABITS:
            raise ObjectiveRefused(f"bad teach habit: {habit!r}")
        return {"habit": habit}
    idea = str(teach.get("idea") or "")
    if not _IDEA_RX.match(idea):
        raise ObjectiveRefused(f"bad teach idea: {idea!r}")
    return {"idea": idea}


def _clean_decide(decide: Any) -> Optional[Dict[str, int]]:
    """The objective's own rule: how many votes confirm it, how many drop it.
    None: answers never move it on their own."""
    if not decide:
        return None
    out = {}
    for k in ("confirm_at", "drop_at"):
        v = decide.get(k)
        if not isinstance(v, int) or v < 1:
            raise ObjectiveRefused(f"decide.{k} must be a whole number of at least 1")
        out[k] = v
    return out


async def write_objective(db, user_id: str, topic_key: str, *, strand: str, status: str,
                          words: Mapping[str, Any], proposed_by: str,
                          kind: Optional[str] = None,
                          evidence: Sequence[Mapping[str, Any]] = (),
                          investigate: Sequence[Mapping[str, Any]] = (),
                          decide: Optional[Mapping[str, Any]] = None,
                          claims: Sequence[Mapping[str, Any]] = (),
                          lead: bool = False,
                          teach: Optional[Mapping[str, Any]] = None,
                          reading: Optional[str] = None,
                          now: Optional[datetime] = None) -> Dict[str, Any]:
    """Write one objective. The ONLY writer of objective_words / objective_plan.

    Refuses (raises ObjectiveRefused, writes nothing) when:
      - the topic, strand, status, kind or proposer is outside the vocabulary;
      - an AI reading proposes anything but `suspected` (only games and
        answers make an objective seen);
      - `seen` comes with no game move as evidence;
      - a suspected objective has no kind (what kind of gap decides which
        evidence may move it);
      - a chess claim fails the board check, the words name a piece move no
        checked claim plays, or the words carry a score;
      - the words say a move wins material or mates with no board claim that
        proves it, or judge a position winning or lost (an engine judgement:
        no engine check is built into the writer in phase 1a).
    Writing the same status again adds no event. Returns the objective."""
    from services import coaching_relationship as cr

    checked_words, plan = check_objective(
        topic_key, strand=strand, status=status, words=words, proposed_by=proposed_by, kind=kind,
        evidence=evidence, investigate=investigate, decide=decide, claims=claims,
        lead=lead, teach=teach, reading=reading)
    now = now or datetime.now(timezone.utc)
    plan["evidence"] = await normal_move_refs(db, user_id, plan["evidence"])
    key = await detector_key_for(db, user_id, {**plan, "topic_key": topic_key})
    if key:
        plan["detector_key"] = key
    doc = await db[cr.COLLECTION].find_one({"user_id": user_id, "topic_key": topic_key},
                                           {"_id": 0, "events": 1, "objective_plan": 1})
    before = objective_status((doc or {}).get("events"))
    if before != status:
        await cr.record(db, user_id, topic_key, _EVENT_OF_STATUS[status], "objectives",
                        now=now, strand=strand, kind=kind)
    plan["votes"] = list(((doc or {}).get("objective_plan") or {}).get("votes") or []) \
        if before == status else []
    # Progress is what his games showed, and the method what he said,
    # whoever rewrites the words.
    kept = list(((doc or {}).get("objective_plan") or {}).get("progress") or [])
    if kept:
        plan["progress"] = kept
    said = ((doc or {}).get("objective_plan") or {}).get("method")
    if said:
        plan["method"] = said
    await db[cr.COLLECTION].update_one({"user_id": user_id, "topic_key": topic_key},
                                       {"$set": {"objective_words": checked_words, "objective_plan": plan}})
    got = await db[cr.COLLECTION].find_one({"user_id": user_id, "topic_key": topic_key}, {"_id": 0})
    return objective_of(got or {}) or {}


def check_objective(topic_key: str, *, strand: str, status: str, words: Mapping[str, Any],
                    proposed_by: str, kind: Optional[str] = None,
                    evidence: Sequence[Mapping[str, Any]] = (),
                    investigate: Sequence[Mapping[str, Any]] = (),
                    decide: Optional[Mapping[str, Any]] = None,
                    claims: Sequence[Mapping[str, Any]] = (),
                    lead: bool = False,
                    teach: Optional[Mapping[str, Any]] = None,
                    reading: Optional[str] = None) -> Tuple[Dict[str, str], Dict[str, Any]]:
    """Every refusal of write_objective, with no I/O: (words, plan) or
    ObjectiveRefused. The loader's dry run calls this, so a dry run refuses
    exactly what a write would."""
    from services import coaching_relationship as cr

    if not cr.valid_topic(topic_key):
        raise ObjectiveRefused(f"bad topic key: {topic_key!r}")
    if strand not in STRANDS:
        raise ObjectiveRefused(f"bad strand: {strand!r}")
    if status not in ("seen", "suspected"):
        raise ObjectiveRefused("a new objective is seen or suspected")
    if proposed_by not in PROPOSERS:
        raise ObjectiveRefused(f"bad proposer: {proposed_by!r}")
    if kind is not None and kind not in OBJECTIVE_KINDS:
        raise ObjectiveRefused(f"bad kind: {kind!r}")
    if proposed_by == "ai_reading" and status != "suspected":
        raise ObjectiveRefused("an AI reading only ever proposes a suspected objective")
    if status == "suspected" and kind is None:
        raise ObjectiveRefused("a suspected objective states its kind")
    if reading is not None and reading not in READINGS:
        raise ObjectiveRefused(f"bad reading: {reading!r}")
    refs = _clean_refs(evidence, "evidence")
    if status == "seen" and not any(r["kind"] == "game_move" for r in refs):
        raise ObjectiveRefused("seen needs a game move as evidence")
    checked_words = _check_words(words, claims)
    items = _clean_investigate(investigate)
    plan = {"strand": strand, "kind": kind, "evidence": refs,
            "investigate": items,
            # Flat, so "which objective is this answer a checking item of"
            # is one indexed equality match on the array.
            "investigate_ids": [i["ref"]["id"] for i in items],
            "decide": _clean_decide(decide),
            "votes": [], "proposed_by": proposed_by, "claims_checked": len(list(claims or ()))}
    if lead:
        # The proposer's lead objective (the coach pass names one per student).
        plan["coach_lead"] = True
    taught = _clean_teach(teach)
    if taught:
        plan["teach"] = taught
    if reading:
        plan["reading"] = reading
    return checked_words, plan


# --------------------------------------------------------------------------
# Two narrow changes that touch no words (9C phase 2, the coach's reading):
# more evidence, and a changed kind. Neither carries chess, so neither needs
# the board checks; both keep everything else the objective holds.
# --------------------------------------------------------------------------
PLAN_REF_FIELDS = ("evidence", "progress")


async def add_evidence(db, user_id: str, topic_key: str, refs: Sequence[Mapping[str, Any]],
                       field: str = "evidence") -> int:
    """Add evidence pointers to a stored objective. Returns how many were new.
    `field="progress"`: moves where his games handled the topic's chance (the
    coach's reading of new games), kept apart from the evidence of the gap and
    never read for the detector key."""
    from services import coaching_relationship as cr

    if field not in PLAN_REF_FIELDS:
        raise ObjectiveRefused(f"bad field: {field!r}")
    clean = _clean_refs(refs, field)
    doc = await db[cr.COLLECTION].find_one({"user_id": user_id, "topic_key": topic_key},
                                           {"_id": 0, "objective_plan": 1})
    plan = (doc or {}).get("objective_plan")
    if not plan:
        return 0
    stored = list(plan.get(field) or [])
    # One normalising pass over old and new, so a move written once as a ply
    # and once as a move number is one move (and old ids are rewritten).
    both = await normal_move_refs(db, user_id, stored + clean)
    have_list = both[:len(stored)]
    have = {(r.get("kind"), r.get("id")) for r in have_list}
    new: List[Dict[str, str]] = []
    for r in both[len(stored):]:
        if (r["kind"], r["id"]) not in have:
            have.add((r["kind"], r["id"]))
            new.append(r)
    if new or have_list != stored:
        kept = have_list + new
        if field == "progress":
            await db[cr.COLLECTION].update_one({"user_id": user_id, "topic_key": topic_key},
                                               {"$set": {"objective_plan.progress": kept}})
            return len(new)
        key = await detector_key_for(db, user_id, {**plan, "evidence": kept, "topic_key": topic_key})
        await db[cr.COLLECTION].update_one({"user_id": user_id, "topic_key": topic_key},
                                           {"$set": {"objective_plan.evidence": kept,
                                                     "objective_plan.detector_key": key}})
    return len(new)


# --------------------------------------------------------------------------
# One id for a move in the evidence (S11 journey, 17 Dec: "G-S11-02:37", a
# coach-memory ply, sat next to "G-S11-11:m32", a move number).
#   <game_id>:m<move number><w|b>      e.g. "G-S11-11:m32w"
# The move number and the colour, because move_observations' own ply is
# swapped (White 2N, Black 2N-1; move_observation_deriver) and kept as a key:
# a ply means different moves to different readers. The writer normalises
# every game_move ref it stores.
# --------------------------------------------------------------------------
_MOVE_ID_RX = re.compile(r"^(?P<game>.+):(?P<m>m?)(?P<n>\d{1,3})(?P<c>[wb]?)$")


def move_ref_id(game_id: Any, move_number: Any, color: Any) -> Optional[str]:
    """"<game_id>:m<N><w|b>", or None without a game, a move number or a colour."""
    side = {"white": "w", "black": "b", "w": "w", "b": "b"}.get(str(color or "").lower())
    try:
        n = int(move_number)
    except (TypeError, ValueError):
        return None
    if not game_id or not side or n < 1:
        return None
    return f"{game_id}:m{n}{side}"


def parse_move_id(rid: Any) -> Optional[Dict[str, Any]]:
    """{"game_id", "move_number", "color"} of a normalised id, else None."""
    m = _MOVE_ID_RX.match(str(rid or ""))
    if not m or not m.group("m") or not m.group("c"):
        return None
    return {"game_id": m.group("game"), "move_number": int(m.group("n")),
            "color": "white" if m.group("c") == "w" else "black"}


async def normal_move_refs(db, user_id: str, refs: Sequence[Mapping[str, Any]]) -> List[Dict[str, str]]:
    """The refs with every game_move id in the one form (move_ref_id).

    - "G:m32w": kept;
    - "G:m32": a move number; the colour is his in that game (games.user_color);
    - "G:37": a coach-memory ply (move_ref, from a move_observations row); the
      row with that ply gives the move number and colour.
    An id that cannot be resolved is kept as it was: nothing is guessed.
    At most two indexed reads. Never raises."""
    out = [dict(r) for r in refs or ()]
    todo = []
    for i, r in enumerate(out):
        if r.get("kind") != "game_move" or parse_move_id(r.get("id")):
            continue
        m = _MOVE_ID_RX.match(str(r.get("id") or ""))
        if m:
            todo.append((i, m.group("game"), bool(m.group("m")), int(m.group("n"))))
    if not todo:
        return out
    try:
        games = sorted({g for _, g, _, _ in todo})
        colours = {g.get("game_id"): g.get("user_color") async for g in db.games.find(
            {"user_id": user_id, "game_id": {"$in": games}}, {"_id": 0, "game_id": 1, "user_color": 1})}
        plies = sorted({n for _, _, is_move, n in todo if not is_move})
        rows = {}
        if plies:
            async for row in db.move_observations.find(
                    {"user_id": user_id, "game_id": {"$in": games}, "ply": {"$in": plies}},
                    {"_id": 0, "game_id": 1, "ply": 1, "move_number": 1, "color": 1}):
                rows[(row.get("game_id"), row.get("ply"))] = row
    except Exception as exc:                                   # noqa: BLE001
        logger.debug("objectives: move ids not normalised: %s", exc)
        return out
    for i, game, is_move, n in todo:
        if is_move:
            rid = move_ref_id(game, n, colours.get(game))
        else:
            row = rows.get((game, n)) or {}
            rid = move_ref_id(game, row.get("move_number"), row.get("color") or colours.get(game))
        if rid:
            out[i]["id"] = rid
    return out


# --------------------------------------------------------------------------
# The detector key (9C phase 2 (b), approved 17 Dec): what Game Review
# boosts on when the coach's objective leads. Read once, when the evidence
# is written; never at review time.
# --------------------------------------------------------------------------
# A key needs this many of the objective's game moves to carry it, and more
# than half of them. One move is an example, not a pattern: on the 11-student
# copy every stored objective has one move, and S03's clock objective's one
# move carries a missed mate, which is not what that objective is about.
DETECTOR_KEY_MIN_MOVES = 2
_KEY_PART_RX = re.compile(r"^[a-z0-9_]{1,60}$")


def detector_key_of_row(row: Mapping[str, Any]) -> Optional[str]:
    """The detector topic one move_observations row carries:
    "<missed_pattern>:<subtype>" ("piece_safety:simple_hang"), the pattern
    alone when there is no subtype, or None. Game Review matches it when
    every word of it is in a chapter's concept or quality id."""
    pattern, sub = str(row.get("missed_pattern") or ""), str(row.get("subtype") or "")
    if not _KEY_PART_RX.match(pattern):
        return None
    return f"{pattern}:{sub}" if _KEY_PART_RX.match(sub) else pattern


async def detector_key_for(db, user_id: str, plan: Mapping[str, Any]) -> Optional[str]:
    """The detector topic most of the objective's game moves carry, or None.

    None for a clock objective (its topic is time, never a detector), with
    fewer than DETECTOR_KEY_MIN_MOVES moves carrying one key, or when no key
    is on more than half of the moves. One read on move_observations'
    (game_id, move_number) index. Never raises: no key only means Game Review
    gives no focus boost."""
    if clock_linked({"teach": plan.get("teach"), "topic_key": plan.get("topic_key")}):
        return None
    moves = []
    for ref in plan.get("evidence") or ():
        # A move number is enough here (the colour is his): an id the writer
        # could not give a colour still names its move.
        m = _MOVE_ID_RX.match(str(ref.get("id") or "")) if ref.get("kind") == "game_move" else None
        if m and m.group("m"):
            moves.append((m.group("game"), int(m.group("n"))))
    if len(moves) < DETECTOR_KEY_MIN_MOVES:
        return None
    try:
        rows = await db.move_observations.find(
            {"user_id": user_id, "game_id": {"$in": sorted({g for g, _ in moves})},
             "move_number": {"$in": sorted({n for _, n in moves})}},
            {"_id": 0, "game_id": 1, "move_number": 1, "missed_pattern": 1, "subtype": 1,
             "deriver_identity.dependencies.cognitive_gap_subtypes": 1},
        ).to_list(None)
        from services.cognitive_gap_subtypes import without_unbacked_king_labels

        rows = without_unbacked_king_labels(rows)
    except Exception as exc:                                   # noqa: BLE001
        logger.debug("objectives: detector key unread: %s", exc)
        return None
    by_move = {(r.get("game_id"), r.get("move_number")): r for r in rows}
    counts: Dict[str, int] = {}
    for mv in set(moves):
        key = detector_key_of_row(by_move.get(mv) or {})
        if key:
            counts[key] = counts.get(key, 0) + 1
    if not counts:
        return None
    key, n = max(sorted(counts.items()), key=lambda kv: kv[1])
    if n < DETECTOR_KEY_MIN_MOVES or n * 2 <= len(set(moves)):
        return None
    return key


async def change_kind(db, user_id: str, topic_key: str, kind: str, *,
                      surface: str = "objectives", now: Optional[datetime] = None) -> bool:
    """Change what KIND of gap an objective is (does_not_know -> does_not_apply
    after "I saw it but had 40 seconds"). The status stays; one event with
    the new kind keeps the history. False when nothing changed."""
    from services import coaching_relationship as cr

    if kind not in OBJECTIVE_KINDS:
        raise ObjectiveRefused(f"bad kind: {kind!r}")
    doc = await db[cr.COLLECTION].find_one({"user_id": user_id, "topic_key": topic_key},
                                           {"_id": 0, "events": 1, "objective_plan": 1})
    obj = objective_of(doc or {})
    if not obj or obj["status"] == "dropped" or obj.get("kind") == kind:
        return False
    await cr.record(db, user_id, topic_key, _EVENT_OF_STATUS[obj["status"]], surface,
                    now=now or datetime.now(timezone.utc), strand=obj["strand"], kind=kind)
    await db[cr.COLLECTION].update_one({"user_id": user_id, "topic_key": topic_key},
                                       {"$set": {"objective_plan.kind": kind}})
    return True


# --------------------------------------------------------------------------
# Moving a suspected objective
# --------------------------------------------------------------------------
async def _move_to(db, user_id: str, doc: Mapping[str, Any], status: str, now: datetime) -> None:
    from services import coaching_relationship as cr

    plan = doc.get("objective_plan") or {}
    await cr.record(db, user_id, str(doc["topic_key"]), _EVENT_OF_STATUS[status], "objectives",
                    now=now, strand=plan.get("strand"), kind=plan.get("kind"))


async def answer_voted(db, user_id: str, item_id: Any, correct: Optional[bool], help_state: Any,
                       now: Optional[datetime] = None) -> List[str]:
    """After answer_memory.record_answer: if this item is a checking item of
    a suspected `does_not_know` objective, count the vote, and move the
    objective when its own `decide` rule is met. Only an answer measured as
    alone (help "none") votes; the first answer to an item is the only one
    that counts. Returns the topics moved. Never raises."""
    moved: List[str] = []
    try:
        from services import coaching_relationship as cr

        if correct is None or help_state != "none" or not item_id:
            return moved
        now = now or datetime.now(timezone.utc)
        item = str(item_id)[:200]
        async for doc in db[cr.COLLECTION].find(
                {"user_id": user_id, "objective_plan.investigate_ids": item},
                {"_id": 0, "topic_key": 1, "events": 1, "objective_plan": 1}):
            plan = doc.get("objective_plan") or {}
            if objective_status(doc.get("events")) != "suspected" or plan.get("kind") not in _ANSWERS_VOTE_FOR:
                continue
            if any(v.get("item") == item for v in plan.get("votes") or []):
                continue                                     # a retry is not a fresh answer
            spec = next((i for i in plan.get("investigate") or [] if i["ref"]["id"] == item), {})
            vote = spec.get("if_right") if correct else spec.get("if_wrong")
            kept = list(plan.get("votes") or []) + [{"item": item, "vote": vote, "at": now}]
            await db[cr.COLLECTION].update_one(
                {"user_id": user_id, "topic_key": doc["topic_key"]},
                {"$set": {"objective_plan.votes": kept}})
            votes = [v.get("vote") for v in kept]
            decide = plan.get("decide") or {}
            if decide and votes.count("confirm") >= decide["confirm_at"]:
                await _move_to(db, user_id, doc, "seen", now)
                moved.append(str(doc["topic_key"]))
            elif decide and votes.count("drop") >= decide["drop_at"]:
                await _move_to(db, user_id, doc, "dropped", now)
                moved.append(str(doc["topic_key"]))
    except Exception:                                          # noqa: BLE001
        logger.exception("objective vote not kept for %s", user_id)
    return moved


async def games_voted(db, user_id: str, topic_key: str, verdict: Mapping[str, Any],
                      now: Optional[datetime] = None) -> Optional[str]:
    """After a watchlist check: a suspected objective about noticing or
    applying becomes seen when the games repeat the mistake, and dropped when
    the watchlist calls it resolved. The watchlist's own verdicts
    (coaching_relationship.judge), no new numbers. Never raises."""
    try:
        from services import coaching_relationship as cr

        doc = await db[cr.COLLECTION].find_one({"user_id": user_id, "topic_key": topic_key},
                                               {"_id": 0, "topic_key": 1, "events": 1, "objective_plan": 1})
        plan = (doc or {}).get("objective_plan") or {}
        if not doc or objective_status(doc.get("events")) != "suspected" or plan.get("kind") not in _GAMES_VOTE_FOR:
            return None
        status = {"repeated": "seen", "resolved": "dropped"}.get(str(verdict.get("verdict")))
        if status:
            await _move_to(db, user_id, doc, status, now or datetime.now(timezone.utc))
        return status
    except Exception:                                          # noqa: BLE001
        logger.exception("objective not moved by games for %s", user_id)
        return None
