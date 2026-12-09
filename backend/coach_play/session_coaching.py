"""One game against the coach, treated as a coaching session.

This is glue, not a new subsystem. Everything it needs already existed and
was simply never joined up:

  deciding WHETHER a moment    coach_play/coaching_triggers.py and the
  is worth stopping a game     tactic_opportunity provers -- deterministic,
  for                          board-only, no engine call of their own

  deciding WHAT the coach       services/coaching_conversation.py --
  does about it                 decide_coaching_act / respond_to_reply, the
                                AI coaching conversation already built and
                                deployed for Game Review, with its board
                                verifier policing every chess claim

  what the coach knows          coaching_conversation_runtime
  about the student             .build_student_context -- rating, accepted
                                causes, past answers, open interpretations,
                                the current objective, strengths, practice
                                outcomes

  where a turn is kept          reflection_sessions, via record_turn, which
                                build_student_context reads back. The same
                                store both ways, so what he says over the
                                board is known to the coach reviewing the
                                game, and the other way round.

The division of labour, which is the whole point of this file:

  the deterministic half  proves a chance really existed, confirms the engine
                          calls the played move an error, and owns the
                          interruption budget. Facts and limits.
  the AI half             reads the position, the alternatives, what he has
                          said before and what he is working on, and decides
                          whether to ask, explain, demonstrate, appreciate or
                          stay quiet -- and how he may answer: on the board,
                          in his own words, or from choices written for this
                          position.

An earlier version of this file chose the act itself from a lookup table, with
four fixed questions and four fixed replies. That is the Game Review
questionnaire again, which was rejected for good reason: a fixed option maps to
a fixed interpretation, and a student who says "it looked bad for me" has told
us he evaluated the line negatively -- not WHY. The reason stays open, and only
a conversation can narrow it.

Scope: docs/intelligent_play_with_coach_scope.md, signed off 2026-12-08;
reviewer correction 2026-12-09 ("do not replace a scientist with a scripted
teacher").
"""
from __future__ import annotations

import logging
import os
from typing import Any, Dict, List, Mapping, Optional

logger = logging.getLogger(__name__)

SCHEMA_VERSION = "session_coaching.v2"
# v1 rows were written by the scripted version. They are still the student's
# history and are still read; only the writing side moved on.
READ_VERSIONS = ("session_coaching.v1", "session_coaching.v2")

SURFACE = "play_with_coach"

# What the in-game coach will work on. `missed_tactic` came first because the
# practice loop already held the demonstration student's history on it.
#
# The other two joined on 2026-12-09. The reason is not coverage for its own
# sake: the owner's own focus resolves to `opponent_threats`, so with one
# objective here the coach went quiet in his games about the exact habit his
# own file says keeps costing him. A coach that can only talk about the one
# objective it was built around is not his coach.
#
# Each of these has a board source and a grader behind it, so none of them
# can be offered without something real to practise:
#   piece_safety      destination_safety_exact, graded by the prover
#   opponent_threats  ignored_opponent_threat, graded by describe_threat and
#                     threat_is_answered (board only, no engine)
# Measured on prod 2026-12-09: 36 of 60 users have >=5 piece_safety positions,
# and 70 users have rows that pass the opponent_threats gates.
SUPPORTED_OBJECTIVES = ("missed_tactic", "piece_safety", "opponent_threats")

# How much the coach may interrupt one game. One question plus up to two short
# remarks. Approved by the reviewer as a configurable initial default and
# explicitly NOT as a product rule or a measured threshold -- hence the env
# var, and hence no research to justify the number. The owner will judge it by
# playing.
SPEAKING_BUDGET_PER_GAME = max(1, int(os.environ.get("PWC_COACHING_BUDGET", "3")))

# A bound on one coaching turn, mid-game. Measured 2026-12-09: a stalled
# upstream request made the model client retry twice and time out after more
# than a minute. A coach that goes quiet for a minute while the student waits
# is worse than a coach that says nothing at all, so the live surface fails
# fast and gracefully instead: an unanswered ask simply never appears, and a
# reply falls back to the takeaway the coach already wrote for the skip case.
# Game Review passes no bound and is unchanged.
COACH_TURN_TIMEOUT_S = float(os.environ.get("PWC_COACHING_TIMEOUT_S", "25"))
MAX_ASKS_PER_GAME = max(1, int(os.environ.get("PWC_COACHING_ASKS", "1")))

# A motif is only worth stopping a game for if the student can see it. These
# are the two the provers settle exactly, off the board, with no engine.
WATCHED_MOTIFS = ("mate_in_one", "free_material")


# ---------------------------------------------------------------------------
# 1. what this session is about
# ---------------------------------------------------------------------------
async def session_objective(db, user_id: str) -> Dict[str, Any]:
    """The objective the coach will watch for, from what it already knows.

    Reads the SAME understanding the practice loop reads -- the student's
    active focus and his practice history on it -- so the board session and
    the practice positions cannot drift apart and tell him two stories.
    """
    from services.objective_practice import coaching_carry, practice_history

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
    last = await carry_from_last_session(db, user_id)

    return {
        "schema_version": SCHEMA_VERSION,
        "has_objective": True,
        "objective_key": objective_key,
        "watch_for": list(WATCHED_MOTIFS),
        # A plain, claim-free line before the first move. It is a greeting, not
        # the teaching: the reviewer's point stands that changing this sentence
        # is not evidence the coaching changed. What the LAST game taught the
        # coach reaches this game through the student context the AI reads at
        # the moment itself, not through this string.
        # Short on purpose. Rendered, this line and the reason beneath it
        # share the coaching sheet's collapsed peek on a phone -- about 130px
        # -- and the earlier wording pushed the reason off the bottom, so the
        # student read what the coach had chosen and never read why.
        # "One thing today:" was the filler that cost the line.
        "opening_line": ("Look for what you can win before anything else. "
                         "I'll mostly stay out of your way."),
        "carry": carry,
        "from_last_session": last,
        "speaking_budget": SPEAKING_BUDGET_PER_GAME,
        "asks_allowed": MAX_ASKS_PER_GAME,
    }


# ---------------------------------------------------------------------------
# 2. did the objective's own moment just happen?  (deterministic)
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
    speaks on mistakes is not coaching.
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
# 3. is this worth spending a coaching turn on?  (deterministic gate only)
# ---------------------------------------------------------------------------
def worth_a_coaching_turn(moment: Mapping[str, Any],
                          spoken: Mapping[str, Any]) -> Dict[str, Any]:
    """Whether to put this moment in front of the coach at all.

    This decides only WHETHER to spend a turn, never what to say. Two reasons
    to stop here rather than ask the AI: nothing was proved, or the game's
    interruption budget is gone. Both are the product's call, not the coach's,
    and neither needs a model to answer.

    Keeping this gate deterministic is also what keeps the cost honest: no
    model call happens on an ordinary move, which is almost every move.
    """
    if not moment.get("is_moment"):
        return {"proceed": False, "reason": moment.get("reason", "nothing_to_say")}

    turns = int((spoken or {}).get("turns") or 0)
    if turns >= SPEAKING_BUDGET_PER_GAME:
        return {"proceed": False, "reason": "speaking_budget_spent",
                "note_for_review": dict(moment)}

    return {"proceed": True,
            "asks_spent": int((spoken or {}).get("asks") or 0) >= MAX_ASKS_PER_GAME,
            "budget_left": SPEAKING_BUDGET_PER_GAME - turns}


async def spoken_so_far(db, user_id: str, session_id: str) -> Dict[str, int]:
    """How much the coach has already interrupted THIS game.

    Counted from the same store the turns are written to, so the budget cannot
    drift from the record.
    """
    turns = asks = 0
    try:
        from services.coaching_conversation_runtime import REFLECTION_KIND

        cursor = db.reflection_sessions.find(
            {"user_id": user_id, "game_id": session_id,
             "reflection_kind": REFLECTION_KIND},
            {"_id": 0, "coaching.act": 1},
        )
        async for row in cursor:
            act = (row.get("coaching") or {}).get("act")
            if act in (None, "silent"):
                continue
            turns += 1
            if act == "ask":
                asks += 1
    except Exception as exc:  # pragma: no cover - store unavailable
        logger.warning("session_coaching: turn count failed (%s)", str(exc)[:120])
    return {"turns": turns, "asks": asks}


# ---------------------------------------------------------------------------
# 4. what the coach does about it  (the AI half)
# ---------------------------------------------------------------------------
async def coach_turn(db, *, user_id: str, session_id: str,
                     fen_before: str, played_san: str, move_number: Any,
                     stored: Optional[Mapping[str, Any]] = None,
                     asks_spent: bool = False) -> Dict[str, Any]:
    """Let the coach decide what to do here, the same way it does in a review.

    Everything about the decision belongs to the existing conversation layer:
    it gets the position, the ranked alternatives at equal depth, what the
    student has said before, what he is working on, and how the practice has
    gone -- and it chooses to ask, explain, demonstrate, appreciate or stay
    quiet, and how he may answer. The board verifier in that layer refuses any
    sentence naming a move the facts do not support.
    """
    from services.coaching_conversation_runtime import open_conversation

    moment = {
        "fen_before": fen_before,
        "played_san": played_san,
        "move_number": int(move_number or 0),
        "stored": dict(stored or {}),
    }
    return await open_conversation(
        db, user_id=user_id, game_id=session_id, moment=moment,
        budget=SPEAKING_BUDGET_PER_GAME, surface=SURFACE,
        situation="live_game", timeout_s=COACH_TURN_TIMEOUT_S,
    )


async def coach_reply(db, *, user_id: str, session_id: str,
                      fen_before: str, played_san: str, move_number: Any,
                      asked: Mapping[str, Any],
                      text: str = "", moves: Optional[List[str]] = None,
                      option: str = "", skipped: bool = False,
                      reflection_id: Optional[str] = None,
                      stored: Optional[Mapping[str, Any]] = None,
                      ) -> Dict[str, Any]:
    """Answer what the student actually said, in whatever form he said it.

    Text, moves played on the board, a contextual choice, or nothing at all.
    All four reach the same reader, which is why none of them needs a lookup
    table of pre-written replies.
    """
    from services.coaching_conversation import StudentReply
    from services.coaching_conversation_runtime import continue_conversation

    reply = StudentReply(
        text=str(text or "").strip(),
        moves_played=tuple(str(m) for m in (moves or []) if str(m).strip()),
        option_chosen=str(option or "").strip(),
        skipped=bool(skipped),
    )
    moment = {
        "fen_before": fen_before,
        "played_san": played_san,
        "move_number": int(move_number or 0),
        "stored": dict(stored or {}),
    }
    return await continue_conversation(
        db, user_id=user_id, game_id=session_id, moment=moment,
        asked=asked, reply=reply, reflection_id=reflection_id,
        surface=SURFACE, timeout_s=COACH_TURN_TIMEOUT_S,
    )


def demonstration_line(fen_before: str, moves: List[str]) -> Dict[str, Any]:
    """Let him play out the line he had in mind, without the engine answering.

    Straight passthrough to the existing validator: when he is showing what he
    intended, both sides of the line are his, because the thing being learned
    is what reply HE expected.
    """
    from services.coaching_conversation_runtime import legal_demonstration_moves

    return legal_demonstration_moves(fen_before, moves)


# ---------------------------------------------------------------------------
# 5. what gets kept, and read back next time
# ---------------------------------------------------------------------------
def decision_record(objective_key: str, move_number: Any,
                    moment: Mapping[str, Any], act: Mapping[str, Any],
                    fen_before: Optional[str] = None,
                    move_san: Optional[str] = None,
                    reflection_id: Optional[str] = None) -> Dict[str, Any]:
    """One row for coach_sessions.coaching_decisions[].

    This is the DETERMINISTIC log: what was proved, on which move, and what the
    coach then did about it. The conversation itself -- what was said, what he
    answered, what the coach now tentatively thinks -- lives in the
    reflection_sessions row that `reflection_id` points at, because that is the
    store the coach already reads back. Two records, one join key, no eighth
    answer store.
    """
    from datetime import datetime, timezone

    return {
        "schema_version": SCHEMA_VERSION,
        "source": "session_coaching",
        "objective_key": objective_key,
        "move_number": move_number,
        "layer": "objective_moment",
        # proved, deterministically
        "motif": moment.get("motif"),
        "kind": moment.get("kind"),
        "chances": moment.get("chances") or [],
        "fen_before": fen_before,
        "move_san": move_san,
        # chosen by the coach
        "action": act.get("kind"),
        "coach_said": act.get("text") or "",
        "input_mode": act.get("input_mode") or "none",
        "options": list(act.get("options") or []),
        "if_skipped": act.get("if_skipped") or "",
        "rationale": act.get("rationale") or "",
        "verified": act.get("verified"),
        "held": act.get("held"),
        "reflection_id": reflection_id,
        "outcome": None,          # set when the student answers
        "delivered_at": datetime.now(timezone.utc).isoformat(),
    }


async def carry_from_last_session(db, user_id: str) -> Dict[str, Any]:
    """What the coach took away from the last conversation, still tentative.

    Returns the coach's own `remember` block: what the student demonstrated,
    what the coach tentatively made of it, and which other readings are still
    open. It is deliberately NOT turned into a sentence here, and deliberately
    NOT turned into an established habit: "he saw it and thought it looked bad"
    is a report of what he said, not a diagnosis of why.

    The AI reads this through build_student_context at the moment itself, where
    it can be tested against a real position, which is the only place a reading
    like that can actually be narrowed.
    """
    try:
        from services.coaching_conversation_runtime import REFLECTION_KIND

        cursor = db.reflection_sessions.find(
            {"user_id": user_id, "reflection_kind": REFLECTION_KIND},
            {"_id": 0, "coaching": 1, "game_id": 1, "surface": 1,
             "created_at": 1},
        ).sort("created_at", -1).limit(6)
        rows = await cursor.to_list(length=6)
    except Exception as exc:  # pragma: no cover - store unavailable
        logger.warning("session_coaching: last session read failed (%s)",
                       str(exc)[:120])
        return {"has_carry": False, "reason": "history_unavailable"}

    for row in rows:
        coaching = row.get("coaching") or {}
        said = str(coaching.get("student_said") or "").strip()
        moves = list(coaching.get("student_moves") or [])
        option = str(coaching.get("student_option") or "").strip()
        if not (said or moves or option):
            continue
        remember = coaching.get("remember") or {}
        return {
            "has_carry": True,
            "reason": "carried_from_conversation",
            "surface": row.get("surface") or "game_review",
            # what he actually did or said -- evidence
            "student_said": said,
            "student_moves": moves,
            "student_option": option,
            # He played back a move the coach had already named. Not a
            # discovery, and the next session must not read it as one.
            "assisted": bool(coaching.get("assisted")),
            "demonstrated": str(remember.get("observation") or "").strip(),
            # what the coach made of it -- tentative, and labelled as such
            "tentative_reading": str(remember.get("interpretation") or "").strip(),
            "alternatives_open": list(remember.get("alternatives_open") or []),
            "would_settle_it": str(remember.get("next_time") or "").strip(),
            "about": coaching.get("about") or "",
        }

    return {"has_carry": False, "reason": "nothing_answered_yet"}
