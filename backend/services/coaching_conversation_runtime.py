"""coaching_conversation_runtime.py — the coaching conversation, in the product.

2026-12-08. Connects the two demonstrated pieces to a real Game Review:

    coaching_moment_facts   what else was playable here (lazy, at selected moments)
    coaching_conversation   the coach deciding what to do, and the verifier policing it

and supplies the three things a route needs that neither of those does: which
moments to offer, what the coach already knows about this student, and where the
turn is written.

Deliberate choices
------------------
* **Lazy, off the hot path.** The review page is NOT made to wait for Stockfish or
  a model. `/coach/decryption/{game}` is untouched; the conversation is a separate
  call the page makes after it has rendered. If the engine is missing, the model is
  down, or the flag is off, the page is exactly the review it is today.
* **No new store.** The turn goes into `reflection_sessions`, which is already the
  store for this surface (`reflect.py` v2 writes there), with the coaching fields
  added to the same document. The eighth-store rule stands.
* **Previous answers are read, not just written.** That was the missing half of the
  loop: seven of eight stages existed and nothing read the reply back.
* **Developer-testing answers are labelled.** Mohit's 11 stored answers came from
  testing the form, not from playing, and the coach is told so.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

import chess

from services.coaching_conversation import (
    DEFAULT_GAME_BUDGET,
    ActKind,
    CoachAct,
    GameConversationState,
    StudentContext,
    StudentReply,
    decide_coaching_act,
    respond_to_reply,
)
from services.coaching_moment_facts import (
    MomentFacts,
    build_moment_facts,
    cached_moment_facts,
    derive_story,
)

logger = logging.getLogger(__name__)

RUNTIME_VERSION = "coaching_conversation_runtime.v1"
REFLECTION_KIND = "coaching_conversation"
MAX_MOMENTS_PER_GAME = 4
# A position is "winning" from here on. One number, used for the entry gate and
# for the test that the win was actually lost, so the two cannot drift apart.
WINNING_CP = 200
DEFAULT_MODEL = os.environ.get("COACHING_CONVERSATION_MODEL", "gpt-6-luna")

# What he chose, in his own words, mapped to something the board can be matched
# against. Only these two exist because only these two have ever been chosen:
# player_accepted_causes holds "missed_capture" and "missed_check" and nothing else.
_CAUSE_TO_TAG = {
    "missed_capture": "misses_captures",
    "ignored_forcing_sequence": "misses_captures",
    "missed_check": "misses_checks",
    "thought_piece_safe": "leaves_pieces_takeable",
    "thought_protected": "leaves_pieces_takeable",
}
_CAUSE_TO_ENGLISH = {
    "missed_capture": "missing a capture that was available",
    "ignored_forcing_sequence": "stopping a capture sequence too early",
    "missed_check": "missing a check that was available",
    "thought_piece_safe": "not noticing one of his pieces was attacked",
    "thought_protected": "thinking a piece could not be taken when it could",
    "played_fast": "choosing a move before checking it",
    "chose_attack_over_safety": "attacking instead of dealing with a threat",
}


# ---------------------------------------------------------------- student context

async def build_student_context(db: Any, user_id: str) -> StudentContext:
    """What the coach knows, read from the stores that already hold it."""
    # The product already has one answer to "how strong is this student":
    # rating_resolver, the median of the three most recent dated games on the
    # platform the account is linked to. Reading users.rating directly, as the
    # first version did, returned None for an account that has a rating on
    # every one of its games -- and a coach that does not know the student's
    # level writes for nobody. See [[project_coaching_rating_resolves_to_recent_game_median]].
    rating: Optional[int] = None
    try:
        from services.rating_resolver import resolve_coaching_rating
        resolved = await resolve_coaching_rating(db, user_id)
        raw = (resolved or {}).get("rating")
        rating = int(raw) if raw else None
    except Exception as exc:                               # noqa: BLE001
        logger.debug("coaching rating unavailable: %s", exc)
        rating = None
    if rating is None:
        # The resolver needs games to take a median of. When it cannot answer,
        # a rating stored on the account is still better than telling the coach
        # nothing about who it is writing for.
        try:
            user_doc = await db.users.find_one(
                {"user_id": user_id},
                {"_id": 0, "rating": 1, "current_rating": 1, "assessed_rating": 1})
            raw = (user_doc or {}).get("rating") or (user_doc or {}).get(
                "current_rating") or (user_doc or {}).get("assessed_rating")
            rating = int(raw) if raw else None
        except Exception as exc:                           # noqa: BLE001
            logger.debug("stored rating unavailable: %s", exc)

    # §5: developer testing answers are not behavioural evidence. The account
    # itself settles that, not only the shape of the form the answer came from:
    # every answer typed while building this feature was typed as the dev user,
    # and each one would otherwise be filed as something a student told us.
    try:                       # lazy: a service must not import a route module
        from routes.auth import DEV_USER_ID as _dev_user_id
    except Exception:          # noqa: BLE001
        _dev_user_id = "dev_user_local"
    not_a_real_student = user_id == _dev_user_id
    try:
        account = await db.users.find_one(
            {"user_id": user_id}, {"_id": 0, "is_demo": 1, "analytics_excluded": 1})
        if account and (account.get("is_demo") or account.get("analytics_excluded")):
            not_a_real_student = True
    except Exception as exc:                               # noqa: BLE001
        logger.debug("account flags unavailable: %s", exc)

    difficulties: List[str] = []
    tags: List[str] = []
    try:
        cursor = db.player_accepted_causes.find(
            {"user_id": user_id},
            {"_id": 0, "selected_option_id": 1, "created_at": 1, "fundamental": 1},
        ).sort("created_at", -1).limit(12)
        async for row in cursor:
            option = str(row.get("selected_option_id") or "")
            english = _CAUSE_TO_ENGLISH.get(option)
            if english and english not in difficulties:
                difficulties.append(english)
            tag = _CAUSE_TO_TAG.get(option)
            if tag and tag not in tags:
                tags.append(tag)
    except Exception as exc:                               # noqa: BLE001
        logger.debug("accepted causes unavailable: %s", exc)

    past: List[Dict[str, Any]] = []
    interpretations: List[Dict[str, Any]] = []
    themes: List[str] = []
    developer_testing = False
    try:
        cursor = db.reflection_sessions.find(
            {"user_id": user_id}, {"_id": 0}
        ).sort("created_at", -1).limit(12)
        async for row in cursor:
            if row.get("reflection_kind") == REFLECTION_KIND:
                coaching = row.get("coaching") or {}
                said = str(coaching.get("student_said") or "").strip()
                if said:
                    past.append({"said": said,
                                 "about": coaching.get("about") or "an earlier move"})
                else:
                    # He may have answered on the board or by choosing, not in
                    # words. Those are answers too, and a coach that only
                    # remembers typed sentences forgets the student who shows
                    # rather than tells. Measured 2026-12-09: a line played in
                    # Play With Coach reached the store but never reached the
                    # next conversation.
                    shown = [str(m) for m in (coaching.get("student_moves") or [])]
                    chose = str(coaching.get("student_option") or "").strip()
                    if shown:
                        # Say plainly when the coach had already named the
                        # move. "He played Kxf1" and "he played Kxf1 after I
                        # showed him Kxf1" are different facts about him.
                        how = ("played back the move you had already named"
                               if coaching.get("assisted")
                               else "played it out on the board")
                        past.append({
                            "said": f"({how}: {' '.join(shown)})",
                            "about": coaching.get("about") or "an earlier move"})
                    elif chose:
                        past.append({
                            "said": chose,
                            "about": coaching.get("about") or "an earlier move"})
                remembered = coaching.get("remember") or {}
                claim = str(remembered.get("interpretation") or "").strip()
                if claim:
                    interpretations.append({
                        "claim": claim,
                        "alternatives_open": list(
                            remembered.get("alternatives_open") or []),
                        "corrected_by_student": bool(coaching.get("student_disagreed")),
                    })
                theme = str(coaching.get("focus_san") or "").strip()
                if theme:
                    themes.append(theme)
            else:
                # The old options-only form. The CHOICE is his, so it counts as
                # something he said; the question was not his.
                developer_testing = True
                response = row.get("response") or {}
                option = str(response.get("selected_option_id") or "")
                english = _CAUSE_TO_ENGLISH.get(option)
                if english:
                    past.append({"said": english, "about": "an earlier game review"})
    except Exception as exc:                               # noqa: BLE001
        logger.debug("reflection history unavailable: %s", exc)

    # Picking the same cause from the same list in two reviews produced two
    # identical lines, and "an earlier game review" does not say which review,
    # so the repeat carries no information the coach does not already get from
    # `known_difficulties`. Seen live on the pilot account 2026-12-09:
    # "attacking instead of dealing with a threat" twice, spending two of the
    # six answer slots and inviting the coach to weigh it double. Deduped on
    # the pair, so the same words about a DIFFERENT position still count twice.
    deduped: List[Dict[str, Any]] = []
    seen_said: set = set()
    for item in past:
        key = (str(item.get("said") or ""), str(item.get("about") or ""))
        if key in seen_said:
            continue
        seen_said.add(key)
        deduped.append(item)
    past = deduped

    # What the student is working on, what they do well, and how the practice
    # has gone. All three come from stores that already exist -- the canonical
    # focus reader, the observation corpus and the attempt store -- so this
    # adds no new place for the coach's understanding to live. Each is read
    # defensively: a store that cannot answer leaves the field empty rather
    # than failing the conversation, because a coach that knows less is still
    # a coach and a coach that crashes is not.
    # What his GAMES show. This is read first because it is the only part of
    # the coach's understanding that does not require the student to have
    # answered anything, and because the objective below falls back to it.
    # Measured on production 2026-12-09: 60 of 60 accounts with 20+ analysed
    # games have one of these files; 1 of 60 has ever answered a question.
    game_read: Optional[Dict[str, Any]] = None
    try:
        from services.player_coach_file import read_student

        game_read = await read_student(db, user_id) or None
    except Exception as exc:                               # noqa: BLE001
        logger.debug("game read unavailable: %s", exc)

    # How he has been deciding lately. One bounded aggregation over his most
    # recent observations -- never a scan of every row he has, because a
    # student with 91,457 of them must not cost more than one with 400.
    decisions: Optional[Dict[str, Any]] = None
    try:
        from services.player_coach_file import recent_decision_profile

        decisions = await recent_decision_profile(db, user_id) or None
    except Exception as exc:                               # noqa: BLE001
        logger.debug("decision profile unavailable: %s", exc)

    current_objective: Optional[Dict[str, Any]] = None
    try:
        from services.focus_bridge import get_active_focus_bundle
        from services.session_goal_service import _FOCUS_GOALS

        # His habit already carries a rule written for him, and it is specific
        # to the habit rather than to the gap category: the student who misses
        # mates gets "look at every check you can give", the one who misses
        # skewers gets "look along the lines their king and queen stand on".
        # `_FOCUS_GOALS` has four entries for the whole catalogue, so both of
        # those students were being told the same sentence.
        habit = (game_read or {}).get("habit") or {}
        habit_rule = (habit.get("rule") or "").strip() or None

        focus = await get_active_focus_bundle(db, user_id)
        topic = (focus or {}).get("topic_key")
        instruction = ((focus or {}).get("instruction_text") or "").strip()
        habit_practice = (habit.get("practice_key") or habit.get("kind") or "")

        # Can practice actually be served for a topic? `practice_objective_for`
        # resolves the aliases (king_safety -> opponent_threats) and returns
        # None for a topic with no board source. This is the test that keeps
        # the objective the coach TEACHES and the objective the student
        # PRACTISES the same one, because select_practice_situation reads the
        # focus bundle, not this context.
        def _practisable(key: Optional[str]) -> bool:
            if not key:
                return False
            try:
                from services.objective_practice import practice_objective_for
                return practice_objective_for(key) is not None
            except Exception:                              # noqa: BLE001
                return False

        if topic and instruction:
            # A real instruction written for this focus. Nothing beats it.
            current_objective = {"topic_key": topic, "what_to_do": instruction,
                                 "since": focus.get("started_at")}
        elif topic and _practisable(topic):
            # The canonical focus wins whenever practice exists for it.
            #
            # Measured in the sandbox on 2026-12-09 across the 82 students who
            # have a coach file: 61 have an authorized focus but only 2 carry
            # an instruction_text, so the habit branch below was overriding the
            # canonical focus for the other 59. Where both a focus and a habit
            # existed (60 students) they named the SAME objective for 26 and a
            # DIFFERENT one for 34. Those 34 would have been taught one
            # objective and served practice for another, because
            # services.objective_practice.select_practice_situation reads
            # services.focus_bridge -- the locked assignment with a lifecycle
            # and five other consumers -- and never reads this context.
            #
            # So the focus decides WHICH objective; the habit still decides the
            # WORDS when it is about the same objective, which is where the
            # per-student specificity belongs. A habit rule filed under an
            # unrelated topic is exactly the incoherence described below, so it
            # is not used for the words unless the topics resolve to the same
            # practice objective.
            same_topic = False
            try:
                from services.objective_practice import practice_objective_for
                focus_po = practice_objective_for(topic)
                habit_po = practice_objective_for(habit_practice)
                same_topic = bool(focus_po and habit_po
                                  and focus_po.topic_key == habit_po.topic_key)
            except Exception:                              # noqa: BLE001
                same_topic = False
            current_objective = {
                "topic_key": topic,
                "what_to_do": (habit_rule if (same_topic and habit_rule)
                               else (_FOCUS_GOALS.get(topic) or "")),
                "since": focus.get("started_at"),
                "from_game_read": bool(same_topic and habit_rule),
                "habit_label": habit.get("label") if same_topic else None,
            }
        elif habit_rule and _practisable(habit_practice):
            # Reached when there is no focus at all, or when the focus topic
            # has no board source. `time_management` is the focus for 11 of
            # the 82 and is the one entry in NO_BOARD_SOURCE, so without this
            # branch those students would have an objective nothing can
            # practise.
            #
            # His habit carries a rule written for HIS mistake, which is
            # specific where `_FOCUS_GOALS` has four entries for the whole
            # catalogue: the student who misses mates gets "look at every
            # check you can give", the one who misses skewers gets "look along
            # the lines their king and queen stand on".
            #
            # The objective takes its practice key from the habit too. Keeping
            # a focus topic while using the habit's words produced an objective
            # that said "look at every check you can give" and was filed under
            # king_safety -- text and practice pulling apart, which is exactly
            # the incoherence a student feels as a coach not paying attention.
            current_objective = {
                "topic_key": habit_practice or topic or "habit",
                "what_to_do": habit_rule,
                "since": habit.get("since") or (focus or {}).get("started_at"),
                "from_game_read": True,
                "habit_label": habit.get("label"),
            }
        elif topic:
            # A focus with no board source and no habit to fall back on. The
            # student still has something to work on and should be told it;
            # there is simply no position to practise it on, and
            # select_practice_situation refuses by name rather than inventing
            # one.
            current_objective = {
                "topic_key": topic,
                # What to DO, not the internal label: `coaching_label` reads
                # "Missed tactic (81% critical)", which is a fact about our
                # taxonomy and not something a student can act on.
                "what_to_do": _FOCUS_GOALS.get(topic) or "",
                "since": focus.get("started_at"),
            }
        elif habit_rule:
            # A habit with no board source either (`fork` and `skewer` are the
            # habit keys with no practice objective, 4 of the 82). Still worth
            # saying; still nothing to practise on.
            current_objective = {
                "topic_key": habit_practice or "habit",
                "what_to_do": habit_rule,
                "since": habit.get("since"),
                "from_game_read": True,
                "habit_label": habit.get("label"),
            }
        # No focus and no habit means no objective, which is honest: there is
        # nothing yet to work on, and inventing one would be worse.
    except Exception as exc:                               # noqa: BLE001
        logger.debug("active objective unavailable: %s", exc)

    strengths: List[Dict[str, Any]] = []
    practice_outcomes: Optional[Dict[str, Any]] = None
    try:
        from services.objective_practice import (
            coaching_carry, practice_history, recent_strengths)

        strengths = await recent_strengths(db, user_id, limit=3)
        history = await practice_history(
            db, user_id, (current_objective or {}).get("topic_key"))
        if history.get("attempts"):
            practice_outcomes = {
                "attempts": history["attempts"],
                "met": history["met"],
                "missed": history["missed"],
                "last_verdict": history["last_verdict"],
                "carry": coaching_carry(history),
            }
    except Exception as exc:                               # noqa: BLE001
        logger.debug("practice evidence unavailable: %s", exc)

    return StudentContext(
        rating=rating,
        open_interpretations=tuple(interpretations[:4]),
        past_answers=tuple(past[:6]),
        recent_themes=tuple(themes[:6]),
        known_difficulties=tuple(difficulties[:4]),
        difficulty_tags=tuple(tags),
        current_objective=current_objective,
        strengths=tuple(strengths),
        practice_outcomes=practice_outcomes,
        game_read=game_read,
        decisions=decisions,
        is_developer_testing=not_a_real_student
        or (developer_testing and not interpretations),
    )


# --------------------------------------------------------------- moment selection

def _user_moves(analysis: Mapping[str, Any]) -> List[Mapping[str, Any]]:
    evaluations = ((analysis.get("stockfish_analysis") or {})
                   .get("move_evaluations") or [])
    return [m for m in evaluations
            if isinstance(m, Mapping) and not m.get("is_opponent_move")
            and m.get("fen_before") and m.get("move")]


def _student_eval_before(move: Mapping[str, Any],
                         user_is_white: Optional[bool]) -> Optional[int]:
    """`eval_before` from the STUDENT's point of view.

    The stored field is WHITE-relative. Reading it as the student's was a real bug
    in the first version of this selector: for a black player every "he was
    winning" test fired on positions where he was losing, and the selector put
    `threw_away_a_win` on them. Without a colour we return None rather than guess,
    and the reason that needs it simply does not fire.
    """
    raw = move.get("eval_before")
    if not isinstance(raw, (int, float)) or user_is_white is None:
        return None
    return int(raw) if user_is_white else -int(raw)


def _interest(move: Mapping[str, Any],
              user_is_white: Optional[bool] = None) -> Tuple[float, str]:
    """How interesting this decision is, and why. NOT mistake severity alone.

    The approved §3 constraint is that the shortlist must not depend exclusively
    on severity, so three of these five reasons fire on moves that cost nothing.
    `EventOutcome.DEMONSTRATED` exists in the review contract for exactly this and
    no service has ever emitted it. Measured over 200 of Mohit's analysed games:
    3.44 moments a game, 50.8% of them not severity-driven.
    """
    cp_loss = move.get("cp_loss")
    cp_loss = int(cp_loss) if isinstance(cp_loss, (int, float)) else None
    eval_before = _student_eval_before(move, user_is_white)
    peer_cost = move.get("human_policy_top_cp_loss")
    peer_cost = int(peer_cost) if isinstance(peer_cost, (int, float)) else None
    is_best = bool(move.get("is_best")) or (cp_loss is not None and cp_loss <= 10)
    # A mate score makes cp_loss meaningless as a severity (13-17% of "errors"
    # ranked that way left the player still winning) and makes eval_before
    # unreadable as a position: -9990 is not an assessment, it is a mate flag.
    mate = move.get("mate_info") is not None

    if cp_loss is not None and not mate:
        if eval_before is not None and eval_before >= WINNING_CP and cp_loss >= 150:
            # Both numbers are now the student's own, so the position he left
            # himself is their difference. "He threw away a win" is only true if
            # that difference is no longer a win: on the first real game this ran
            # on, move 31 was +729 before and +523 after a 206cp error, and the
            # label said he had thrown the win away. He had not. The primitive
            # proves "he erred while winning"; only the subtraction proves more.
            if eval_before - cp_loss < WINNING_CP:
                return 100.0 + min(cp_loss, 900) / 100.0, "threw_away_a_win"
            return 90.0 + min(cp_loss, 900) / 100.0, "error_while_winning"
        if cp_loss >= 200:
            return 80.0 + min(cp_loss, 900) / 100.0, "serious_mistake"

    # Good moves. These are the reasons that make the shortlist more than a
    # severity ranking, and they are deliberately ranked below a thrown-away win.
    if not mate and is_best and peer_cost is not None and 250 <= peer_cost <= 900:
        return 70.0 + peer_cost / 100.0, "found_what_peers_miss"
    if not mate and is_best and move.get("is_critical"):
        return 60.0, "found_it_under_pressure"
    if not mate and cp_loss is not None and 20 <= cp_loss <= 120:
        return 40.0 + cp_loss / 100.0, "a_choice_worth_discussing"
    return 0.0, ""


# A habit's kind, as `player_coach_file` labels it, against what
# `instance_kind` can see on a board. Both already exist; this is only the
# join between them.
_OBJECTIVE_INSTANCE = {
    "landing": "safety",         # leaving a piece where it can be taken
    "king_attack": "safety",     # not answering something aimed at him
    "missed_tactic": "shot",     # the win was a capture or a check
}
# Above "a choice worth discussing" (40) and below "found it under pressure"
# (60): him doing the thing he is working on is worth more than an ordinary
# interesting move and less than a shot his peers miss.
DID_HIS_OBJECTIVE = 50.0


def _did_his_objective(move: Mapping[str, Any], want: str) -> bool:
    """Is this good move him DOING the thing he is working on?

    Uses `player_coach_file.did_well_on`, which is board facts: for safety,
    that something of his WAS takeable and after his move nothing is; for a
    shot, that his move was itself a capture or a check.

    Not `instance_kind` -- that labels which kind of MISTAKE a moment is, and
    its "safety" means the move left a piece takeable. Asking it whether he
    got something right reads every quiet move as a success, which is what
    the first version of this did.

    This surfaces the moment. It does NOT mean the lesson landed -- a good
    move is good chess, and treating one as proof would hand a student
    mastery for getting something right once.
    """
    try:
        from services.player_coach_file import did_well_on

        return did_well_on(str(move.get("fen_before") or ""),
                           str(move.get("move") or ""), want)
    except Exception:                                      # noqa: BLE001
        return False


def select_moments(
    analysis: Mapping[str, Any],
    *,
    limit: int = MAX_MOMENTS_PER_GAME,
    user_is_white: Optional[bool] = None,
    objective_kind: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Up to `limit` decisions worth a coach's attention, spread over the game.

    `objective_kind` is the kind of habit this student is working on. Given
    one, a good move that is an instance of it becomes a moment in its own
    right, so the coach can notice him DOING the thing rather than only
    catching him failing at it. Without it the selection is exactly as before.
    """
    want = _OBJECTIVE_INSTANCE.get(str(objective_kind or ""))
    scored: List[Tuple[float, str, Mapping[str, Any]]] = []
    for move in _user_moves(analysis):
        score, reason = _interest(move, user_is_white)
        if score > 0:
            scored.append((score, reason, move))
        elif want and (move.get("is_best")
                       or (isinstance(move.get("cp_loss"), (int, float))
                           and move["cp_loss"] <= 10)):
            # Only moves the scorer already discarded, and only ones that were
            # good, so the board work here is a handful of positions a game
            # rather than all of them.
            if _did_his_objective(move, want):
                scored.append((DID_HIS_OBJECTIVE, "did_the_thing_he_works_on",
                               move))
    scored.sort(key=lambda row: -row[0])

    chosen: List[Dict[str, Any]] = []
    used_reasons: Dict[str, int] = {}
    for score, reason, move in scored:
        if len(chosen) >= limit:
            break
        number = int(move.get("move_number") or 0)
        # Don't stack the whole conversation into one phase of the game.
        if any(abs(number - int(c["move_number"])) <= 2 for c in chosen):
            continue
        if used_reasons.get(reason, 0) >= 2:
            continue
        used_reasons[reason] = used_reasons.get(reason, 0) + 1
        chosen.append({
            "move_number": number,
            "played_san": str(move.get("move")),
            "fen_before": str(move.get("fen_before")),
            "reason": reason,
            "interest": round(score, 2),
            "stored": {k: move.get(k) for k in (
                "cp_loss", "evaluation", "best_move", "eval_before", "threat",
                "time_spent_seconds", "human_policy_top_san",
                "human_policy_top_pct", "human_policy_top_cp_loss")
                if move.get(k) is not None},
        })
    chosen.sort(key=lambda c: c["move_number"])
    return chosen


# ----------------------------------------------------------------- the engine call

def _engine_path() -> Optional[str]:
    for key in ("COACHING_CONVERSATION_STOCKFISH", "ANALYSIS_STOCKFISH_PATH",
                "STOCKFISH_PATH"):
        path = os.environ.get(key)
        if path and os.path.exists(path):
            return path
    try:
        from config import ANALYSIS_STOCKFISH_PATH, STOCKFISH_PATH

        for path in (ANALYSIS_STOCKFISH_PATH, STOCKFISH_PATH):
            if path and os.path.exists(path):
                return path
    except Exception:                                      # noqa: BLE001
        pass
    return None


def _facts_blocking(fen_before: str, played_san: str, move_number: int,
                    stored: Mapping[str, Any]) -> Optional[MomentFacts]:
    # Ask the cache before spawning Stockfish at all. Launching the process and
    # waiting for it to be ready is not free, and on the reply turn there is
    # nothing for it to do: the board has not moved since the question.
    cached = cached_moment_facts(
        fen_before=fen_before, played_san=played_san)
    if cached is not None:
        return cached

    path = _engine_path()
    if not path:
        logger.info("coaching conversation: no Stockfish binary, skipping candidates")
        return None
    from stockfish_service import StockfishEngine

    try:
        with StockfishEngine(path=path, threads=1, hash_mb=128) as engine:
            return build_moment_facts(
                fen_before=fen_before, played_san=played_san,
                move_number=move_number, engine=engine, stored=dict(stored))
    except Exception as exc:                               # noqa: BLE001
        logger.warning("coaching conversation: engine failed: %s", exc)
        return None


def _warm_blocking(moments: Sequence[Mapping[str, Any]]) -> int:
    """Build the candidate evidence for this review's moments, one engine.

    §3: prepare the evidence rather than make the student wait for it. The
    search is 6.75s a position measured on the pilot box, and the student pays
    all of it today at the moment he lands on the move. Warming at review-open
    moves that off the interaction; sharing one Stockfish process across the
    (at most four) positions also saves three process spawns.

    Best effort throughout: a failure here must leave the review exactly as it
    is, because the only thing warming changes is who waits.
    """
    want = [m for m in moments
            if cached_moment_facts(fen_before=str(m.get("fen_before") or ""),
                                   played_san=str(m.get("played_san") or "")) is None]
    if not want:
        return 0
    path = _engine_path()
    if not path:
        return 0
    from stockfish_service import StockfishEngine

    warmed = 0
    try:
        with StockfishEngine(path=path, threads=1, hash_mb=128) as engine:
            for moment in want:
                try:
                    build_moment_facts(
                        fen_before=str(moment["fen_before"]),
                        played_san=str(moment["played_san"]),
                        move_number=int(moment.get("move_number") or 0),
                        engine=engine, stored=dict(moment.get("stored") or {}))
                    warmed += 1
                except Exception as exc:                   # noqa: BLE001
                    logger.debug("warm skipped move %s: %s",
                                 moment.get("move_number"), exc)
    except Exception as exc:                               # noqa: BLE001
        logger.warning("coaching conversation: warming failed: %s", exc)
    return warmed


async def warm_moments(moments: Sequence[Mapping[str, Any]]) -> int:
    """Prepare this review's evidence off the event loop. Never raises."""
    try:
        return await asyncio.to_thread(_warm_blocking, list(moments))
    except Exception as exc:                               # noqa: BLE001
        logger.warning("coaching conversation: warming task failed: %s", exc)
        return 0


async def moment_facts(moment: Mapping[str, Any]) -> Optional[MomentFacts]:
    """Prepare one moment. Runs the engine off the event loop."""
    return await asyncio.to_thread(
        _facts_blocking,
        str(moment["fen_before"]), str(moment["played_san"]),
        int(moment.get("move_number") or 0), moment.get("stored") or {})


# -------------------------------------------------------------------- persistence

async def _turns_this_game(db: Any, user_id: str, game_id: str) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    try:
        cursor = db.reflection_sessions.find(
            {"user_id": user_id, "game_id": game_id,
             "reflection_kind": REFLECTION_KIND},
            {"_id": 0}).sort("created_at", 1)
        async for row in cursor:
            out.append(row)
    except Exception as exc:                               # noqa: BLE001
        logger.debug("conversation history unavailable: %s", exc)
    return out


# Three values, never two. A row is a tester's, a student's, or we do not know.
EVIDENCE_TESTER = "tester"
EVIDENCE_STUDENT = "student"
EVIDENCE_UNKNOWN = "unknown"


async def _evidence_class(db: Any, user_id: str) -> str:
    """Whose evidence is this row -- a tester's, a student's, or unestablished?

    Read from the same per-user flag that opens the feature, so turning the
    pilot on for someone is also what decides how their rows are labelled --
    one place to set, not two that can disagree.

    A failed read returns `unknown`, NOT `student`. An earlier version of this
    returned False on failure, which silently filed an unreadable account's
    conversation as genuine student evidence -- the quiet direction to fail in,
    because nothing downstream could tell it from a real measurement. A
    three-value label also makes the careless query impossible to write:
    `{"evidence_class": "student"}` cannot accidentally sweep in an unknown,
    the way `{"pilot_tester": {"$ne": true}}` would have.
    """
    try:
        doc = await db.users.find_one(
            {"user_id": user_id}, {"_id": 0, "feature_flags": 1})
    except Exception as exc:                               # noqa: BLE001
        logger.warning("evidence class unestablished for %s: %s", user_id, exc)
        return EVIDENCE_UNKNOWN
    if doc is None:
        # The account itself could not be found. That is not a student either.
        logger.warning("evidence class unestablished: no account for %s", user_id)
        return EVIDENCE_UNKNOWN
    flags = (doc.get("feature_flags") or {}).get("coaching_conversation")
    if not isinstance(flags, Mapping):
        return EVIDENCE_STUDENT
    return EVIDENCE_TESTER if flags.get("tester") is True else EVIDENCE_STUDENT


async def record_turn(
    db: Any,
    *,
    user_id: str,
    game_id: str,
    move_number: int,
    facts: Optional[MomentFacts],
    act: CoachAct,
    reply: Optional[StudentReply] = None,
    student_disagreed: bool = False,
    reflection_id: Optional[str] = None,
    surface: str = "game_review",
    assisted: bool = False,
) -> str:
    """Write the turn into `reflection_sessions`. No new collection.

    Keeps what §5 asks for: his actual answer, the verified board context, the
    coach's tentative interpretation, and whether he contradicted it.

    The row also records WHOSE evidence it is -- a tester's, a student's, or
    unestablished. The restricted pilot runs on the owner's own production
    account, so without that mark his evaluation conversations would be
    indistinguishable from the first real students' and would quietly become
    part of their evidence.

    The row is kept either way. §7 of the pilot approval asks that the owner's
    conversations be preserved, because personal coaching memory and continuity
    are exactly what he is evaluating -- so nothing here filters his history out
    of the coach's own reading. The label only keeps him out of product-wide
    measurement.

    It is read from the account's own pilot flag, NOT from
    `student.is_developer_testing`. Those two answer different questions.
    `is_developer_testing` shapes the prompt -- it tells the coach not to
    conclude a lasting trait from throwaway answers -- and switching it on for
    the owner would blunt the memory that §6 asks him to judge. This is a data
    label, so it stays a data label.
    """
    now = datetime.now(timezone.utc)
    rid = reflection_id or f"cc_{uuid.uuid4().hex[:16]}"
    document = {
        "reflection_id": rid,
        "schema_version": RUNTIME_VERSION,
        "reflection_kind": REFLECTION_KIND,
        "user_id": user_id,
        "game_id": game_id,
        "created_at": now,
        "updated_at": now,
        "evidence_class": await _evidence_class(db, user_id),
        # Which surface the conversation happened on. Both read the same store
        # on purpose -- what he told the coach over the board should be known to
        # the coach reviewing the game, and the other way round -- but a turn
        # taken mid-game is a different situation from one taken at leisure in a
        # review, and the coach is allowed to know which it was.
        "surface": surface,
        "coaching": {
            "move_number": move_number,
            "about": (f"move {move_number} {facts.played_san}" if facts
                      else f"move {move_number}"),
            "position_fen": facts.fen_before if facts else "",
            "act": act.kind.value,
            "coach_said": act.text,
            "input_mode": act.input_mode.value,
            "if_skipped": act.if_skipped,
            "focus_san": act.focus_san,
            "rationale": act.rationale,
            "remember": dict(act.remember),
            "student_said": (reply.text if reply else "") or "",
            "student_moves": list(reply.moves_played) if reply else [],
            "student_option": (reply.option_chosen if reply else "") or "",
            "student_skipped": bool(reply.skipped) if reply else False,
            "student_disagreed": bool(student_disagreed),
            # He played back a move the coach had already named. Kept so the
            # next conversation does not read a demonstration as a discovery.
            "assisted": bool(assisted),
            "verified": act.verified,
            "held": act.held,
            "attempts": act.attempts,
            "provenance": list(act.provenance),
        },
    }
    try:
        await db.reflection_sessions.update_one(
            {"reflection_id": rid}, {"$set": document}, upsert=True)
    except Exception as exc:                               # noqa: BLE001
        logger.warning("coaching conversation: could not persist turn: %s", exc)
    return rid


# --------------------------------------------------------------------- the two acts

async def open_conversation(
    db: Any,
    *,
    user_id: str,
    game_id: str,
    moment: Mapping[str, Any],
    model: str = DEFAULT_MODEL,
    persist: bool = True,
    budget: Optional[int] = None,
    surface: str = "game_review",
    situation: str = "review",
    timeout_s: Optional[float] = None,
) -> Dict[str, Any]:
    """Decide what the coach does at one moment, and say why if it says nothing."""
    facts = await moment_facts(moment)
    if facts is None:
        return {"available": False,
                "reason": "candidate analysis unavailable",
                "act": {"kind": "silent"}}

    student = await build_student_context(db, user_id)
    prior = await _turns_this_game(db, user_id, game_id)
    spoken = sum(1 for row in prior
                 if (row.get("coaching") or {}).get("act") not in (None, "silent"))
    state = GameConversationState(
        conversations_so_far=spoken,
        # A review is read at leisure; a game is interrupted. The caller that
        # knows which it is passes the number, and the env default stands when
        # nobody does. The reviewer approved this as a configurable initial
        # default, explicitly not a product rule, so it stays one argument.
        budget=int(budget) if budget else DEFAULT_GAME_BUDGET,
        asked_plies=tuple(int((row.get("coaching") or {}).get("move_number") or 0)
                          for row in prior),
        situation=situation,
        asks_spent=any((row.get("coaching") or {}).get("act") == "ask"
                       for row in prior),
    )

    act = await decide_coaching_act(facts, student=student, state=state,
                                    model=model, timeout_s=timeout_s,
                                    why_here=str(moment.get("reason") or ""))
    reflection_id = None
    if persist and act.speaks:
        reflection_id = await record_turn(
            db, user_id=user_id, game_id=game_id,
            move_number=int(moment.get("move_number") or 0),
            facts=facts, act=act, surface=surface)

    return {
        "available": True,
        "reflection_id": reflection_id,
        "move_number": int(moment.get("move_number") or 0),
        "selection_reason": moment.get("reason"),
        "act": act.as_dict(),
        "facts": facts.as_dict(),
        "story": derive_story(facts).as_dict(),
    }


async def continue_conversation(
    db: Any,
    *,
    user_id: str,
    game_id: str,
    moment: Mapping[str, Any],
    asked: Mapping[str, Any],
    reply: StudentReply,
    student_disagreed: bool = False,
    reflection_id: Optional[str] = None,
    model: str = DEFAULT_MODEL,
    persist: bool = True,
    surface: str = "game_review",
    timeout_s: Optional[float] = None,
) -> Dict[str, Any]:
    """Answer what the student said. This is the stage that did not exist."""
    facts = await moment_facts(moment)
    if facts is None:
        return {"available": False, "reason": "candidate analysis unavailable",
                "act": {"kind": "silent"}}

    student = await build_student_context(db, user_id)
    asked_act = CoachAct(
        kind=ActKind(str(asked.get("kind") or "ask")),
        text=str(asked.get("text") or ""),
        focus_san=str(asked.get("focus_san") or facts.played_san),
        if_skipped=str(asked.get("if_skipped") or ""),
    )
    act = await respond_to_reply(facts, asked_act, reply, student=student,
                                 model=model, timeout_s=timeout_s)

    assisted = was_shown_the_move(asked_act, reply)

    if persist:
        await record_turn(
            db, user_id=user_id, game_id=game_id,
            move_number=int(moment.get("move_number") or 0),
            facts=facts, act=act, reply=reply,
            student_disagreed=student_disagreed, reflection_id=reflection_id,
            surface=surface, assisted=assisted)

    return {
        "available": True,
        "reflection_id": reflection_id,
        "move_number": int(moment.get("move_number") or 0),
        "act": act.as_dict(),
        "assisted": assisted,
    }


_SAN_IN_TEXT = re.compile(r"\b((?:[KQRBN][a-h1-8]?x?[a-h][1-8]|[a-h]x?[a-h][1-8]|"
                          r"O-O-O|O-O)[+#]?)")


def was_shown_the_move(asked: CoachAct, reply: StudentReply) -> bool:
    """Did the coach name the move before the student 'found' it?

    Playing back a move the coach has just put in front of you is not finding
    it. The distinction matters because this turn becomes the evidence the next
    conversation reads, and a demonstration filed as a discovery would tell the
    coach the student can do something he has not yet been shown to do.

    Reuses the same shape of answer the practice loop already draws between an
    unaided success and one that needed a nudge; it adds no new store and no
    new judgement about the student.
    """
    if not reply.moves_played and not reply.option_chosen:
        return False
    named = set(_SAN_IN_TEXT.findall(asked.text or ""))
    if asked.focus_san:
        named.add(str(asked.focus_san))
    if not named:
        return False
    bare = {n.rstrip("+#") for n in named}
    shown = [str(m).rstrip("+#") for m in reply.moves_played]
    if shown and shown[0] in bare:
        return True
    chosen = str(reply.option_chosen or "")
    return any(b and b in chosen for b in bare)


def legal_demonstration_moves(fen_before: str, played: Sequence[str]) -> Dict[str, Any]:
    """Validate a line the student is playing out, without an engine reply.

    §3: when he is showing what he intended, the engine must NOT answer for the
    opponent -- that would overwrite the thing we are trying to learn, which is
    what reply HE expected. So both sides of the line are his, and all this does
    is check the moves are legal and report the position he arrives at.
    """
    board = chess.Board(fen_before)
    accepted: List[str] = []
    for san in played:
        try:
            board.push_san(str(san))
        except Exception:                                  # noqa: BLE001
            return {"ok": False, "accepted": accepted, "rejected": str(san),
                    "fen": board.fen(),
                    "legal": sorted(board.san(m) for m in board.legal_moves)}
        accepted.append(str(san))
    return {"ok": True, "accepted": accepted, "fen": board.fen(),
            "legal": sorted(board.san(m) for m in board.legal_moves)}
