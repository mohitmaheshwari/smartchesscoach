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
from typing import Any, Dict, Mapping, Optional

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
        taught = out.get("teaching") or {}
        own_title = taught.get("title") if taught.get("kind") == "next_idea" else None
        out["title"] = own_title or objective_title(
            out.get("topic_key"), out.get("habit_label"))
    return out


def _resolve(
    focus: Optional[Mapping[str, Any]],
    game_read: Optional[Mapping[str, Any]],
) -> Optional[Dict[str, Any]]:
    """The precedence, with no I/O. `focus` and `game_read` are already read.

    Returns None when there is nothing to work on, which is honest: inventing
    an objective is worse than having none.

    Order, and the reason for each step:

    0. The principle the focus teaches. The lesson, Home, Progress and Play
       with Coach must all say the same one sentence, or the student hears
       two coaches.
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

    teaching = (focus or {}).get("teaching")
    if topic and teaching and teaching.get("principle"):
        same = _same_practice_objective(topic, habit_practice)
        weakness = teaching.get("kind") != "next_idea"
        return {
            "topic_key": topic,
            "what_to_do": teaching["principle"],
            "since": started,
            # His own examples belong under a weakness. Under the next idea
            # they would read as proof that he is bad at it.
            "from_game_read": False,
            "habit_label": habit.get("label") if (same and weakness) else None,
            "chosen_from": "principle",
            "teaching": dict(teaching),
        }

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


# What the diagnostic asks about -> the objective it belongs to, where there is
# one. Anything else keeps its own name and simply has nothing to practise here.
_DIAGNOSTIC_TOPICS = {
    "piece_safety": "piece_safety", "threat_response": "king_safety", "king_safety": "king_safety",
    "fork": "missed_tactic", "pin": "missed_tactic", "skewer": "missed_tactic",
    "discovered_attack": "missed_tactic", "mate_patterns": "missed_tactic", "tactics": "missed_tactic",
}


async def _from_diagnostic(db, user_id: str) -> Optional[Dict[str, Any]]:
    """What the diagnostic found, for a student whose games can't say yet.

    Only a weakness they showed more than once, at their own level
    (services/diagnostic_reader.py), and only one we have something to teach it
    with (services/diagnostic_teaching.py). Once there are games, games lead.
    """
    try:
        from services import diagnostic_teaching
        from services.diagnostic_reader import GAMES_LEAD_AT, load_diagnostic_reading

        games = await db.games.count_documents({"user_id": user_id, "is_analyzed": True}, limit=GAMES_LEAD_AT)
        if games >= GAMES_LEAD_AT:
            return None
        reading = await load_diagnostic_reading(db, user_id, analyzed_games=games)
        found = await diagnostic_teaching.pick(db, user_id, reading)
        if not found:
            return None
        idea = str(found.get("idea") or "")
        return {"topic_key": _DIAGNOSTIC_TOPICS.get(idea, idea), "title": found.get("name"),
                "what_to_do": found.get("say"), "since": None, "chosen_from": "diagnostic", "idea": idea,
                "link": found.get("link")}
    except Exception as exc:                                   # noqa: BLE001
        logger.debug("objective: diagnostic read failed: %s", exc)
        return None


async def active_objective(db, user_id: str) -> Optional[Dict[str, Any]]:
    """`resolve_objective` with the two reads done for you.

    Both reads are cheap: one `player_coach_files` document and one focus
    document. Nothing here aggregates, so a page may call it per request.
    Never raises -- a surface that cannot read the objective shows the rest of
    itself rather than failing.
    """
    shown = await _from_diagnostic(db, user_id)
    if shown:
        return shown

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

    if focus is None and game_read is None:
        return None
    try:
        return resolve_objective(focus, game_read)
    except Exception as exc:                                   # noqa: BLE001
        logger.debug("objective: resolve failed: %s", exc)
        return None
