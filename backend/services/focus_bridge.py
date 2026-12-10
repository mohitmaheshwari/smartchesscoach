"""
Focus Bridge — the ONE reader for a user's active weakness focus.

Before this bridge existed, four rival "current focus" sources lived in the
codebase (users.focus, coach_memory.learning.current_focus,
player_identity_engine, and primary_weakness_picker.user_active_focus).
HomePage showed one thing, Play with Coach used another, and nothing
reconciled them.

This module is the single canonical read. Every surface that needs to
know "what is the user working on?" calls `get_active_focus_bundle()`.

The bundle shape is deliberately rich so consumers don't need to reach
back into MongoDB — session goal derivation, coach greetings, and mission
scoreboards all read the same struct.
"""
import logging
import os
import re
from datetime import datetime, timezone
from typing import Any, Dict, Optional

logger = logging.getLogger(__name__)

from services.destination_safety_detector import (
    FACT_VERSION as DESTINATION_SAFETY_FACT_VERSION,
    LEGACY_FACT_VERSION as DESTINATION_SAFETY_LEGACY_FACT_VERSION,
    is_destination_safety_fact_version,
)


COLLECTION = "user_active_focus"

# user_active_focus stores STRENGTHS alongside weaknesses, so every read that
# means "what is this player working on" has to exclude them. Measured on
# production 2026-09-11: of 54 users with an active focus, an unfiltered
# find_one returns a strength for 39 of them (72%). Rows written before `type`
# existed are weaknesses by construction, so they are kept.
#
# This filter was inlined in two places here and then copied a third time into
# a new selector without the type clause at all. It is a constant now: read it
# from this module rather than restating it.
ACTIVE_WEAKNESS_FILTER = {
    "status": "active",
    "$or": [{"type": {"$exists": False}}, {"type": "weakness"}],
}

# Sprint 2 (docs/one_surviving_instruction_scope.md, Correction #7):
# instruction_id/instruction_text/instruction_version may ONLY reach
# admin/super_admin accounts while Experiment #1 (Universal Habit Coach,
# docs/experiment_01_habit_coach_scaleup_preregistration.md) is active --
# not any real-user cohort, including Cohort C. Gated HERE, the single
# reader every consumer goes through, so no call site can accidentally
# see these fields for an ineligible user -- there's nothing downstream
# to forget to check.
_INSTRUCTION_ROLLOUT_ROLES = ("admin", "super_admin")
PIC_FACT_VERSION = "piece_safety.d_live.v1"
COACHING_CONTEXT_SCHEMA_VERSION = "coaching_context.v1"
COACHING_CONTEXT_SURFACES = frozenset({"home", "review", "training", "coach_play"})
COACHING_CONTEXT_STATES = frozenset({
    "no_focus",
    "primary_only",
    "primary_with_support",
    "evidence_pending",
    "pic_outcome",
})


def destination_safety_focus_fact_version(focus: Dict[str, Any]) -> str:
    """Resolve one focus to one fact version during the v1→v2 migration.

    Current writers always pin v2. A missing pin therefore identifies a
    historical exact-quality focus, which must keep reading v1 until the
    coordinated observation/focus migration gives it a new v2 baseline.
    """
    pinned = str((focus or {}).get("proof_detector_id") or "")
    if is_destination_safety_fact_version(pinned):
        return pinned
    return DESTINATION_SAFETY_LEGACY_FACT_VERSION


def _instruction_flag_enabled() -> bool:
    return os.environ.get("PWC_SURVIVING_INSTRUCTION_ENABLED", "false").lower() == "true"


def _pic_flag_enabled() -> bool:
    return os.environ.get(
        "PERSONAL_IMPROVEMENT_CYCLE_ENABLED", "false"
    ).lower() == "true"


def _coaching_context_flag_enabled() -> bool:
    return os.environ.get(
        "COACHING_CONTEXT_V1_ENABLED", "false"
    ).lower() == "true"


ALL_ROLES = "all"


def _role_matches(user_role: Optional[str], roles: set[str]) -> bool:
    """Is this role inside a rollout list?

    Shared by both rollouts on purpose. They were separate checks, and the
    `all` sentinel had been added to only one of them -- so "open it to
    everyone" could be set on Home's coaching context and still exclude the
    same 2 `student` accounts from the improvement cycle, on the same page,
    for the same student.
    """
    if ALL_ROLES in roles:
        return True
    return str(user_role or "").strip().lower() in roles


def _coaching_context_rollout_roles() -> set[str]:
    """The roles the Home coaching context is open to.

    `all` is understood as every role, and exists because enumerating roles
    silently excluded people. The list was `admin,super_admin`; extending it
    to `admin,super_admin,user` still shut out the 2 accounts whose role is
    literally `student` (measured against production 2026-12-09, over the 83
    accounts with a coach file: 78 `user`, 2 `student`, 2 `super_admin`, 1
    `admin`). A rollout that means "everyone" should not have to know the full
    set of role names, and should not break when a new one is added.

    The default is unchanged, so this on its own opens nothing.
    """
    raw = os.environ.get(
        "COACHING_CONTEXT_V1_ROLES", "admin,super_admin"
    )
    return {role.strip().lower() for role in raw.split(",") if role.strip()}


def _role_is_in_rollout(user_role: str) -> bool:
    return _role_matches(user_role, _coaching_context_rollout_roles())


def _pic_rollout_roles() -> set[str]:
    """The roles the personal improvement cycle is open to.

    Two things were wrong here and both failed silently against the student.

    `all` was not understood, so the one phrase that means "everyone" worked
    on the Home coaching context and did nothing here.

    The entries were not lower-cased, unlike every other rollout list in this
    module, so `PERSONAL_IMPROVEMENT_CYCLE_ROLES=Admin,User` would have been
    set, read back, logged as set -- and matched nobody, because the role is
    normalised to lower case before the comparison. Nothing would have said
    so.

    The default is unchanged, so this on its own opens nothing.
    """
    raw = os.environ.get(
        "PERSONAL_IMPROVEMENT_CYCLE_ROLES", "admin,super_admin"
    )
    return {role.strip().lower() for role in raw.split(",") if role.strip()}


def _pic_fields_eligible(user_role: Optional[str]) -> bool:
    """An absent role means an ordinary player, not "no role".

    123 of 126 production accounts store role: None -- only the 3 privileged
    accounts carry a value. Every admin-EXCLUSION check in the codebase already
    normalises that (capture_phase8_baselines, configure_phase8_pilot,
    migrate_destination_safety_focus, report_phase8_release all use
    `str(user.get("role") or "user")`), so absent-role accounts are correctly
    treated as real users there.

    This INCLUSION check was the outlier: a bare `in` meant None matched
    nothing, so widening PERSONAL_IMPROVEMENT_CYCLE_ROLES to include "user"
    changed nothing at all. Combined with the default of "admin,super_admin",
    PIC evidence had been written for admins only -- which is why
    games.pic_evidence existed on 1 game out of 14,905.
    """
    # Strip before defaulting, so a blank string counts as absent too. The
    # exclusion checks use `str(role or "user")`, which would leave "   " as ""
    # and match nothing; there that fails safe (excluded), here it would fail
    # closed against the player.
    normalised = str(user_role or "").strip().lower() or "user"
    return _pic_flag_enabled() and _role_matches(
        normalised, _pic_rollout_roles())


def _instruction_fields_eligible(user_role: Optional[str]) -> bool:
    normalised = str(user_role or "").strip().lower() or "user"
    pwc_eligible = (
        _instruction_flag_enabled()
        and normalised in _INSTRUCTION_ROLLOUT_ROLES
    )
    context_eligible = (
        _coaching_context_flag_enabled()
        and _role_is_in_rollout(normalised)
    )
    return pwc_eligible or _pic_fields_eligible(normalised) or context_eligible


async def get_instruction_eligibility_state(db, user_id: str) -> Dict[str, Any]:
    """Explicit flag/role telemetry (2026-08-08, external review of
    b0105f21) -- the scope required 'telemetry for flag state and
    eligibility,' which pwc_insight_shown's instruction_id/
    is_carried_forward alone don't distinguish (null could mean flag
    off, wrong role, or simply no active focus -- three different
    things, one signal). Callers that want to log WHY a user did or
    didn't see Sprint 2 output call this directly."""
    pwc_flag_enabled = _instruction_flag_enabled()
    pic_flag_enabled = _pic_flag_enabled()
    flag_enabled = pwc_flag_enabled or pic_flag_enabled
    user_doc = await db.users.find_one({"user_id": user_id}, {"_id": 0, "role": 1})
    role = (user_doc or {}).get("role")
    role_eligible = role in _INSTRUCTION_ROLLOUT_ROLES
    return {
        "flag_enabled": flag_enabled,
        "pwc_flag_enabled": pwc_flag_enabled,
        "pic_flag_enabled": pic_flag_enabled,
        "role_eligible": role_eligible,
        "instruction_eligible": _instruction_fields_eligible(role),
    }


async def get_d_live_evidence_summary(
    db, user_id: str, game_ids: Optional[list[str]] = None
) -> Dict[str, int]:
    """Aggregate exact-version D_live facts without reading pre-SEE residue."""
    if game_ids is not None and not game_ids:
        return {"decisions": 0, "misses": 0, "handled": 0}
    match: Dict[str, Any] = {
        "user_id": user_id,
        "schema_version": {"$gte": 16},
        "piece_safety_decision.version": PIC_FACT_VERSION,
        "piece_safety_decision.derivation_status": "ok",
        "piece_safety_decision.eligible": True,
    }
    if game_ids is not None:
        match["game_id"] = {"$in": game_ids}
    rows = await db.move_observations.aggregate([
        {"$match": match},
        {"$group": {
            "_id": None,
            "decisions": {"$sum": 1},
            "misses": {"$sum": {
                "$cond": [
                    {"$eq": ["$piece_safety_decision.outcome", "miss"]},
                    1,
                    0,
                ]
            }},
        }},
    ]).to_list(length=1)
    if not rows:
        return {"decisions": 0, "misses": 0, "handled": 0}
    decisions = int(rows[0].get("decisions") or 0)
    misses = int(rows[0].get("misses") or 0)
    return {
        "decisions": decisions,
        "misses": misses,
        "handled": max(0, decisions - misses),
    }


async def get_destination_safety_teaching_evidence(
    db,
    user_id: str,
    *,
    fact_version: str = DESTINATION_SAFETY_FACT_VERSION,
) -> Dict[str, Any]:
    """The same Plan-authorized fact, shaped for something a coach can say.

    get_destination_safety_evidence_summary above answers "how often"; a
    lesson also needs "which piece, and what happened last time". The card
    was showing a fixed sentence from a lookup table while every one of
    these facts sat verified in move_observations, unread.

    Same match filter as the summary, deliberately -- one definition of
    what counts as a comparable decision.
    """
    if not is_destination_safety_fact_version(fact_version):
        raise ValueError("unknown destination-safety fact version")
    match: Dict[str, Any] = {
        "user_id": user_id,
        "schema_version": {"$gte": 18},
        "destination_safety_exact.version": fact_version,
        "destination_safety_exact.derivation_status": "ok",
        "destination_safety_exact.eligible": True,
        "destination_safety_exact.outcome": "miss",
    }
    pieces: Dict[str, int] = {}
    games = set()
    latest: Optional[Dict[str, Any]] = None
    latest_key = None
    misses = 0

    cursor = db.move_observations.find(
        match,
        {
            "_id": 0,
            "game_id": 1,
            "move_number": 1,
            "move_san": 1,
            "san": 1,
            "destination_safety_exact": 1,
        },
    )
    async for row in cursor:
        misses += 1
        fact = row.get("destination_safety_exact") or {}
        piece = str(fact.get("moved_piece") or "").strip().lower()
        if piece:
            pieces[piece] = pieces.get(piece, 0) + 1
        if row.get("game_id"):
            games.add(row["game_id"])
        # "Last time" only means anything if we can name the move and the
        # reply that punished it; rows missing either are counted, not shown.
        reply = str(fact.get("opponent_reply_san") or "").strip()
        played = str(row.get("move_san") or row.get("san") or "").strip()
        if played and reply:
            key = (str(row.get("game_id") or ""), int(row.get("move_number") or 0))
            if latest_key is None or key > latest_key:
                latest_key = key
                latest = {
                    "played_san": played,
                    "moved_piece": piece or None,
                    "destination": str(fact.get("destination") or "") or None,
                    "opponent_reply_san": reply,
                    "cost_cp": fact.get("exact_exchange_gain_cp"),
                    "game_id": row.get("game_id"),
                    "move_number": row.get("move_number"),
                }

    top_piece, top_piece_count = None, 0
    if pieces:
        top_piece, top_piece_count = max(pieces.items(), key=lambda kv: kv[1])

    return {
        "misses": misses,
        "games": len(games),
        "pieces": pieces,
        "top_piece": top_piece,
        "top_piece_count": top_piece_count,
        "latest": latest,
    }


async def get_destination_safety_evidence_summary(
    db,
    user_id: str,
    game_ids: Optional[list[str]] = None,
    *,
    fact_version: str = DESTINATION_SAFETY_FACT_VERSION,
) -> Dict[str, int]:
    """Aggregate the Plan-authorized exact comparable-decision fact."""
    if not is_destination_safety_fact_version(fact_version):
        raise ValueError("unknown destination-safety fact version")
    if game_ids is not None and not game_ids:
        return {"decisions": 0, "misses": 0, "handled": 0}
    match: Dict[str, Any] = {
        "user_id": user_id,
        "schema_version": {"$gte": 18},
        "destination_safety_exact.version": fact_version,
        "destination_safety_exact.derivation_status": "ok",
        "destination_safety_exact.eligible": True,
    }
    if game_ids is not None:
        match["game_id"] = {"$in": game_ids}
    rows = await db.move_observations.aggregate([
        {"$match": match},
        {"$group": {
            "_id": None,
            "decisions": {"$sum": 1},
            "misses": {"$sum": {
                "$cond": [
                    {"$eq": ["$destination_safety_exact.outcome", "miss"]},
                    1,
                    0,
                ]
            }},
        }},
    ]).to_list(length=1)
    if not rows:
        return {"decisions": 0, "misses": 0, "handled": 0}
    decisions = int(rows[0].get("decisions") or 0)
    misses = int(rows[0].get("misses") or 0)
    return {
        "decisions": decisions,
        "misses": misses,
        "handled": max(0, decisions - misses),
    }


async def get_pic_focus_projection(
    db,
    user_id: str,
    focus: Optional[Dict[str, Any]] = None,
    user_role: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Return the default-off PIC presentation model from canonical sources."""
    if not _pic_flag_enabled():
        return None
    if user_role is None:
        user_doc = await db.users.find_one(
            {"user_id": user_id}, {"_id": 0, "role": 1, "feature_flags": 1}
        )
        user_role = (user_doc or {}).get("role")
    else:
        user_doc = await db.users.find_one(
            {"user_id": user_id}, {"_id": 0, "role": 1, "feature_flags": 1}
        )
    from services.complete_coaching_access import get_complete_coaching_access
    complete_access = await get_complete_coaching_access(
        db, user_id, user_doc=user_doc
    )
    if not (_pic_fields_eligible(user_role) or complete_access.enabled):
        return None
    if focus is None:
        focus = await db[COLLECTION].find_one(
            {"user_id": user_id, **ACTIVE_WEAKNESS_FILTER},
            {"_id": 0},
        )
    if not focus or focus.get("topic_key") != "piece_safety":
        return {
            "enabled": True,
            "eligible": False,
            "state": "not_eligible",
            "reason": "piece_safety_focus_required",
        }

    exact_focus = (
        focus.get("focus_kind") == "piece_safety/destination_safety_exact"
        or focus.get("detector_quality_id")
        == "gap:piece_safety:destination_safety_exact"
    )
    diagnosis_subtype = (
        "destination_safety_exact" if exact_focus else "simple_hang"
    )
    focus_detector_id = PIC_FACT_VERSION
    if exact_focus:
        focus_detector_id = destination_safety_focus_fact_version(focus)
    transition = focus.get("detector_version_transition") or {}
    if (
        exact_focus
        and transition.get("status") in {"rewriting_observations", "failed"}
        and transition.get("to_version") == DESTINATION_SAFETY_FACT_VERSION
    ):
        stored_evidence = focus.get("evidence_summary") or {}
        stored_baseline = stored_evidence.get("baseline")
        stored_recent = stored_evidence.get("recent") or {
            "decisions": 0,
            "misses": 0,
            "handled": 0,
        }
        diagnosis_count = int(
            focus.get("picker_evidence_count")
            or ((stored_baseline or {}).get("misses") or 0)
        )
        from services.concept_mastery_service import get_pic_mastery_projection
        learner_state = await get_pic_mastery_projection(
            db,
            user_id,
            diagnosed=diagnosis_count > 0,
        )
        return {
            "enabled": True,
            "eligible": True,
            "cycle_version": 1,
            "focus_kind": "piece_safety/destination_safety_exact",
            "state": "evidence_updating",
            "focus_label": "Keeping your pieces safe",
            "instruction_id": focus.get("instruction_id"),
            "instruction_text": focus.get("instruction_text"),
            "proof_eligibility": focus.get("proof_eligibility") or "verified",
            "focus_game": focus.get("pending_focus_game"),
            "learner_state": learner_state,
            "diagnosis": {
                "detector_id": focus_detector_id,
                "count": diagnosis_count,
                "examples": [],
            },
            "evidence": {
                "proof_detector_id": focus_detector_id,
                "available": stored_baseline,
                "baseline": stored_baseline,
                "since_focus": stored_recent,
                "verdict": "measurement_pending",
                "message": RECHECKING_GAMES_MESSAGE,
            },
            "next_action": {
                "type": "practice",
                "label": "Continue my lesson",
                "href": "/training/pattern/piece_safety",
            },
        }
    diagnosis_query = {
        "user_id": user_id,
        "schema_version": {"$gte": 18 if exact_focus else 16},
        "missed_pattern": "piece_safety",
        "subtype": diagnosis_subtype,
    }
    if exact_focus:
        diagnosis_query["destination_safety_exact.version"] = focus_detector_id
    diagnosis_count = await db.move_observations.count_documents(diagnosis_query)
    example_cursor = db.move_observations.find(
        diagnosis_query,
        {
            "_id": 0,
            "game_id": 1,
            "move_number": 1,
            "move_san": 1,
            "fen_before": 1,
        },
    ).sort("derived_at", -1).limit(2)
    examples = await example_cursor.to_list(length=2)

    if exact_focus:
        all_available = await get_destination_safety_evidence_summary(
            db, user_id, fact_version=focus_detector_id
        )
    else:
        all_available = await get_d_live_evidence_summary(db, user_id)
    started_dt = _to_dt(focus.get("started_at"))
    recent_game_ids: list[str] = []
    if started_dt is not None:
        if exact_focus:
            from services.prescription_tracking_service import _normalize_game_date
            started_day = started_dt.date().isoformat()
            games = await db.games.find(
                {"user_id": user_id, "is_analyzed": True},
                {"_id": 0, "game_id": 1, "date_played": 1},
            ).to_list(length=None)
            recent_game_ids = [
                str(game.get("game_id"))
                for game in games
                if game.get("game_id")
                and (_normalize_game_date(game.get("date_played")) or "") >= started_day
            ]
        else:
            # Compatibility for the validation-only D_live projection.
            recent_game_ids = await db.games.distinct(
                "game_id",
                {
                    "user_id": user_id,
                    "is_analyzed": True,
                    "date_played": {"$gte": started_dt.isoformat()},
                },
            )
    if exact_focus:
        recent = await get_destination_safety_evidence_summary(
            db,
            user_id,
            recent_game_ids,
            fact_version=focus_detector_id,
        )
    else:
        recent = await get_d_live_evidence_summary(db, user_id, recent_game_ids)
    stored_baseline = ((focus.get("evidence_summary") or {}).get("baseline"))
    from services.concept_mastery_service import get_pic_mastery_projection
    learner_state = await get_pic_mastery_projection(
        db,
        user_id,
        diagnosed=diagnosis_count > 0,
    )

    if diagnosis_count <= 0:
        state = "not_eligible"
        next_action = {"type": "review", "label": "Review your latest game", "href": "/lab"}
    elif recent["decisions"] <= 0:
        state = "diagnosed"
        next_action = {"type": "practice", "label": "Practise this", "href": "/training/pattern/piece_safety"}
    else:
        state = "evidence_collected"
        next_action = {"type": "focus_game", "label": "Use this in a real game", "href": "/home"}

    return {
        "enabled": True,
        "eligible": diagnosis_count > 0,
        "cycle_version": 1,
        "focus_kind": (
            "piece_safety/destination_safety_exact"
            if exact_focus
            else "piece_safety/simple_hang"
        ),
        "state": state,
        "focus_label": "Keeping your pieces safe",
        "instruction_id": focus.get("instruction_id"),
        "instruction_text": focus.get("instruction_text"),
        "proof_eligibility": focus.get("proof_eligibility") or "verified",
        "focus_game": focus.get("pending_focus_game"),
        "learner_state": learner_state,
        "diagnosis": {
            "detector_id": (
                focus_detector_id
                if exact_focus
                else "move_observation.simple_hang.v16_plus"
            ),
            "count": diagnosis_count,
            "examples": examples,
        },
        "evidence": {
            "proof_detector_id": (
                focus_detector_id if exact_focus else PIC_FACT_VERSION
            ),
            "available": all_available,
            "baseline": stored_baseline,
            "since_focus": recent,
            "verdict": "measurement_pending",
            # The codes above say where measuring has got to. That is for us:
            # a student has nothing to do with it.
            "message": None,
        },
        "next_action": next_action,
    }


async def get_active_focus_bundle(db, user_id: str) -> Optional[Dict[str, Any]]:
    """Return the user's currently-active WEAKNESS focus in a stable shape,
    or None if they don't have one.

    Consumers:
      - services.session_goal_service (Play with Coach mission)
      - services.session_greeting_service (warm greeting on session start)
      - coach_play.coach_game_session (MissionScoreboard population)
      - routes.coach.get_active_focus (HomePage FocusCard)
      - routes.home.get_dashboard_v2 (focus_day_grid + banner)

    Shape (keys are stable — do NOT rename without updating all consumers):
        {
          "topic_key": str,                    # e.g. "time_management" | "king_safety"
          "topic_label": str,                  # human coaching label
          "coaching_narrative": str,           # evidence-driven narrative
          "subtype_histogram": {subtype: {count, dominant_severity}, ...},
          "dominant_subtype": str,             # top meaningful subtype
          "days_remaining": int,               # locked_until - now, in days
          "days_into_focus": int,              # started_at - now, in days
          "baseline_metric": {value, name, occurrence_count, n_games_at_baseline},
          "proof_detector_id": Optional[str],
          "picker_evidence_count": Optional[int],
          "pending_focus_game": Optional[dict],
          "detector_version_transition": Optional[{status, to_version}],
          "started_at": str,                   # ISO
          "locked_until": str,                 # ISO
          "moments_page_topic": str,           # → /coach/moments/<key>
          "runners_up": [...],
          # Sprint 2 (docs/one_surviving_instruction_scope.md) -- the
          # canonical instruction identity, set once at assign_focus() and
          # never regenerated. Consumers must read these fresh from here
          # every time, never from a prior session's own stored snapshot.
          "instruction_id": Optional[str],
          "instruction_text": Optional[str],
          "instruction_version": Optional[int],
          # What the focus teaches (services/principle_library.py), or None
          # when the habit has no good principle: {kind: weakness|next_idea,
          # reason: doesnt_know|didnt_see, principle_id, principle, not_when,
          # title, lesson_status}. On a next_idea, never say he is bad at it.
          "teaching": Optional[dict],
        }
    """
    focus = await db[COLLECTION].find_one(
        {"user_id": user_id, **ACTIVE_WEAKNESS_FILTER},
    )
    if not focus:
        return None
    from services.detector_quality import focus_document_is_authorized
    if not focus_document_is_authorized(focus):
        return None

    days_remaining = _days_between(focus.get("locked_until"), datetime.now(timezone.utc))
    days_into_focus = _days_between(datetime.now(timezone.utc), focus.get("started_at"))

    dominant_subtype = _pick_dominant_subtype(focus.get("subtype_histogram") or {})
    from services.principle_library import teaching_for_focus

    # Sprint 2 rollout gate (Correction #7) -- checked here, once, for
    # every consumer. A cheap, targeted lookup; role is small enough on
    # the users collection that this doesn't need caching.
    user_doc = await db.users.find_one(
        {"user_id": user_id},
        {"_id": 0, "role": 1, "feature_flags": 1},
    )
    from services.complete_coaching_access import get_complete_coaching_access
    complete_access = await get_complete_coaching_access(
        db, user_id, user_doc=user_doc
    )
    eligible = bool(
        _instruction_fields_eligible((user_doc or {}).get("role"))
        or complete_access.enabled
    )
    instruction_id = focus.get("instruction_id") if eligible else None
    instruction_text = focus.get("instruction_text") if eligible else None
    instruction_version = focus.get("instruction_version") if eligible else None

    return {
        "focus_id": str(focus.get("_id")) if focus.get("_id") is not None else None,
        "topic_key": focus.get("topic_key"),
        # Plain name only -- see routes/coach.py: `coaching_label` carries an
        # unexplained percentage into student-facing text.
        "topic_label": (focus.get("topic_key") or "").replace("_", " ").title(),
        "coaching_narrative": focus.get("coaching_narrative"),
        "subtype_histogram": focus.get("subtype_histogram") or {},
        "dominant_subtype": dominant_subtype,
        "days_remaining": days_remaining,
        "days_into_focus": days_into_focus,
        "baseline_metric": focus.get("baseline_metric"),
        "started_at": focus.get("started_at"),
        "locked_until": focus.get("locked_until"),
        "moments_page_topic": focus.get("moments_page_topic") or "piece_safety",
        # The band the focus was assigned under. Coaching copy needs it:
        # the same tag does not mean the same thing to a 900 and a 2100,
        # and the text has to say the right one.
        "rating_band": focus.get("rating_band"),
        "rating_used": focus.get("rating_used"),
        "runners_up": focus.get("runners_up") or [],
        "detector_quality_id": focus.get("detector_quality_id"),
        "proof_eligibility": focus.get("proof_eligibility"),
        "focus_kind": focus.get("focus_kind"),
        "diagnosis_detector_id": focus.get("diagnosis_detector_id"),
        "proof_detector_id": focus.get("proof_detector_id"),
        "picker_evidence_count": focus.get("picker_evidence_count"),
        "evidence_summary": focus.get("evidence_summary"),
        "pending_focus_game": focus.get("pending_focus_game"),
        "detector_version_transition": (
            {
                "status": (focus.get("detector_version_transition") or {}).get(
                    "status"
                ),
                "to_version": (
                    focus.get("detector_version_transition") or {}
                ).get("to_version"),
            }
            if focus.get("detector_version_transition")
            else None
        ),
        "instruction_id": instruction_id,
        "instruction_text": instruction_text,
        "instruction_version": instruction_version,
        "teaching": teaching_for_focus(focus),
    }


def validate_coaching_context(context: Dict[str, Any]) -> Dict[str, Any]:
    """Fail closed when a V1 context violates its public contract."""
    required = {
        "schema_version",
        "context_id",
        "surface",
        "state",
        "primary_focus",
        "supporting_focuses",
        "elective",
        "evidence",
        "learner_projection",
        "next_action",
        "rollout",
        "surface_context",
    }
    missing = sorted(required.difference(context))
    if missing:
        raise ValueError(f"coaching context missing fields: {', '.join(missing)}")
    if context["schema_version"] != COACHING_CONTEXT_SCHEMA_VERSION:
        raise ValueError("unknown coaching context schema")
    if context["surface"] not in COACHING_CONTEXT_SURFACES:
        raise ValueError("unknown coaching context surface")
    if context["state"] not in COACHING_CONTEXT_STATES:
        raise ValueError("unknown coaching context state")
    supports = context["supporting_focuses"]
    if not isinstance(supports, list):
        raise ValueError("supporting_focuses must be a list")
    if len(supports) > 1:
        raise ValueError("coaching_context.v1 permits at most one supporting focus")
    if context["state"] == "no_focus" and context["primary_focus"] is not None:
        raise ValueError("no_focus cannot include a primary focus")
    if context["state"] != "no_focus" and context["primary_focus"] is None:
        raise ValueError("focused states require a primary focus")
    return context


# The one sentence a student with a focus may read about the measuring: his
# past games are being checked again, so his lesson is paused, not lost.
RECHECKING_GAMES_MESSAGE = (
    "I’m checking your past games again. Your lesson is saved, "
    "and I won’t judge your progress until the check is finished."
)

# Our words about our own bookkeeping. A saved game keeps the coaching context
# it was started with, so removing a note where it was written does not remove
# it from the games already holding a copy (2026-12-10: a student asked "what
# should I check?" and was told "No teaching claim has been invented").
_STAFF_NOTE_RX = re.compile(
    r"\bverified\b|\bevidence\b|\bclaim(?:s|ed)?\b|\bcomparable\b"
    r"|improvement rule|not locked",
    re.I,
)
_SEVERITY_SHARE_RX = re.compile(r"\s*\(\d+(?:\.\d+)?%[^)]*\)")
_OLD_BUTTONS = {
    "Review the evidence": "Look at my games",
    "Build my coaching evidence": "Add my games",
}


def _student_message(context: Dict[str, Any]) -> Optional[str]:
    """The evidence message, when it was written for the student."""
    message = str((context.get("evidence") or {}).get("message") or "").strip()
    if not message:
        return None
    if message == RECHECKING_GAMES_MESSAGE:
        return message
    if context.get("state") not in ("no_focus", "pic_outcome"):
        return None
    return None if _STAFF_NOTE_RX.search(message) else message


def _student_primary(primary: Dict[str, Any]) -> Dict[str, Any]:
    """The focus under its student name, with something to do."""
    from services.coaching_objective import objective_title
    from services.session_goal_service import _FOCUS_GOALS

    out = dict(primary)
    topic = str(out.get("topic_key") or "").strip()
    raw = str(out.get("label") or "")
    label = _SEVERITY_SHARE_RX.sub("", raw).strip()
    # Renamed only when it is our own name for the topic. The builder may have
    # handed the focus over to the student's habit, and that name must stay
    # with the habit's words.
    ours = label.lower() in ("", topic.replace("_", " "))
    out["label"] = (
        (objective_title(topic) if ours or label != raw else None)
        or label or None
    )
    if not str(out.get("instruction_text") or "").strip():
        goal = _FOCUS_GOALS.get(topic)
        if goal:
            out["instruction_text"] = goal
            out["instruction_is_verified"] = False
            out["instruction_source"] = "focus"
    return out


def _student_button(action: Dict[str, Any]) -> Dict[str, Any]:
    out = dict(action)
    out["label"] = _OLD_BUTTONS.get(out.get("label"), out.get("label"))
    return out


def student_view_of_context(
    context: Optional[Dict[str, Any]],
) -> Optional[Dict[str, Any]]:
    """The context as a student may read it, whenever it was saved.

    Pure: the saved copy is never changed, so what the opponent and the
    progress records read off it stays exactly as it was.
    """
    if not context:
        return context
    view = dict(context)
    if isinstance(view.get("evidence"), dict):
        view["evidence"] = dict(view["evidence"], message=_student_message(view))
    if isinstance(view.get("primary_focus"), dict):
        view["primary_focus"] = _student_primary(view["primary_focus"])
    if isinstance(view.get("supporting_focuses"), list):
        view["supporting_focuses"] = [
            dict(item, label=_SEVERITY_SHARE_RX.sub(
                "", str(item.get("label") or "")).strip())
            if isinstance(item, dict) else item
            for item in view["supporting_focuses"]
        ]
    if isinstance(view.get("next_action"), dict):
        view["next_action"] = _student_button(view["next_action"])
    surface = view.get("surface_context")
    assignment = surface.get("assignment") if isinstance(surface, dict) else None
    if isinstance(assignment, dict):
        assignment = _student_button(assignment)
        assignment["instruction_text"] = (
            assignment.get("instruction_text")
            or (view.get("primary_focus") or {}).get("instruction_text")
        )
        view["surface_context"] = dict(surface, assignment=assignment)
    return view


def coaching_context_visible_in_mode(
    context: Optional[Dict[str, Any]], game_mode: str
) -> Optional[Dict[str, Any]]:
    """Coach Mode may teach live; Play Mode retains no visible context."""
    return context if game_mode == "coach" else None


def coaching_session_payload_for_mode(
    session_payload: Dict[str, Any], game_mode: str
) -> Dict[str, Any]:
    """Remove live teaching snapshots from the Play Mode browser payload."""
    visible = dict(session_payload)
    if game_mode == "play":
        for field in (
            "coaching_context",
            "mission_scoreboard",
            "session_focus",
            "session_goal",
            "session_greeting",
        ):
            visible[field] = None
    return visible


def _no_focus_surface_context(
    surface: str, game_id: Optional[str]
) -> Optional[Dict[str, Any]]:
    if surface == "review":
        return {
            "game_id": game_id,
            "focus_evidence_state": "unavailable",
            "primary_matches": [],
            "supporting_matches": [],
            # No focus, nothing to compare: the spot on the page stays empty.
            "message": None,
        }
    if surface == "training":
        return {
            "assignment": None,
            "reason": "no_verified_focus",
        }
    return None


def _no_focus_message(analysed_games: Optional[int]) -> Dict[str, Any]:
    """What to say, and where to send them, when there is no main focus.

    The single message this used to carry was "I need enough verified games
    before choosing your main focus", with a button to /import. Measured
    against production on 2026-12-09: of the 21 students who land here, one has
    118 analysed games and 13 focus documents, another 89, another 62. Telling
    somebody with 118 analysed games that we need more games is false, and
    sending them to /import is a dead end -- their games are already in. The
    real cause in those cases is that no focus document passed authorization,
    which is not something the student did or can fix by importing.

    So the message no longer asserts a cause it has not checked. When we know
    the student is genuinely new, we say the true thing and point at import;
    otherwise we say we have not settled their focus yet and point them at
    their games.
    """
    if analysed_games is not None and analysed_games < MIN_GAMES_FOR_A_FOCUS:
        return {
            "message": ("I need a few more analysed games before choosing "
                        "your main focus."),
            "next_action": {"type": "review", "href": "/import",
                            "label": "Add my games"},
        }
    return {
        "message": ("I have not settled on your main focus yet. Your games "
                    "are in, so this is on me, not on you."),
        "next_action": {"type": "review", "href": "/lab",
                        "label": "Look at my games"},
    }


# Below this, a student really is too new to have a focus chosen. At or above
# it, saying "I need more games" is false, so the wording changes instead of
# the student being blamed for our own missing assignment.
MIN_GAMES_FOR_A_FOCUS = 5


def _objective_message(objective: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """What to say to a student with no assigned focus whose games do show one.

    Learn, Chat and Play With Coach all read `active_objective`, so Home saying
    "I have not settled on your main focus yet" contradicted every other page
    for 11 of the 83 students with a coach file (measured 2026-12-09).
    """
    from services.coaching_objective import OBJECTIVE_TITLES, _practisable

    title = ((objective or {}).get("title") or "").strip()
    what = ((objective or {}).get("what_to_do") or "").strip()
    if not title or not what:
        return None
    topic = (objective or {}).get("topic_key")
    if topic in OBJECTIVE_TITLES and _practisable(topic):
        action = {"type": "practice", "href": f"/training/pattern/{topic}",
                  "label": "Practise this"}
    else:
        action = {"type": "review", "href": "/lab", "label": "Look at my games"}
    return {"message": f"{title}. {what}", "next_action": action}


async def _objective_for(db, user_id: str) -> Optional[Dict[str, Any]]:
    try:
        from services.coaching_objective import active_objective
        return await active_objective(db, user_id)
    except Exception as exc:                                   # noqa: BLE001
        logger.debug("coaching context: objective read failed: %s", exc)
        return None


def _no_focus_context(
    surface: str,
    reason: str,
    *,
    game_id: Optional[str] = None,
    analysed_games: Optional[int] = None,
    objective: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    wording = _objective_message(objective) or _no_focus_message(analysed_games)
    return validate_coaching_context({
        "schema_version": COACHING_CONTEXT_SCHEMA_VERSION,
        "context_id": f"ccv1:no-focus:{reason}",
        "surface": surface,
        "state": "no_focus",
        "primary_focus": None,
        "supporting_focuses": [],
        "elective": None,
        "evidence": {
            "eligibility": "insufficient",
            "verdict": "insufficient_evidence",
            "message": wording["message"],
        },
        "learner_projection": None,
        "next_action": dict(wording["next_action"]),
        "rollout": {"eligible": True, "reason": reason},
        "surface_context": _no_focus_surface_context(surface, game_id),
    })


def _authorized_supporting_focuses(
    runners_up: list[Dict[str, Any]], primary_topic: Optional[str]
) -> list[Dict[str, Any]]:
    """Project the first strictly Plan-authorized, distinct runner.

    Runners are ranking residue, not authorization. Missing quality identity
    therefore fails closed instead of inheriting the primary detector's grade.
    """
    from services.detector_quality import QualitySurface, is_authorized

    for runner in runners_up:
        if not isinstance(runner, dict):
            continue
        topic = runner.get("topic_key") or runner.get("topic")
        quality_id = runner.get("detector_quality_id")
        if not topic or topic == primary_topic or not quality_id:
            continue
        if not is_authorized(str(quality_id), QualitySurface.PLAN):
            continue
        return [{
            "topic_key": str(topic),
            "label": (
                runner.get("coaching_label")
                or runner.get("label")
                or str(topic).replace("_", " ").title()
            ),
            "detector_quality_id": str(quality_id),
            "evidence_count": runner.get("evidence_count"),
        }]
    return []


def _review_match_payload(
    observation: Dict[str, Any], quality_id: str
) -> Dict[str, Any]:
    return {
        "move_number": observation.get("move_number"),
        "move_san": observation.get("move_san"),
        "severity": observation.get("severity"),
        "topic_key": observation.get("missed_pattern"),
        "subtype": observation.get("subtype"),
        "detector_quality_id": quality_id,
    }


def _focus_handled_in_game(
    rows: list[Dict[str, Any]], quality_id: Optional[str]
) -> Optional[Dict[str, Any]]:
    """The student's own good moves at his focus, where the board proves them.

    Two focuses have an exact proof of doing it right: playing a checkmate, and
    putting pieces only on squares where they were safe. Anything else is left
    unsaid. A row without the proof is not evidence of anything.
    """
    if quality_id == "gap:missed_tactic:missed_mate":
        for row in rows:
            chance = (row.get("tactic_opportunity") or {}).get("mate_in_one") or {}
            if chance.get("eligible") is True and chance.get("fires") is False:
                return {
                    "move": {
                        "move_number": row.get("move_number"),
                        "move_san": row.get("move_san"),
                        "detector_quality_id": chance.get("quality_id"),
                    },
                    "found": f"You found checkmate with {row.get('move_san')}.",
                }
        return None

    if quality_id == "gap:piece_safety:destination_safety_exact":
        tested = 0
        for row in rows:
            fact = row.get("destination_safety_exact") or {}
            if fact.get("derivation_status") != "ok":
                return None
            if fact.get("eligible") is not True:
                continue
            loss = fact.get("net_material_loss_cp")
            if not isinstance(loss, (int, float)) or loss > 0:
                return None
            tested += 1
        if tested:
            return {
                "move": None,
                "found": (
                    "Every time you moved a piece where it could be taken, "
                    "taking it won your opponent nothing."
                ),
            }
    return None


async def _build_review_surface_context(
    db,
    user_id: str,
    game_id: Optional[str],
    primary: Dict[str, Any],
    supports: list[Dict[str, Any]],
) -> Dict[str, Any]:
    """Attach only existing, strictly Plan-authorized move observations."""
    if not game_id:
        return {
            "game_id": None,
            "focus_evidence_state": "not_requested",
            "primary_matches": [],
            "supporting_matches": [],
            "message": "Open a game to compare it with your current focus.",
        }

    if str(primary.get("instruction_source") or "").startswith("game_read"):
        # The words on the page are the habit's, the detector is the focus's.
        # Moves found by one say nothing about the other.
        return {
            "game_id": game_id,
            "focus_evidence_state": "not_compared",
            "primary_matches": [],
            "handled_matches": [],
            "supporting_matches": [],
            "message": None,
        }

    rows = await db.move_observations.find(
        {"user_id": user_id, "game_id": game_id},
        {
            "_id": 0,
            "move_number": 1,
            "move_san": 1,
            "missed_pattern": 1,
            "subtype": 1,
            "severity": 1,
            "tactic_opportunity.mate_in_one": 1,
            "destination_safety_exact": 1,
        },
    ).to_list(length=None)

    from services.detector_quality import (
        QualitySurface,
        gap_quality_id,
        is_authorized,
    )

    primary_quality_id = primary.get("detector_quality_id")
    support_ids = {
        support.get("detector_quality_id") for support in supports
        if support.get("detector_quality_id")
    }
    primary_matches: list[Dict[str, Any]] = []
    supporting_matches: list[Dict[str, Any]] = []
    seen: set[tuple[Any, str]] = set()
    for observation in rows:
        pattern = observation.get("missed_pattern")
        subtype = observation.get("subtype")
        if not pattern:
            continue
        quality_id = gap_quality_id(
            str(pattern), str(subtype) if subtype else None
        )
        if not is_authorized(quality_id, QualitySurface.PLAN):
            continue
        dedupe_key = (observation.get("move_number"), quality_id)
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        payload = _review_match_payload(observation, quality_id)
        if quality_id == primary_quality_id:
            primary_matches.append(payload)
        elif quality_id in support_ids:
            supporting_matches.append(payload)

    sort_key = lambda item: (
        item.get("move_number") is None,
        item.get("move_number") or 0,
    )
    primary_matches.sort(key=sort_key)
    supporting_matches.sort(key=sort_key)

    # Only misses used to be read here, and a game with none was told "what
    # you're working on didn't come up" -- said of a game won by the very
    # checkmate the student is learning to look for. Finding no miss is not
    # evidence that nothing came up, so with no proof either way say nothing.
    handled = _focus_handled_in_game(rows, primary_quality_id)
    handled_move = (handled or {}).get("move")
    if primary_matches and handled_move:
        state = "observed"
        message = (
            f"{handled['found']} You missed an earlier chance, so look at "
            "that again."
        )
    elif primary_matches:
        state = "observed"
        message = (
            "Your current check showed up in this game. Review these moves, "
            "then repeat the same check in later games until it becomes part "
            "of your thinking."
        )
    elif handled:
        state = "handled"
        message = f"{handled['found']} That is what you are working on."
    else:
        state = "not_observed"
        message = None
    return {
        "game_id": game_id,
        "focus_evidence_state": state,
        "primary_matches": primary_matches,
        "handled_matches": [handled_move] if handled_move else [],
        "supporting_matches": supporting_matches,
        "message": message,
    }


async def _build_surface_context(
    db,
    user_id: str,
    surface: str,
    game_id: Optional[str],
    primary: Dict[str, Any],
    supports: list[Dict[str, Any]],
    next_action: Dict[str, Any],
) -> Optional[Dict[str, Any]]:
    if surface == "review":
        return await _build_review_surface_context(
            db, user_id, game_id, primary, supports
        )
    if surface == "training":
        return {
            "assignment": {
                "type": "focus_practice",
                "focus_id": primary.get("focus_id"),
                "instruction_id": primary.get("instruction_id"),
                "instruction_text": primary.get("instruction_text"),
                "href": next_action.get("href"),
                "label": next_action.get("label"),
            }
        }
    return None


async def build_coaching_context(
    db,
    user_id: str,
    *,
    surface: str,
    game_id: Optional[str] = None,
) -> Optional[Dict[str, Any]]:
    """Build the one default-off cross-surface coaching presentation.

    Focus choice remains owned by ``user_active_focus`` through
    ``get_active_focus_bundle``. This function only validates and presents the
    chosen focus; it never selects a rival priority or creates a verdict.
    """
    if not _coaching_context_flag_enabled():
        return None
    if surface not in COACHING_CONTEXT_SURFACES:
        raise ValueError("unknown coaching context surface")

    user_doc = await db.users.find_one(
        {"user_id": user_id}, {"_id": 0, "role": 1, "feature_flags": 1}
    )
    from services.complete_coaching_access import get_complete_coaching_access
    complete_access = await get_complete_coaching_access(
        db, user_id, user_doc=user_doc
    )
    user_role = str((user_doc or {}).get("role") or "").strip().lower() or "user"
    legacy_eligible = _role_is_in_rollout(user_role)
    if not (legacy_eligible or complete_access.enabled):
        return None

    focus = await get_active_focus_bundle(db, user_id)
    if not focus:
        # One indexed count, so the no-focus wording can tell a genuinely new
        # student apart from one whose games are already in. Without it we told
        # a student with 118 analysed games that we needed more games.
        analysed = None
        try:
            analysed = await db.games.count_documents(
                {"user_id": user_id, "is_analyzed": True})
        except Exception as exc:                               # noqa: BLE001
            logger.debug("coaching context: game count failed: %s", exc)
        return _no_focus_context(surface, "enabled", game_id=game_id,
                                 analysed_games=analysed,
                                 objective=await _objective_for(db, user_id))

    from services.detector_quality import QualitySurface, is_authorized
    quality_id = focus.get("detector_quality_id")
    if not quality_id or not is_authorized(str(quality_id), QualitySurface.PLAN):
        return _no_focus_context(
            surface, "focus_not_plan_authorized", game_id=game_id
        )

    from services.coaching_objective import objective_title

    primary = {
        "focus_id": focus.get("focus_id"),
        "topic_key": focus.get("topic_key"),
        # The name Learn heads the same objective with.
        "label": (objective_title(focus.get("topic_key"))
                  or focus.get("topic_label")),
        "instruction_id": focus.get("instruction_id"),
        "instruction_text": focus.get("instruction_text"),
        "instruction_version": focus.get("instruction_version"),
        "detector_quality_id": str(quality_id),
    }
    supports = _authorized_supporting_focuses(
        focus.get("runners_up") or [], focus.get("topic_key")
    )
    pic = await get_pic_focus_projection(
        db,
        user_id,
        focus=focus,
    )

    # The state is decided on the VERIFIED instruction only, and is read off
    # the raw focus before anything below fills a display sentence. Filling
    # `instruction_text` first would move 59 of the 61 students who have a
    # focus out of `evidence_pending` and imply they hold a verified
    # instruction they do not have. The guard stays exactly where it was.
    has_verified_instruction = bool(
        primary["instruction_id"] and primary["instruction_text"]
    )

    if not has_verified_instruction:
        state = "evidence_pending"
        evidence = {
            "eligibility": "verified_focus_missing_instruction",
            "verdict": "measurement_pending",
            "message": None,
        }
        # Measured in a sandbox against production on 2026-12-09: of the 61
        # students with an authorized focus, only 2 carry an
        # `instruction_text`. `CanonicalFocusRail` renders that field as the
        # one sentence telling a student what to do, so for the other 59 the
        # rail showed a topic label, an internal note and a link to /lab -- it
        # never said what to work on. Home is supposed to answer exactly that.
        #
        # So give them the objective the coach itself teaches and practice
        # itself serves, from the one shared reader. These words are not an
        # invented teaching claim: they are either the focus topic's own
        # generic thinking goal or the student's measured habit rule, and
        # neither asserts that anything has improved.
        goal = await _objective_for(db, user_id)
        # A focus nothing can practise (time_management) gives way to the habit
        # his games show. The name has to give way with the words, or the rail
        # says "Giving the hard moves more time" over an instruction about his
        # king. 10 students on 2026-12-09.
        primary["label"] = (goal or {}).get("title") or primary["label"]

        what_to_do = ((goal or {}).get("what_to_do") or "").strip()
        if what_to_do:
            primary["instruction_text"] = what_to_do
            # Provenance travels with the sentence, so no later reader can
            # mistake it for the verified instruction it is standing in for.
            primary["instruction_is_verified"] = False
            primary["instruction_source"] = (goal or {}).get("chosen_from")

        practice_key = (goal or {}).get("topic_key")
        practisable = False
        if practice_key:
            try:
                from services.objective_practice import practice_objective_for
                practisable = practice_objective_for(practice_key) is not None
            except Exception:                                  # noqa: BLE001
                practisable = False

        if practisable:
            next_action = {
                "type": "practice",
                "href": f"/training/pattern/{practice_key}",
                "label": "Practise this",
            }
        else:
            next_action = {
                "type": "review",
                "href": "/lab",
                "label": "Look at my games",
            }
    else:
        pic_evidence = (pic or {}).get("evidence") or {}
        evidence = {
            "eligibility": (pic or {}).get("proof_eligibility") or "verified",
            "verdict": pic_evidence.get("verdict") or "measurement_pending",
            "message": pic_evidence.get("message"),
        }
        if pic and evidence["verdict"] not in (None, "measurement_pending"):
            state = "pic_outcome"
        else:
            state = "primary_with_support" if supports else "primary_only"
        next_action = (pic or {}).get("next_action") or {
            "type": "practice",
            "href": f"/training/pattern/{focus.get('topic_key')}",
            "label": "Practise this check",
        }

    focus_id = primary.get("focus_id") or "legacy"
    instruction_id = primary.get("instruction_id") or "pending"
    instruction_version = primary.get("instruction_version") or 0
    context = {
        "schema_version": COACHING_CONTEXT_SCHEMA_VERSION,
        "context_id": (
            f"ccv1:{focus_id}:{instruction_id}:{instruction_version}"
        ),
        "surface": surface,
        "state": state,
        "primary_focus": primary,
        "supporting_focuses": supports,
        "elective": None,
        "evidence": evidence,
        "learner_projection": (pic or {}).get("learner_state"),
        "next_action": next_action,
        "rollout": (
            complete_access.public_dict()
            if complete_access.enabled
            else {"eligible": True, "reason": "enabled"}
        ),
        "surface_context": await _build_surface_context(
            db,
            user_id,
            surface,
            game_id,
            primary,
            supports,
            next_action,
        ),
    }
    return validate_coaching_context(student_view_of_context(context))


def _days_between(a, b) -> Optional[int]:
    """Return floor((a - b) as days). a and b can be ISO strings or datetime.
    Returns None if either is unparseable."""
    a_dt = _to_dt(a)
    b_dt = _to_dt(b)
    if a_dt is None or b_dt is None:
        return None
    return max(0, (a_dt - b_dt).days)


def _to_dt(x):
    if x is None:
        return None
    if isinstance(x, datetime):
        return x if x.tzinfo else x.replace(tzinfo=timezone.utc)
    if isinstance(x, str):
        try:
            return datetime.fromisoformat(x.replace("Z", "+00:00"))
        except Exception:
            return None
    return None


def _pick_dominant_subtype(hist: Dict[str, Any]) -> Optional[str]:
    """Pick the highest-count MEANINGFUL subtype (excluding 'small_slip'
    and unverified_hint noise buckets)."""
    if not hist:
        return None
    meaningful = {
        st: d for st, d in hist.items()
        if st not in ("small_slip", "unverified_hint") and isinstance(d, dict)
    }
    pool = meaningful or hist
    return max(pool.items(), key=lambda kv: kv[1].get("count", 0))[0] if pool else None


async def get_active_strength_bundle(db, user_id: str) -> Optional[Dict[str, Any]]:
    """Companion reader for the user's active STRENGTH focus. Same collection,
    filtered by type='strength'. Returns None if unassigned."""
    s = await db[COLLECTION].find_one(
        {"user_id": user_id, "status": "active", "type": "strength"},
        {"_id": 0},
    )
    if not s:
        return None
    if s.get("kind") == "pattern":
        metric_key = str(s.get("metric_key") or "")
        pattern_id = metric_key
        if metric_key.startswith("pattern_") and metric_key.endswith("_rate"):
            pattern_id = metric_key[len("pattern_"):-len("_rate")]
        from services.detector_quality import (
            QualitySurface,
            can_influence,
            shape_quality_id,
        )
        if not can_influence(
            shape_quality_id(pattern_id), QualitySurface.PLAN
        ):
            return None
    return {
        "label": s.get("label"),
        "narrative": s.get("narrative"),
        "kind": s.get("kind"),
        "metric_key": s.get("metric_key"),
        "user_value": s.get("user_value"),
        "cohort_mean": s.get("cohort_mean"),
        "z_score": s.get("z_score"),
    }
