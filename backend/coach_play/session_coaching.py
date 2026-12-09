"""One game against the coach, treated as a coaching session.

This is glue, not a new subsystem. Everything it needs already existed and
was simply never joined up:

  deciding whether to speak   coach_play/coaching_triggers.py (live since
                              long before this, already rating-aware and
                              already built around "don't interrupt on
                              every move")
  proving a chance existed    services/tactic_opportunity.opportunities --
                              board-only provers, no engine call
  the student's history       services.objective_practice (focus, practice
                              history, carry, strengths)
  the record of what happened coach_sessions.coaching_decisions[], which
                              already carries layer / source / outcome
  every sentence about the    services.caption_pipeline, verified there
  board

The three things that did not exist, and that this module adds:

  1. the live coach knowing what the session is ABOUT, so it can speak on
     that and stay quiet elsewhere;
  2. a single ask-and-listen moment, tap-only;
  3. the session's observations being read back by the NEXT session.

Scope: docs/intelligent_play_with_coach_scope.md, signed off 2026-12-08.
One objective to start: missed_tactic.
"""
from __future__ import annotations

import logging
from typing import Any, Dict, List, Mapping, Optional

logger = logging.getLogger(__name__)

SCHEMA_VERSION = "session_coaching.v1"

# The one objective this starts with. Chosen because it is the demonstration
# student's own active focus and the practice loop already holds his history
# on it -- not by coverage. piece_safety stays on the practice loop for now.
SUPPORTED_OBJECTIVES = ("missed_tactic",)

# How much the coach may interrupt one game. The reviewer's instruction is
# "do not interrupt every move", and the scope's open question was what the
# right number is. One ask plus at most two short remarks is the starting
# point, to be judged from a played session rather than argued about here.
MAX_ASKS_PER_GAME = 1
MAX_REMARKS_PER_GAME = 2

# A motif is only worth stopping a game for if the student can see it. These
# are the two the provers settle exactly, off the board, with no engine.
WATCHED_MOTIFS = ("mate_in_one", "free_material")


# ---------------------------------------------------------------------------
# what the student may tap back
#
# Four answers because these are four genuinely different reasons the same
# mistake happens, and they need different coaching. The reviewer's point
# exactly: two students fail the same exercise for different reasons.
# ---------------------------------------------------------------------------
ASK_OPTIONS: List[Dict[str, str]] = [
    {"key": "did_not_see",
     "label": "I didn't see it",
     "teaches": "scanning"},
    {"key": "saw_it_looked_bad",
     "label": "I saw it but it looked bad for me",
     "teaches": "calculation"},
    {"key": "worried_about_threat",
     "label": "I was worried about their threat",
     "teaches": "threat_assessment"},
    {"key": "tell_me",
     "label": "Just tell me",
     "teaches": "explanation"},
]
ASK_OPTION_KEYS = frozenset(opt["key"] for opt in ASK_OPTIONS)


def _reason_follow_up(reason_key: str) -> str:
    """How the coach answers each reason. No board claim in any of these.

    They say what the coach will DO next, which is a claim about the lesson
    and not about the position, so none of them needs board verification.
    The move itself is revealed separately, through the caption layer.
    """
    return {
        "did_not_see": ("That is the useful answer. Before each move, look at "
                        "every capture you can make first -- even the silly "
                        "looking ones. That one habit finds most of these."),
        "saw_it_looked_bad": ("That is a different problem, and a better one "
                              "to have. You spotted it; the work is in "
                              "trusting the line far enough. Let's walk it "
                              "out together."),
        "worried_about_threat": ("Worth checking rather than assuming. Let's "
                                 "look at whether their threat was actually "
                                 "faster than yours."),
        "tell_me": "Fair enough.",
    }.get(reason_key, "")


# ---------------------------------------------------------------------------
# 1. what this session is about
# ---------------------------------------------------------------------------
async def session_objective(db, user_id: str) -> Dict[str, Any]:
    """The objective the coach will watch for, from what it already knows.

    Reads the SAME understanding the practice loop reads -- the student's
    active focus and his practice history on it -- so the board session and
    the practice positions cannot drift apart and tell him two stories.
    """
    from services.objective_practice import (
        coaching_carry, practice_history,
    )

    objective_key = None
    try:
        from services import session_goal_service
        goal = await session_goal_service.derive_session_goal(db, user_id)
        objective_key = (goal or {}).get("focus_area")
    except Exception as exc:  # pragma: no cover - goal service unavailable
        logger.warning("session_coaching: goal read failed (%s)", str(exc)[:120])

    if objective_key not in SUPPORTED_OBJECTIVES:
        return {
            "schema_version": SCHEMA_VERSION,
            "has_objective": False,
            "reason": ("objective_not_supported_in_game" if objective_key
                       else "no_objective"),
            "objective_key": objective_key,
        }

    history = await practice_history(db, user_id, objective_key)
    carry = coaching_carry(history)
    last = await carry_from_last_session(db, user_id, objective_key)

    return {
        "schema_version": SCHEMA_VERSION,
        "has_objective": True,
        "objective_key": objective_key,
        "watch_for": list(WATCHED_MOTIFS),
        "opening_line": last.get("opening_line") or _opening_line(carry),
        "carry": carry,
        "from_last_session": last,
        "asks_allowed": MAX_ASKS_PER_GAME,
        "remarks_allowed": MAX_REMARKS_PER_GAME,
    }


def _opening_line(carry: Mapping[str, Any]) -> str:
    """What the coach says before the first move. No board claim."""
    reason = (carry or {}).get("reason")
    if reason == "consecutive_misses":
        return ("These have been catching you, so today I'm watching for one "
                "thing only. I'll stay out of your way otherwise.")
    if reason == "last_met_with_help":
        return ("Last time you found it once I pointed at the square. Today I "
                "want to see you spot one on your own, so I'll stay quiet.")
    if reason in ("run_of_unaided_successes", "last_met"):
        return ("You've been finding these. Let's see if it holds up in a real "
                "game -- I'll only speak if something comes up.")
    if reason == "last_missed":
        return ("One thing today: before you move, look for what you can win. "
                "I'll say something if a chance goes by.")
    return ("One thing today: look for what you can win before anything else. "
            "I'll mostly stay out of your way.")


# ---------------------------------------------------------------------------
# 2. did the objective's own moment just happen?
# ---------------------------------------------------------------------------
def objective_moment(objective_key: str, fen_before: str,
                     played_uci: Optional[str],
                     engine: Optional[Mapping[str, Any]] = None
                     ) -> Dict[str, Any]:
    """Whether this move is the thing the session is about.

    Uses the production prover as it stands. No new detector, no engine call
    of its own: the engine witness is the analysis the move endpoint has
    already cached, and the provers themselves read only the board.

    `taken` is as much the moment as `missed` is. A coach who only ever
    speaks on mistakes is not coaching, and the reviewer asked for
    appreciation where it is supported.
    """
    if objective_key not in SUPPORTED_OBJECTIVES:
        return {"is_moment": False, "reason": "objective_not_supported_in_game"}

    from services.tactic_opportunity import opportunities

    try:
        opps = opportunities(fen_before, played_uci, engine)
    except Exception as exc:  # pragma: no cover - prover failure
        logger.warning("session_coaching: prover failed (%s)", str(exc)[:120])
        return {"is_moment": False, "reason": "prover_unavailable"}
    if not opps:
        return {"is_moment": False, "reason": "position_unreadable"}

    for motif in WATCHED_MOTIFS:
        part = opps.get(motif) or {}
        chances = [c for c in (part.get("chances") or []) if c]
        if not chances:
            continue
        if played_uci and str(played_uci) in {str(c) for c in chances}:
            return {"is_moment": True, "kind": "taken", "motif": motif,
                    "chances": chances, "reason": "student_took_the_chance"}
        # Missed is only coachable when the engine agrees the move played was
        # an error. The prover proves the chance existed; it does NOT prove
        # that skipping it was wrong, and on 39.9% of raw fires it was not.
        if part.get("coachable") is True:
            return {"is_moment": True, "kind": "missed", "motif": motif,
                    "chances": chances,
                    "reason": "chance_proved_and_engine_calls_it_an_error"}

    return {"is_moment": False, "reason": "no_watched_chance_in_this_position"}


# ---------------------------------------------------------------------------
# 3. explain, ask, appreciate or stay silent
# ---------------------------------------------------------------------------
def decide_response(moment: Mapping[str, Any],
                    spoken_so_far: Mapping[str, Any]) -> Dict[str, Any]:
    """The coach's choice, inside the game's interruption budget.

    Silence is a real choice here and the common one: nothing is said unless
    the objective's own moment occurred AND there is budget left.
    """
    if not moment.get("is_moment"):
        return {"action": "silent", "reason": moment.get("reason", "nothing_to_say")}

    asks = int((spoken_so_far or {}).get("asks") or 0)
    remarks = int((spoken_so_far or {}).get("remarks") or 0)

    if moment.get("kind") == "taken":
        if remarks >= MAX_REMARKS_PER_GAME:
            return {"action": "silent", "reason": "remark_budget_spent"}
        return {"action": "appreciate", "motif": moment.get("motif")}

    if asks >= MAX_ASKS_PER_GAME:
        # Already asked once this game. Interrupting again to ask the same
        # question is nagging, so the chance is noted for the review and the
        # student is left to play.
        return {"action": "silent", "reason": "ask_budget_spent",
                "note_for_review": moment}
    return {"action": "ask", "motif": moment.get("motif"),
            "chances": moment.get("chances") or []}


def spoken_so_far(decisions: Optional[List[Mapping[str, Any]]]) -> Dict[str, int]:
    """How much the coach has already interrupted this game."""
    asks = remarks = 0
    for d in decisions or []:
        if d.get("schema_version") != SCHEMA_VERSION:
            continue
        action = d.get("action")
        if action == "ask":
            asks += 1
        elif action in ("appreciate", "explain"):
            remarks += 1
    return {"asks": asks, "remarks": remarks}


# ---------------------------------------------------------------------------
# 4. what gets kept, and read back next time
# ---------------------------------------------------------------------------
def decision_record(objective_key: str, move_number: Any, decision: Mapping[str, Any],
                    moment: Mapping[str, Any], text: str,
                    fen_before: Optional[str] = None,
                    move_san: Optional[str] = None) -> Dict[str, Any]:
    """One row for coach_sessions.coaching_decisions[].

    Deliberately the store that already exists and already carries an
    `outcome` field: there are seven places a student's answer can live and
    the standing instruction is never to add an eighth.
    """
    from datetime import datetime, timezone

    return {
        "schema_version": SCHEMA_VERSION,
        "source": "session_coaching",
        "objective_key": objective_key,
        "move_number": move_number,
        "action": decision.get("action"),
        "layer": "objective_moment",
        "motif": moment.get("motif"),
        "kind": moment.get("kind"),
        "chances": moment.get("chances") or [],
        "fen_before": fen_before,
        "move_san": move_san,
        "coach_said": text,
        "outcome": None,          # filled in when the student taps an answer
        "delivered_at": datetime.now(timezone.utc).isoformat(),
    }


async def carry_from_last_session(db, user_id: str,
                                  objective_key: str) -> Dict[str, Any]:
    """What the LAST game taught the coach, in this game's own words.

    This is the step that was missing: coaching_decisions was written every
    game and read by nobody but the admin page.
    """
    try:
        cursor = db.coach_sessions.find(
            {"user_id": user_id,
             "coaching_decisions.schema_version": SCHEMA_VERSION},
            {"_id": 0, "coaching_decisions": 1, "created_at": 1},
        ).sort("created_at", -1).limit(1)
        rows = await cursor.to_list(length=1)
    except Exception as exc:  # pragma: no cover - store unavailable
        logger.warning("session_coaching: last session read failed (%s)",
                       str(exc)[:120])
        return {"opening_line": "", "reason": "history_unavailable"}

    if not rows:
        return {"opening_line": "", "reason": "no_previous_session"}

    answered = [d for d in (rows[0].get("coaching_decisions") or [])
                if d.get("schema_version") == SCHEMA_VERSION
                and d.get("objective_key") == objective_key
                and d.get("outcome")]
    if not answered:
        taken = [d for d in (rows[0].get("coaching_decisions") or [])
                 if d.get("schema_version") == SCHEMA_VERSION
                 and d.get("kind") == "taken"]
        if taken:
            return {"opening_line": ("Last game you spotted one of these over "
                                     "the board. Let's see another."),
                    "reason": "took_one_last_game"}
        return {"opening_line": "", "reason": "nothing_answered_last_session"}

    reason_key = answered[-1].get("outcome")
    line = {
        "did_not_see": ("Last game you told me you hadn't seen it. So today, "
                        "before each move, check every capture you can make."),
        "saw_it_looked_bad": ("Last game you'd seen it but thought it looked "
                              "bad for you. That's calculation, not blindness, "
                              "so today let's push the lines one move further."),
        "worried_about_threat": ("Last game their threat pulled you away from "
                                 "your own chance. Today, when you spot one, "
                                 "check whether their idea is really faster."),
        "tell_me": ("Last game you asked me to just show you. Today have a go "
                    "first and I'll fill in the rest."),
    }.get(reason_key, "")
    return {"opening_line": line, "reason": "carried_from_answer",
            "last_answer": reason_key}
