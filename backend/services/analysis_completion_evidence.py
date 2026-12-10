"""Canonical observation and learning-evidence completion for analyzed games.

Both imported games and completed Play With Coach games already own a stored
analysis.  This module is the one additive chokepoint that turns that stored
analysis into move observations and source-aware learning evidence.  It does
not run an engine, define a chess detector, choose a focus, or own mastery.
"""

from __future__ import annotations

import asyncio
import logging

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Mapping, Optional, Tuple

from services.concept_contract_registry import complete_coaching_system_enabled
from services.focus_bridge import DESTINATION_SAFETY_FACT_VERSION
from services.focus_game_service import summarize_pic_observations
from services.standard_chess import is_variant_game
from services.personal_curriculum import AssistanceKind, EvidenceSourceType
from services.review_learning_adapter import (
    application_results_from_observations,
    build_shadow_learning_event,
    store_shadow_lesson_results,
    store_shadow_lesson_results_sync,
)


COMPLETION_VERSION = "analysis_completion_evidence.v1"
PWC_EVIDENCE_MODES = frozenset(
    {"practice_assisted", "checkpoint_unassisted", "just_play"}
)
DESTINATION_SAFETY_QUALITY_ID = (
    "gap:piece_safety:destination_safety_exact"
)


logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class AnalysisEvidenceContext:
    source_type: EvidenceSourceType
    origin: str
    evidence_mode: str
    assistance: Tuple[AssistanceKind, ...] = ()
    assistance_measured: bool = True
    focus_id: Optional[str] = None
    instruction_id: Optional[str] = None

    def __post_init__(self) -> None:
        if self.source_type not in (
            EvidenceSourceType.ORGANIC_GAME,
            EvidenceSourceType.COACHED_APPLICATION,
        ):
            raise ValueError("analysis evidence source must be organic or coached")
        if not str(self.origin or "").strip():
            raise ValueError("analysis evidence origin is required")
        if not str(self.evidence_mode or "").strip():
            raise ValueError("analysis evidence mode is required")
        if any(not isinstance(item, AssistanceKind) for item in self.assistance):
            raise ValueError("analysis evidence assistance is invalid")
        if not isinstance(self.assistance_measured, bool):
            raise ValueError("assistance_measured must be boolean")


def external_game_context() -> AnalysisEvidenceContext:
    """Preserve the existing imported-game identity and event keys."""
    return AnalysisEvidenceContext(
        source_type=EvidenceSourceType.ORGANIC_GAME,
        origin="external_game_observation",
        evidence_mode="ordinary_play",
    )


def effective_pwc_evidence_mode(
    requested_mode: Any,
    *,
    game_mode: str,
    has_verified_focus: bool,
) -> str:
    """Fail closed when a session cannot honestly be a focus checkpoint."""
    requested = str(requested_mode or "").strip()
    if requested not in PWC_EVIDENCE_MODES:
        requested = "practice_assisted" if game_mode == "coach" else "just_play"
    if requested == "practice_assisted" and game_mode != "coach":
        return "just_play"
    if requested == "checkpoint_unassisted" and (
        game_mode != "play" or not has_verified_focus
    ):
        return "just_play"
    return requested


def pwc_checkpoint_focus_available(primary: Mapping[str, Any]) -> bool:
    return bool(
        primary.get("focus_id")
        and primary.get("instruction_id")
        and primary.get("detector_quality_id")
        == DESTINATION_SAFETY_QUALITY_ID
    )


def pwc_game_context(session: Mapping[str, Any]) -> AnalysisEvidenceContext:
    primary = ((session.get("coaching_context") or {}).get("primary_focus") or {})
    mode = effective_pwc_evidence_mode(
        session.get("evidence_mode"),
        game_mode=str(session.get("game_mode") or "coach"),
        has_verified_focus=pwc_checkpoint_focus_available(primary),
    )
    assistance = (
        (AssistanceKind.GUIDED_LINE,)
        if mode == "practice_assisted"
        else ()
    )
    return AnalysisEvidenceContext(
        source_type=EvidenceSourceType.COACHED_APPLICATION,
        origin=f"pwc_{mode}_observation",
        evidence_mode=mode,
        assistance=assistance,
        assistance_measured=True,
        focus_id=str(primary.get("focus_id") or "") or None,
        instruction_id=str(primary.get("instruction_id") or "") or None,
    )


def _prepare(
    *,
    user_id: str,
    game: Mapping[str, Any],
    analysis: Mapping[str, Any],
    context: AnalysisEvidenceContext,
) -> Dict[str, Any]:
    from services.move_observation_deriver import derive_observations_for_game

    game_id = str(game.get("game_id") or "")
    user_color = str(game.get("user_color") or "")
    if not user_id or not game_id or user_color not in {"white", "black"}:
        raise ValueError("analysis completion requires user, game and user color")
    # Habits, concepts and mastery are all counted from these observations.
    if is_variant_game(game):
        raise ValueError("a chess variant is not evidence about a student's chess")
    stockfish_analysis = analysis.get("stockfish_analysis") or {}
    observations = derive_observations_for_game(
        stockfish_analysis=stockfish_analysis,
        game_id=game_id,
        user_id=user_id,
        user_color=user_color,
        decryption_v5_data=analysis.get("decryption_v5_data"),
        opening_deviation=analysis.get("opening_deviation"),
        # The clocks are read from the PGN. Without it every observation the
        # worker wrote had time_spent_seconds / time_left_seconds / time_flag
        # empty; only the backfill script passed it (found 2026-11-09).
        pgn=game.get("pgn"),
    )
    results = application_results_from_observations(
        game_id=game_id,
        observations=observations,
        occurred_at=(
            game.get("date_played")
            or game.get("imported_at")
            or analysis.get("analyzed_at")
            or analysis.get("created_at")
            or datetime.now(timezone.utc)
        ),
        include_handled=complete_coaching_system_enabled(),
        source_type=context.source_type,
        assistance=context.assistance,
        assistance_measured=context.assistance_measured,
    )
    events = [
        build_shadow_learning_event(result, origin=context.origin)
        for result in results
    ]
    summary = summarize_pic_observations(
        observations,
        proof_detector_id=DESTINATION_SAFETY_FACT_VERSION,
    )
    return {
        "game_id": game_id,
        "observations": observations,
        "events": events,
        "summary": summary,
    }


def _marker(prepared: Mapping[str, Any], context: AnalysisEvidenceContext) -> Dict[str, Any]:
    return {
        "version": COMPLETION_VERSION,
        "idempotency_key": (
            f"{COMPLETION_VERSION}:{prepared['game_id']}:{context.origin}"
        ),
        "source_type": context.source_type.value,
        "evidence_mode": context.evidence_mode,
        "assisted": bool(context.assistance),
        "assistance_measured": context.assistance_measured,
        "observations": len(prepared["observations"]),
        "application_events": len(prepared["events"]),
        "summary": dict(prepared["summary"]),
        "completed_at": datetime.now(timezone.utc),
    }


def _pwc_envelope(
    prepared: Mapping[str, Any], context: AnalysisEvidenceContext
) -> Optional[Dict[str, Any]]:
    if context.source_type != EvidenceSourceType.COACHED_APPLICATION:
        return None
    return {
        "version": 1,
        "idempotency_key": (
            f"pwc:{prepared['game_id']}:move-observation-v18:"
            f"{context.evidence_mode}"
        ),
        "focus_id": context.focus_id,
        "instruction_id": context.instruction_id,
        "environment": "coach",
        "evidence_mode": context.evidence_mode,
        "assisted": bool(context.assistance),
        "proof_detector_id": DESTINATION_SAFETY_FACT_VERSION,
        "summary": dict(prepared["summary"]),
        "mastery_eligible": False,
        "resolution_eligible": context.evidence_mode == "checkpoint_unassisted",
        "verdict": (
            "checkpoint_measured"
            if context.evidence_mode == "checkpoint_unassisted"
            else (
                "practice_recorded"
                if context.evidence_mode == "practice_assisted"
                else "discovery_only"
            )
        ),
        "measured_at": datetime.now(timezone.utc),
    }


def complete_analyzed_game_evidence_sync(
    db: Any,
    *,
    user_id: str,
    game: Mapping[str, Any],
    analysis: Mapping[str, Any],
    context: Optional[AnalysisEvidenceContext] = None,
) -> Dict[str, Any]:
    """Synchronous worker entrypoint; safe to call repeatedly."""
    context = context or external_game_context()
    prepared = _prepare(
        user_id=user_id,
        game=game,
        analysis=analysis,
        context=context,
    )
    for observation in prepared["observations"]:
        db.move_observations.update_one(
            {
                "user_id": observation["user_id"],
                "game_id": observation["game_id"],
                "move_number": observation["move_number"],
            },
            {"$set": observation},
            upsert=True,
        )

    focus_envelope = None
    if context.source_type == EvidenceSourceType.ORGANIC_GAME:
        from services.focus_game_service import record_pic_game_evidence_sync

        focus_envelope = record_pic_game_evidence_sync(
            db, user_id, dict(game), prepared["observations"]
        )
    if prepared["events"]:
        store_shadow_lesson_results_sync(
            db.learning_sessions,
            user_id=user_id,
            events=prepared["events"],
        )

    # The 48 concept detectors, connected 2026-11-30. Until that date their
    # recorder was called by no production path, so eleven CAPTION-grade
    # detectors had never emitted anything. Non-fatal by the same rule as the
    # observation write above: a detector bug must not fail a game's analysis.
    # Everything it writes is held off every surface by
    # detector_quality.RUNTIME_UNVALIDATED until its output has been read.
    concept_evidence = None
    try:
        from services.concept_application_evidence import (
            record_concept_evidence_sync,
        )

        concept_evidence = record_concept_evidence_sync(
            db, user_id=user_id, game=game, analysis=analysis,
        )
    except Exception as concept_err:                           # noqa: BLE001
        logger.warning(
            "[CONCEPT-EVIDENCE] completion failed (non-fatal, retryable): %s",
            concept_err,
        )

    marker = _marker(prepared, context)
    db.games.update_one(
        {"user_id": user_id, "game_id": prepared["game_id"]},
        {"$set": {"analysis_evidence_completion": marker}},
    )
    return {
        **marker,
        "observations_data": prepared["observations"],
        "focus_envelope": focus_envelope,
        "pwc_evidence": _pwc_envelope(prepared, context),
        "concept_evidence": concept_evidence,
    }


async def complete_analyzed_game_evidence(
    db: Any,
    *,
    user_id: str,
    game: Mapping[str, Any],
    analysis: Mapping[str, Any],
    context: AnalysisEvidenceContext,
) -> Dict[str, Any]:
    """Async Play With Coach entrypoint; safe to call repeatedly."""
    # Reading every move of a game is seconds of pure thinking. Done here on the
    # event loop it froze the whole server for every student -- 8 s for a
    # forty-move game on a quiet PC (2026-12-10) -- and the one whose game had just
    # ended waited for the coach's last words behind it. It only reads what it
    # is handed, so it can think on a thread of its own.
    prepared = await asyncio.to_thread(
        _prepare,
        user_id=user_id,
        game=game,
        analysis=analysis,
        context=context,
    )
    for observation in prepared["observations"]:
        await db.move_observations.update_one(
            {
                "user_id": observation["user_id"],
                "game_id": observation["game_id"],
                "move_number": observation["move_number"],
            },
            {"$set": observation},
            upsert=True,
        )
    if prepared["events"]:
        await store_shadow_lesson_results(
            db.learning_sessions,
            user_id=user_id,
            events=prepared["events"],
        )

    # Concept detectors, connected 2026-11-30. Same contract as the sync
    # path: non-fatal, idempotent, and held off every surface by
    # detector_quality.RUNTIME_UNVALIDATED until its output has been read.
    try:
        from services.concept_application_evidence import (
            record_concept_evidence,
        )

        await record_concept_evidence(
            db, user_id=user_id, game=game, analysis=analysis,
        )
    except Exception as concept_err:                           # noqa: BLE001
        logger.warning(
            "[CONCEPT-EVIDENCE] async completion failed (non-fatal): %s",
            concept_err,
        )

    # The observations this game just wrote are what the behavioural block is
    # measured from, so refresh it here -- immediately after they land, and
    # nowhere else.
    #
    # Without this the block keeps the values its dataclass was born with.
    # Scanned in production 2026-09-22: all 69 players carried an identical
    # 10.0/15.0/8.0 for move times and 0.5 for post-blunder accuracy, because
    # _update_behavioral_profile never assigns those fields at all. That is
    # also why behavioral_coaching_layer diagnoses 53 of 57 players as
    # nothing -- every gate it opens reads one of them.
    #
    # Never fatal: a failure here must not cost the analysis that produced
    # the observations, which is the valuable part.
    try:
        from services.player_identity import PlayerIdentityService

        await PlayerIdentityService(db).refresh_behaviour_from_observations(
            user_id
        )
    except Exception:  # noqa: BLE001 - evidence must survive a profile failure
        logger.warning(
            "behaviour refresh failed for %s after game %s",
            user_id,
            prepared["game_id"],
            exc_info=True,
        )

    marker = _marker(prepared, context)
    await db.games.update_one(
        {"user_id": user_id, "game_id": prepared["game_id"]},
        {"$set": {"analysis_evidence_completion": marker}},
    )
    return {
        **marker,
        "observations_data": prepared["observations"],
        "focus_envelope": None,
        "pwc_evidence": _pwc_envelope(prepared, context),
    }


__all__ = [
    "AnalysisEvidenceContext",
    "COMPLETION_VERSION",
    "PWC_EVIDENCE_MODES",
    "complete_analyzed_game_evidence",
    "complete_analyzed_game_evidence_sync",
    "effective_pwc_evidence_mode",
    "external_game_context",
    "pwc_checkpoint_focus_available",
    "pwc_game_context",
]
