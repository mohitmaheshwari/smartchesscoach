"""Default-off Personal Curriculum contracts and Phase 4 read adapter.

The pure contracts validate the signed evidence rules. The Phase 4 adapter
composes those contracts from existing focus, knowledge, lesson, and memory
owners; it never copies lesson content or writes a mastery verdict.
"""
from __future__ import annotations

from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from enum import Enum
import hashlib
import json
import os
import re
from typing import Any, Dict, Mapping, Optional, Tuple
from urllib.parse import urlencode

from services.detector_quality import QualitySurface, is_authorized
from services.destination_safety_detector import FACT_VERSION


FEATURE_FLAG = "PERSONAL_CURRICULUM_ENABLED"
PERSONALIZED_TEACHING_FEATURE_FLAG = "PERSONALIZED_TEACHING_ENABLED"
CURRICULUM_SCHEMA_VERSION = "personal_curriculum.v1"
LESSON_RESULT_SCHEMA_VERSION = "lesson_result.v2"
CURRICULUM_SURFACE_SCHEMA_VERSION = "personal_curriculum.surface.v1"
HOME_DIAGNOSTIC_SCHEMA_VERSION = "home_replay_diagnostic.result.v1"
HOME_DIAGNOSTIC_FEATURE_FLAG = "HOME_REPLAY_DIAGNOSTIC_ENABLED"
ROLLOUT_ROLES_ENV = "PERSONAL_CURRICULUM_ROLES"
DEFAULT_ROLE = "user"   # routes/auth.py User.role default
PIC_SKILL_ID = "piece_safety_simple_hang"

PIC_CONTENT_KIND = "concept"

PIC_CONTENT_ID = "piece_safety.simple_hang"

PIC_CANONICAL_SOURCE = "personal_curriculum.piece_safety.v1"

# Version of the canonical PIC concept identity above. LessonResult v2
# requires the content version to travel with every evidence event so stored
# attempts cannot silently attach to a later lesson revision.
PIC_CONTENT_VERSION = "1"

PIC_LESSON_ID = "pic-piece-safety-v1"
_TRUE_VALUES = frozenset({"1", "true", "yes", "on"})


class ContractViolation(ValueError):
    """Raised when an adapter attempts to overstate curriculum evidence."""


class CurriculumOutcome(str, Enum):
    OBSERVE = "observe"
    REPAIR = "repair"
    EXPAND = "expand"
    CONTINUE = "continue"
    REVIEW = "review"
    APPLY = "apply"


class StudentState(str, Enum):
    NEW = "new"
    LEARNING = "learning"
    CAN_DO_WITH_HELP = "can_do_with_help"
    CAN_DO_ALONE = "can_do_alone"
    USED_IN_GAMES = "used_in_games"
    RELIABLE = "reliable"


class EvidenceStatus(str, Enum):
    TRUSTWORTHY = "trustworthy"
    SPARSE = "sparse"
    STALE = "stale"
    CONFLICTING = "conflicting"
    NOT_MEASURED = "not_measured"


class LessonCapability(str, Enum):
    DIAGNOSTIC = "diagnostic"
    TEACH = "teach"
    GUIDED_PRACTICE = "guided_practice"
    INDEPENDENT_PRACTICE = "independent_practice"
    REVIEW = "review"
    COACHED_APPLICATION = "coached_application"


class AttemptKind(str, Enum):
    EXPLANATION = "explanation"
    GUIDED = "guided"
    INDEPENDENT = "independent"
    REVIEW = "review"
    APPLICATION = "application"


class AssistanceKind(str, Enum):
    HINT = "hint"
    CORRECTION = "correction"
    GUIDED_LINE = "guided_line"
    ANSWER_REVEALED = "answer_revealed"


class ApplicationOutcome(str, Enum):
    NOT_MEASURED = "not_measured"
    APPLIED = "applied"
    MISSED = "missed"
    DID_NOT_OCCUR = "did_not_occur"
    UNCLEAR = "unclear"


class TeachingStage(str, Enum):
    DIAGNOSE = "diagnose"
    NOTICE = "notice"
    EXPLAIN = "explain"
    CONTRAST = "contrast"
    GUIDE = "guide"
    RECALL = "recall"
    MIX = "mix"
    TRANSFER = "transfer"
    APPLY = "apply"
    RETAIN = "retain"


class HelpAction(str, Enum):
    SHOW_ON_BOARD = "show_on_board"
    ASK_ONE_QUESTION = "ask_one_question"
    LET_ME_TRY = "let_me_try"


class EvidenceSourceType(str, Enum):
    LESSON = "lesson"
    MIXED_DRILL = "mixed_drill"
    COACHED_APPLICATION = "coached_application"
    ORGANIC_GAME = "organic_game"


class HomeDiagnosticConclusion(str, Enum):
    CONTROLLED_TRANSFER = "controlled_transfer"
    FAMILIAR_POSITION_ONLY = "familiar_position_only"
    PROMPTED_RECOGNITION = "prompted_recognition"
    CURRENT_LEARNING_NEED = "current_learning_need"
    NO_CONCLUSION = "no_conclusion"


@dataclass(frozen=True)
class HomeDiagnosticResult:
    conclusion: HomeDiagnosticConclusion
    target_results: Tuple[str, str]
    separate_soundness_issue: bool
    next_action: str
    component_outcomes: Mapping[str, Mapping[str, int]] = field(default_factory=dict)
    real_game_evidence: str = "not_measured"
    schema_version: str = HOME_DIAGNOSTIC_SCHEMA_VERSION

    def public_dict(self) -> Dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "conclusion": self.conclusion.value,
            "target_results": list(self.target_results),
            "separate_soundness_issue": self.separate_soundness_issue,
            "next_action": self.next_action,
            "component_outcomes": {
                str(kind): {
                    "asked": int(values.get("asked") or 0),
                    "demonstrated": int(values.get("demonstrated") or 0),
                }
                for kind, values in self.component_outcomes.items()
            },
            "real_game_evidence": self.real_game_evidence,
        }


def derive_home_diagnostic_result(
    attempts: Tuple[Mapping[str, Any], Mapping[str, Any]],
) -> HomeDiagnosticResult:
    """Map exactly two answer-hidden attempts to one bounded conclusion."""
    if len(attempts) != 2:
        raise ContractViolation("home diagnostic requires exactly two attempts")
    targets = tuple(str(item.get("target_result") or "unmeasured") for item in attempts)
    soundness = tuple(
        str((item.get("soundness") or {}).get("status") or "unmeasured")
        for item in attempts
    )
    separate_issue = "serious_problem" in soundness
    if any(value not in {"pass", "fail"} for value in targets) or any(
        value not in {"sound", "serious_problem"} for value in soundness
    ):
        conclusion = HomeDiagnosticConclusion.NO_CONCLUSION
    else:
        helped = any(bool(item.get("substantive_help")) for item in attempts)
        reasons = tuple(item.get("reasoning_consistent") for item in attempts)
        if targets == ("pass", "pass") and helped:
            conclusion = HomeDiagnosticConclusion.PROMPTED_RECOGNITION
        elif targets == ("pass", "pass") and reasons == (True, True):
            conclusion = HomeDiagnosticConclusion.CONTROLLED_TRANSFER
        elif targets[0] == "pass" and (
            targets[1] == "fail" or reasons[1] is not True
        ):
            conclusion = HomeDiagnosticConclusion.FAMILIAR_POSITION_ONLY
        else:
            conclusion = HomeDiagnosticConclusion.CURRENT_LEARNING_NEED
    actions = {
        HomeDiagnosticConclusion.CONTROLLED_TRANSFER: "quiet_coached_application",
        HomeDiagnosticConclusion.FAMILIAR_POSITION_ONLY: "teach_reusable_board_signal",
        HomeDiagnosticConclusion.PROMPTED_RECOGNITION: "build_pre_move_trigger",
        HomeDiagnosticConclusion.CURRENT_LEARNING_NEED: "teach_board_relationship",
        HomeDiagnosticConclusion.NO_CONCLUSION: "preserve_existing_home_action",
    }
    component_outcomes: Dict[str, Dict[str, int]] = {}
    for attempt in attempts:
        for component in attempt.get("reason_components") or []:
            kind = str(component.get("kind") or "")
            if not kind:
                continue
            bucket = component_outcomes.setdefault(
                kind,
                {"asked": 0, "demonstrated": 0},
            )
            bucket["asked"] += 1
            if component.get("correct") is True:
                bucket["demonstrated"] += 1
    return HomeDiagnosticResult(
        conclusion=conclusion,
        target_results=(targets[0], targets[1]),
        separate_soundness_issue=separate_issue,
        next_action=actions[conclusion],
        component_outcomes=component_outcomes,
    )


def personal_curriculum_enabled(
    env: Optional[Mapping[str, str]] = None,
) -> bool:
    """Return the default-off backend flag state."""
    source = os.environ if env is None else env
    return str(source.get(FEATURE_FLAG, "false")).strip().lower() in _TRUE_VALUES


def personalized_teaching_enabled(
    env: Optional[Mapping[str, str]] = None,
) -> bool:
    """Return the separate default-off personalized-delivery flag state."""
    source = os.environ if env is None else env
    return (
        str(source.get(PERSONALIZED_TEACHING_FEATURE_FLAG, "false"))
        .strip()
        .lower()
        in _TRUE_VALUES
    )


def home_replay_diagnostic_enabled(
    env: Optional[Mapping[str, str]] = None,
) -> bool:
    source = os.environ if env is None else env
    return (
        str(source.get(HOME_DIAGNOSTIC_FEATURE_FLAG, "false"))
        .strip()
        .lower()
        in _TRUE_VALUES
    )


async def _count_later_exact_misses(
    db,
    user_id: str,
    completed_at: Any,
) -> int:
    """Count exact misses in games played after the diagnostic.

    Observation ``derived_at`` is intentionally not used: an old game may be
    reprocessed after the diagnostic and must not be presented as a new miss.
    Dates with day-only precision are accepted only when strictly later, so a
    same-day game remains unmeasured rather than becoming a false claim.
    """
    observations = getattr(db, "move_observations", None)
    games = getattr(db, "games", None)
    if observations is None or games is None or not completed_at:
        return 0
    cursor = observations.find(
        {
            "user_id": user_id,
            "schema_version": {"$gte": 18},
            "destination_safety_exact.version": FACT_VERSION,
            "destination_safety_exact.fires": True,
        },
        {"_id": 0, "game_id": 1},
    )
    rows = await cursor.to_list(length=5000)
    game_ids = sorted({str(row.get("game_id")) for row in rows if row.get("game_id")})
    if not game_ids:
        return 0
    game_rows = await games.find(
        {"user_id": user_id, "game_id": {"$in": game_ids}},
        {"_id": 0, "game_id": 1, "date_played": 1},
    ).to_list(length=len(game_ids))
    from services.prescription_tracking_service import _normalize_game_date

    completed_day = _normalize_game_date(completed_at)
    if not completed_day:
        return 0
    later_ids = {
        str(game.get("game_id"))
        for game in game_rows
        if _normalize_game_date(game.get("date_played"))
        and _normalize_game_date(game.get("date_played")) > completed_day
    }
    return len(later_ids)


async def _home_replay_diagnostic_projection(
    db,
    user_id: str,
    primary: "CurriculumCandidate",
    *,
    env: Optional[Mapping[str, str]] = None,
) -> Optional[Dict[str, Any]]:
    from services.destination_safety_detector import QUALITY_ID

    if (
        not home_replay_diagnostic_enabled(env)
        or primary.detector_quality_id != QUALITY_ID
        or not is_authorized(QUALITY_ID, QualitySurface.PLAN)
    ):
        return None
    users = getattr(db, "users", None)
    if users is None:
        return None
    user = await users.find_one({"user_id": user_id}, {"_id": 0, "feature_flags": 1})
    enrollment = ((user or {}).get("feature_flags") or {}).get(
        "home_replay_diagnostic"
    ) or {}
    if enrollment.get("enabled") is not True:
        return None

    sessions = getattr(db, "learning_sessions", None)
    if sessions is None:
        return None
    session = await sessions.find_one(
        {
            "user_id": user_id,
            "lesson_type": "personalized_curriculum",
            "delivery_mode": "blind_diagnostic",
        },
        sort=[("updated_at", -1)],
    )
    if session:
        from services.teaching_engine import _public_personalized_session

        public = _public_personalized_session(session)
        state = (
            "result"
            if session.get("status") == "completed"
            else "connection"
            if public.get("awaiting_continue")
            else "reflection"
            if public.get("awaiting_reason")
            else "active"
        )
        if session.get("status") == "completed" and session.get("completed_at"):
            later_misses = await _count_later_exact_misses(
                db,
                user_id,
                session.get("completed_at"),
            )
            if later_misses:
                diagnostic_result = dict(public.get("diagnostic_result") or {})
                diagnostic_result.update({
                    "real_game_evidence": "missed",
                    "next_action": "return_to_board_relationship",
                })
                public["diagnostic_result"] = diagnostic_result
                state = "later_miss"
        return {
            "enabled": True,
            "state": state,
            "session": public,
        }

    from services.personalized_lesson_adapter import (
        LessonUnavailable,
        resolve_personalized_lesson,
    )
    try:
        # Preflight only. The actual pair is frozen atomically at session start.
        await resolve_personalized_lesson(
            db,
            user_id,
            content_kind="concept",
            content_id="piece_safety",
            params={"mode": "blind_diagnostic", "limit": 20},
        )
    except LessonUnavailable:
        return None
    return {
        "enabled": True,
        "state": "ready",
        "start": {
            "content_kind": "concept",
            "content_id": "piece_safety",
            "mode": "blind_diagnostic",
        },
    }


def personal_curriculum_rollout_roles(
    env: Optional[Mapping[str, str]] = None,
) -> set[str]:
    """Lower-cased, like every other rollout list: the role is lower-cased
    before the comparison, so `Admin` here would otherwise match nobody."""
    source = os.environ if env is None else env
    raw = str(source.get(ROLLOUT_ROLES_ENV, "admin,super_admin"))
    return {role.strip().lower() for role in raw.split(",") if role.strip()}


def personal_curriculum_eligible(
    user_role: Optional[str],
    env: Optional[Mapping[str, str]] = None,
) -> bool:
    """`all` in PERSONAL_CURRICULUM_ROLES means every student, through the
    same helper the coaching-context rollout uses (focus_bridge._role_matches,
    caece677a), so "everyone" means the same thing on every gate. Without
    `all`, a student with no role stays out, as before. The default is
    unchanged, so this on its own opens nothing."""
    from services.focus_bridge import ALL_ROLES, _role_matches

    if not personal_curriculum_enabled(env):
        return False
    roles = personal_curriculum_rollout_roles(env)
    if not user_role and ALL_ROLES not in roles:
        return False
    return _role_matches(user_role, roles)


def personalized_teaching_eligible(
    user_role: Optional[str],
    env: Optional[Mapping[str, str]] = None,
) -> bool:
    """Personalized delivery never widens the Personal Curriculum rollout."""
    return (
        personal_curriculum_eligible(user_role, env)
        and personalized_teaching_enabled(env)
    )


def _require_text(value: str, field_name: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise ContractViolation(f"{field_name} must be non-empty text")


def _iso_utc(value: datetime) -> str:
    if not isinstance(value, datetime) or value.tzinfo is None:
        raise ContractViolation("timestamps must be timezone-aware datetimes")
    return value.isoformat()


def _application_claim_authorized(quality_id: Optional[str]) -> bool:
    return bool(
        quality_id
        and is_authorized(str(quality_id), QualitySurface.MASTERY)
    )


@dataclass(frozen=True)
class CurriculumDestination:
    """A route to canonical content; never a copy of the lesson itself."""

    href: str
    medium: str
    capability: LessonCapability
    content_kind: str
    content_id: str
    canonical_source: str

    def __post_init__(self) -> None:
        _require_text(self.href, "destination.href")
        if not self.href.startswith("/"):
            raise ContractViolation("destination.href must be an app-relative route")
        _require_text(self.medium, "destination.medium")
        _require_text(self.content_kind, "destination.content_kind")
        _require_text(self.content_id, "destination.content_id")
        _require_text(self.canonical_source, "destination.canonical_source")
        if not isinstance(self.capability, LessonCapability):
            raise ContractViolation("destination.capability must be a LessonCapability")

    def public_dict(self) -> Dict[str, str]:
        return {
            "href": self.href,
            "medium": self.medium,
            "capability": self.capability.value,
            "lesson_kind": self.content_kind,
            "lesson_id": self.content_id,
        }


@dataclass(frozen=True)
class CurriculumJustification:
    """The three questions a recommendation has to answer.

    A card that says "work on time management" and nothing else cannot be
    argued with, by the player or by us. `why_subject` says what in HIS play
    put this here, `why_activity` says why we are reviewing rather than
    teaching (or the reverse), and `change_signal` names the observation that
    would move us off it -- so the recommendation is falsifiable instead of
    merely confident.

    The three strings are player-facing and stay free of counts; the numbers
    behind them live in `observed`, which the app and a reviewer can read
    without those figures being written at the player.
    """

    why_subject: str
    why_activity: str
    change_signal: str
    observed: Mapping[str, Any] = field(default_factory=dict)

    def __post_init__(self) -> None:
        for field_name in ("why_subject", "why_activity", "change_signal"):
            _require_text(getattr(self, field_name), field_name)

    def public_dict(self) -> Dict[str, Any]:
        return {
            "why_subject": self.why_subject,
            "why_activity": self.why_activity,
            "change_signal": self.change_signal,
            "observed": dict(self.observed),
        }


# One wording per outcome, so the same decision never gets two explanations on
# two surfaces. Keyed by outcome because the activity is what the outcome IS.
_JUSTIFICATION_TEXT: Mapping[CurriculumOutcome, Tuple[str, str, str]] = {
    CurriculumOutcome.REPAIR: (
        "This keeps turning up in your own recent games.",
        "We work on it directly, because it is still costing you positions.",
        "When it stops showing up in your games, we move on to something else.",
    ),
    CurriculumOutcome.REVIEW: (
        "You have worked on this before, with help.",
        "We check it without help, because help does not show whether you have it.",
        "Finding it unaided moves this on. Needing help again brings it back to teaching.",
    ),
    CurriculumOutcome.EXPAND: (
        "Your games are ready for this one next.",
        "We teach it first, and test it later without help.",
        "An unaided success moves this forward. Trouble with it makes it the main work.",
    ),
    CurriculumOutcome.OBSERVE: (
        "I have not seen enough of your play to name anything yet.",
        "We watch first rather than guess.",
        "A few more analysed games will let me choose.",
    ),
    CurriculumOutcome.APPLY: (
        "You have shown this with help, and your games give you chances to use it.",
        "We look for it in real play rather than in exercises.",
        "Using it unaided in a game settles it. Missing the chances returns it to practice.",
    ),
    CurriculumOutcome.CONTINUE: (
        "This is the work you already started.",
        "We carry on rather than start something new.",
        "Finishing it, or stalling on it, decides what comes next.",
    ),
}


def justify(
    outcome: CurriculumOutcome,
    observed: Optional[Mapping[str, Any]] = None,
) -> CurriculumJustification:
    """Derive the justification from the outcome, carrying the real counts."""
    try:
        why_subject, why_activity, change_signal = _JUSTIFICATION_TEXT[outcome]
    except KeyError:  # pragma: no cover - the enum is closed
        raise ContractViolation(
            f"No justification wording registered for outcome {outcome!r}"
        )
    return CurriculumJustification(
        why_subject=why_subject,
        why_activity=why_activity,
        change_signal=change_signal,
        observed=dict(observed or {}),
    )


@dataclass(frozen=True)
class CurriculumCandidate:
    """One already-selected candidate plus private evidence provenance."""

    outcome: CurriculumOutcome
    student_state: StudentState
    title: str
    reason: str
    evidence_summary: str
    evidence_status: EvidenceStatus
    destination: CurriculumDestination
    evidence_owner: str
    evidence_ref: Optional[str] = None
    detector_quality_id: Optional[str] = None
    # What was actually counted to put this card here. Not rendered at the
    # player; read by the app and by anyone auditing the choice.
    observed_evidence: Mapping[str, Any] = field(default_factory=dict)
    justification: Optional[CurriculumJustification] = None

    def __post_init__(self) -> None:
        if not isinstance(self.outcome, CurriculumOutcome):
            raise ContractViolation("outcome must be a CurriculumOutcome")
        if not isinstance(self.student_state, StudentState):
            raise ContractViolation("student_state must be a StudentState")
        if not isinstance(self.evidence_status, EvidenceStatus):
            raise ContractViolation("evidence_status must be an EvidenceStatus")
        if not isinstance(self.destination, CurriculumDestination):
            raise ContractViolation("destination must be a CurriculumDestination")
        for field_name in ("title", "reason", "evidence_summary", "evidence_owner"):
            _require_text(getattr(self, field_name), field_name)

        # Every candidate answers the three questions. A call site may pass a
        # richer one; nothing is allowed to go out without any.
        if self.justification is None:
            object.__setattr__(
                self,
                "justification",
                justify(self.outcome, self.observed_evidence),
            )

        if self.student_state == StudentState.RELIABLE:
            raise ContractViolation(
                "Reliable is not available until its delayed-recall and "
                "application thresholds are data-locked"
            )
        if (
            self.outcome in (CurriculumOutcome.REPAIR, CurriculumOutcome.APPLY)
            and self.evidence_status != EvidenceStatus.TRUSTWORTHY
        ):
            raise ContractViolation(
                "Repair and application decisions require trustworthy evidence"
            )
        if (
            self.outcome == CurriculumOutcome.APPLY
            or self.student_state == StudentState.USED_IN_GAMES
        ) and not _application_claim_authorized(self.detector_quality_id):
            raise ContractViolation(
                "Application claims require a Plan-grade opportunity detector"
            )

    @property
    def content_identity(self) -> Tuple[str, str]:
        return (
            self.destination.content_kind,
            self.destination.content_id,
        )

    def public_dict(self) -> Dict[str, Any]:
        """Return the player-response shape without internal evidence IDs."""
        return {
            "outcome": self.outcome.value,
            "state": self.student_state.value,
            "title": self.title,
            "reason": self.reason,
            "evidence": self.evidence_summary,
            "justification": (
                self.justification.public_dict() if self.justification else None
            ),
            "destination": self.destination.public_dict(),
        }


@dataclass(frozen=True)
class ComposedCurriculumDecision:
    primary: CurriculumCandidate
    generated_at: datetime
    review: Optional[CurriculumCandidate] = None

    def __post_init__(self) -> None:
        if not isinstance(self.primary, CurriculumCandidate):
            raise ContractViolation("primary must be a CurriculumCandidate")
        _iso_utc(self.generated_at)
        if self.review is not None:
            if not isinstance(self.review, CurriculumCandidate):
                raise ContractViolation("review must be a CurriculumCandidate")
            if self.review.outcome != CurriculumOutcome.REVIEW:
                raise ContractViolation(
                    "the optional secondary item must have the review outcome"
                )
            if self.review.content_identity == self.primary.content_identity:
                raise ContractViolation(
                    "primary and review cannot point to the same lesson"
                )

    def public_dict(self) -> Dict[str, Any]:
        identity = "|".join((
            self.primary.outcome.value,
            self.primary.destination.content_kind,
            self.primary.destination.content_id,
            self.review.destination.content_id if self.review else "",
        ))
        decision_id = "pcv1:" + hashlib.sha256(
            identity.encode("utf-8")
        ).hexdigest()[:16]
        return {
            "schema_version": CURRICULUM_SCHEMA_VERSION,
            "decision_id": decision_id,
            "generated_at": _iso_utc(self.generated_at),
            "primary": self.primary.public_dict(),
            "review": self.review.public_dict() if self.review else None,
            "plan_rules": {
                "primary_items": 1,
                "maximum_review_items": 1,
                "explore_replaces_plan": False,
            },
        }


def build_curriculum_decision(
    primary: CurriculumCandidate,
    *,
    generated_at: datetime,
    review: Optional[CurriculumCandidate] = None,
) -> Dict[str, Any]:
    """Pure contract builder used by stateless probes and future adapters."""
    return ComposedCurriculumDecision(
        primary=primary,
        review=review,
        generated_at=generated_at,
    ).public_dict()


def compose_personal_curriculum(
    primary: CurriculumCandidate,
    *,
    generated_at: datetime,
    review: Optional[CurriculumCandidate] = None,
    env: Optional[Mapping[str, str]] = None,
) -> Optional[Dict[str, Any]]:
    """Default-off entry point. Flag-off callers receive no replacement."""
    if not personal_curriculum_enabled(env):
        return None
    return build_curriculum_decision(
        primary,
        review=review,
        generated_at=generated_at,
    )


def resolve_endgame_destination(
    content_ref: str,
    *,
    capability: LessonCapability,
) -> CurriculumDestination:
    """Resolve an endgame reference through its canonical owner."""
    from services.endgame_theory_service import resolve_content_ref

    resolved = resolve_content_ref(content_ref)
    if not resolved:
        raise ContractViolation(
            f"unknown canonical endgame content reference: {content_ref}"
        )
    return CurriculumDestination(
        href=resolved["href"],
        medium="lesson",
        capability=capability,
        content_kind="endgame",
        content_id=resolved["lesson_id"],
        canonical_source=resolved["canonical_source"],
    )


def _focus_occurrence_count(focus: Mapping[str, Any]) -> int:
    sources = (
        focus.get("baseline_metric") or {},
        ((focus.get("evidence_summary") or {}).get("baseline") or {}),
    )
    for source in sources:
        for key in ("occurrence_count", "count", "misses", "value"):
            value = source.get(key) if isinstance(source, Mapping) else None
            if isinstance(value, (int, float)):
                return max(0, int(value))
    return 0


# Focus keys that describe clock use rather than a board pattern. Mirrors
# CLOCK_FOCUSES in frontend/src/pages/PrescribedTraining.jsx.
_CLOCK_TOPICS = frozenset({"time_management", "time_collapse", "time_pressure"})


def _parse_time_control(value: Any) -> Tuple[Optional[int], int]:
    """(base seconds, increment) from a PGN TimeControl value, or (None, 0).

    `games.time_control` does NOT hold this. It holds the platform's category
    string -- measured on one account's 400 most recent games, every value was
    "rapid", "blitz" or "untimed". The control itself only exists in the PGN
    tag: those same games are 600, 300+3 and 180+2. A clock focus reading the
    category cannot tell a ten-minute game from a three-minute one, which is
    the whole question.
    """
    text = str(value or "").strip()
    match = re.match(r"^(\d+)\+(\d+)$", text)
    if match:
        return int(match.group(1)), int(match.group(2))
    if text.isdigit():
        return int(text), 0
    return None, 0


async def clock_control_profile(
    db,
    user_id: str,
    *,
    recent_games: int = 120,
    limit: int = 900,
) -> Dict[str, Any]:
    """How often his flag falls, per time control he actually plays.

    A clock focus cannot choose an action without this. Losing on time in a
    three-minute game and losing on time in a long game are different
    problems, and only one of them is about how he uses a clock: the other is
    about which control he sits down to.

    Two windows, because they answer different questions and a single one
    gets this wrong. Measured on one account: over his whole record 600+0 is
    far and away his most-played control (550 games), but in the last month he
    played it THREE times -- he had moved to 300+3 on another site and loses
    30% of those on time. A profile built on the long window would have
    advised him about a control he has left.

    So `current` is the recent window and decides which control he actually
    plays now; `history` is the long window and is only used to see whether
    longer controls have ever treated him better.

    Reads `games`, an existing evidence owner.
    """
    # The control lives in the PGN tag, so it is extracted server-side with
    # $regexFind rather than shipping several megabytes of PGN to pull one
    # string out of each.
    rows = await db.games.aggregate(
        [
            {
                "$match": {
                    "user_id": user_id,
                    "played_at_utc": {"$ne": None},
                    "platform": {"$ne": "coach"},
                }
            },
            {"$sort": {"played_at_utc": -1}},
            {"$limit": limit},
            {
                "$project": {
                    "_id": 0,
                    "user_color": 1,
                    "result": 1,
                    "termination": 1,
                    "platform": 1,
                    # Read both: most rows carry only the category here, but
                    # some older imports did store the real control in it.
                    "time_control": 1,
                    "tag": {
                        "$regexFind": {
                            "input": {"$ifNull": ["$pgn", ""]},
                            "regex": r'\[TimeControl "([^"]+)"\]',
                        }
                    },
                }
            },
        ]
    ).to_list(limit)
    for row in rows:
        captures = ((row.get("tag") or {}).get("captures") or [None])
        # PGN tag first; fall back to the stored field, which is usually the
        # category ("rapid") and is then discarded by the parser anyway.
        row["time_control"] = captures[0] or row.get("time_control")

    def _group(subset, minimum: int) -> list:
        by_control: Dict[str, Dict[str, Any]] = {}
        for row in subset:
            if str(row.get("platform")) == "coach":
                continue
            base, increment = _parse_time_control(row.get("time_control"))
            if base is None:
                continue
            label = f"{base}+{increment}"
            colour = str(row.get("user_color") or "")
            result = str(row.get("result") or "")
            lost = (result == "1-0" and colour == "black") or (
                result == "0-1" and colour == "white"
            )
            bucket = by_control.setdefault(
                label,
                {
                    "games": 0,
                    "losses": 0,
                    "timeout_losses": 0,
                    "base_seconds": base,
                    "increment_seconds": increment,
                },
            )
            bucket["games"] += 1
            if lost:
                bucket["losses"] += 1
                if str(row.get("termination")) == "timeout":
                    bucket["timeout_losses"] += 1
        out = []
        for label, bucket in by_control.items():
            if bucket["games"] < minimum:
                continue
            bucket = dict(bucket, control=label)
            bucket["timeout_share_of_games"] = round(
                100.0 * bucket["timeout_losses"] / bucket["games"], 1
            )
            out.append(bucket)
        out.sort(key=lambda c: -c["games"])
        return out

    # rows arrive newest first
    controls = _group(rows[:recent_games], 5)
    history = _group(rows, 10)

    current = controls[0] if controls else None
    # Only a LONGER control, and only from the long window -- the point is to
    # find somewhere he has done better, which may be somewhere he has left.
    longer_better = min(
        (
            c
            for c in history
            if current and c["base_seconds"] > current["base_seconds"]
        ),
        key=lambda c: c["timeout_share_of_games"],
        default=None,
    )
    return {
        "counted_by": "games",
        "games_considered": len(rows),
        "recent_window_games": min(len(rows), recent_games),
        "controls": controls,
        "history_controls": history,
        "most_played": current,
        "lowest_timeout_control": longer_better,
        # True only when a longer control he ALREADY plays loses the flag at
        # less than half the rate of his usual one. A halving rather than a
        # chosen number of points, because no distribution has been looked at
        # to justify a points threshold; this is deliberately conservative and
        # is not data-locked. The per-control table is returned either way, so
        # a human can see what the rule is deciding from.
        "a_longer_control_would_help": bool(
            current
            and longer_better
            and current["timeout_share_of_games"] > 0
            and longer_better["timeout_share_of_games"]
            < current["timeout_share_of_games"] / 2.0
        ),
    }


def _repair_candidate(
    focus: Mapping[str, Any],
    clock_profile: Optional[Mapping[str, Any]] = None,
) -> Optional[CurriculumCandidate]:
    topic_key = str(focus.get("topic_key") or "").strip()
    occurrence_count = _focus_occurrence_count(focus)
    if not topic_key or occurrence_count < 3:
        return None
    # topic_label and coaching_narrative belong to the legacy FocusCard and
    # can contain internal percentages, corpus counts, and detector language.
    # Curriculum surfaces consume the reviewed player projection instead.
    from services.home_coach_conversation import get_player_safe_focus_copy
    player_copy = get_player_safe_focus_copy(topic_key)

    observed: Dict[str, Any] = {
        # Already computed above to pass the >=3 gate, then discarded. It is
        # the only number behind "several of your recent games".
        "recent_occurrences": occurrence_count,
        "topic_key": topic_key,
        "counted_by": "user_active_focus via services/focus_bridge.py",
    }
    clock_justification = None
    if topic_key in _CLOCK_TOPICS and clock_profile:
        observed["clock_profile"] = dict(clock_profile)
        if clock_profile.get("a_longer_control_would_help"):
            # Puzzles cannot train clock use, and neither can a lesson. When
            # one control he already plays loses the flag far less often, the
            # lever is which control he sits down to -- say that instead of
            # promising practice that cannot reach it.
            clock_justification = CurriculumJustification(
                why_subject=(
                    "Your clock is ending these games, not your moves."
                ),
                why_activity=(
                    "This one is not a lesson. The lever is the time control "
                    "you choose to play."
                ),
                change_signal=(
                    "A control you can finish without hurrying takes this off "
                    "the list."
                ),
                observed=observed,
            )
    return CurriculumCandidate(
        outcome=CurriculumOutcome.REPAIR,
        student_state=StudentState.LEARNING,
        title=player_copy["title"],
        reason=player_copy["reason"],
        evidence_summary="I found this in several of your recent games.",
        evidence_status=EvidenceStatus.TRUSTWORTHY,
        destination=CurriculumDestination(
            # A clock focus has no puzzle pool -- puzzles cannot train clock
            # use. Claiming "puzzles" sent a time_management player to a board
            # that read "No puzzles for Tactical Training yet". The frontend
            # guard catches it now, but the card should not promise a medium
            # that does not exist for the topic.
            href=f"/training/pattern/{topic_key}",
            medium=("time_profile" if topic_key in _CLOCK_TOPICS else "puzzles"),
            capability=LessonCapability.GUIDED_PRACTICE,
            content_kind="concept",
            content_id=topic_key,
            canonical_source="user_active_focus via services/focus_bridge.py",
        ),
        evidence_owner="user_active_focus via services/focus_bridge.py",
        evidence_ref=str(focus.get("focus_id") or "") or None,
        observed_evidence=observed,
        justification=clock_justification,
        detector_quality_id=(
            str(focus.get("detector_quality_id"))
            if focus.get("detector_quality_id")
            else None
        ),
    )


def _knowledge_destination(
    focus: Mapping[str, Any],
    action: Mapping[str, Any],
) -> CurriculumDestination:
    kind = str(focus.get("e2_kind") or focus.get("kind") or "concept")
    content_ref = str(focus.get("content_ref") or "")
    if kind in {"endgame", "mate_pattern"}:
        return resolve_endgame_destination(
            content_ref,
            capability=LessonCapability.TEACH,
        )
    canonical_source = {
        "opening": "backend/data/opening_curriculum.json",
        "trap": "backend/data/traps.json",
        "trap_set": "backend/data/traps.json",
        "concept": "backend/data/theory/tactical_patterns.json",
    }.get(kind, "backend/data/coaching/skill_tree.json")
    return CurriculumDestination(
        href=str(action.get("href") or "/play-with-coach"),
        medium=str(action.get("medium") or "lesson"),
        capability=LessonCapability.TEACH,
        content_kind=kind,
        content_id=str(content_ref or focus.get("skill_id")),
        canonical_source=canonical_source,
    )


def _knowledge_candidate(
    focus: Mapping[str, Any],
    *,
    band_name: str,
) -> CurriculumCandidate:
    from services.today_composer import _action_for_band

    stats = focus.get("stats") or {}
    seen = max(0, int(stats.get("seen") or 0))
    failed = max(0, int(stats.get("failed") or 0))
    if seen:
        reason = (
            "This has started to show up in your games. "
            "Now is a good time to learn it."
        )
        evidence = "I have seen this once or twice, and now is a good time to work on it."
        evidence_status = EvidenceStatus.SPARSE
    else:
        reason = (
            "This is a useful next idea for your level. "
            "I have not seen enough of it in your games to judge it yet."
        )
        evidence = (
            "I am suggesting it because it helps at your level, "
            "not because you made a mistake."
        )
        evidence_status = EvidenceStatus.NOT_MEASURED
    if failed:
        reason = (
            "This has started to cause trouble in your games. "
            "Let us learn it before it becomes a habit."
        )
    action = _action_for_band(band_name, dict(focus))
    return CurriculumCandidate(
        outcome=CurriculumOutcome.EXPAND,
        student_state=StudentState.LEARNING if seen else StudentState.NEW,
        title=str(focus.get("label") or "Your next chess idea"),
        reason=reason,
        evidence_summary=evidence,
        evidence_status=evidence_status,
        destination=_knowledge_destination(focus, action),
        evidence_owner="coach_memory.learning.skills",
        evidence_ref=str(focus.get("skill_id") or "") or None,
        observed_evidence={
            "skill_id": str(focus.get("skill_id") or "") or None,
            "seen_before": bool(seen),
            "caused_trouble": bool(failed),
            "band": band_name,
            "counted_by": "coach_memory.learning.skills",
        },
    )


def _observe_candidate(analyzed_games: int) -> CurriculumCandidate:
    remaining = max(1, 5 - analyzed_games)
    reason = (
        f"Play or import {remaining} more game"
        f"{'' if remaining == 1 else 's'} so I can choose from your own play."
    )
    return CurriculumCandidate(
        outcome=CurriculumOutcome.OBSERVE,
        student_state=StudentState.NEW,
        title="Let me learn how you play",
        reason=reason,
        evidence_summary=(
            "I have not seen enough of your games to choose a personal lesson yet."
        ),
        evidence_status=EvidenceStatus.SPARSE,
        destination=CurriculumDestination(
            href="/play-with-coach",
            medium="live_game",
            capability=LessonCapability.DIAGNOSTIC,
            content_kind="diagnostic",
            content_id="coached_game",
            canonical_source="coach game session",
        ),
        evidence_owner="games",
        observed_evidence={
            "analyzed_games": analyzed_games,
            "games_still_wanted": remaining,
            "counted_by": "games",
        },
    )


def _personalized_candidate(
    candidate: CurriculumCandidate,
) -> CurriculumCandidate:
    """Route a supported canonical lesson through the shared workspace."""
    destination = candidate.destination
    # "opening" is deliberately NOT in this set. Mohit, 2026-09-25, opening
    # Caro-Kann from Progress: "it should have opened in an opening page, so
    # it would have been better to teach ... it's not a puzzle."
    #
    # He is right, and the override was doing exactly the wrong thing: it
    # fires only when supports_personalized_lesson_identity() says the
    # opening HAS theory and move steps, so the better the opening's content
    # the more certain it was to be replaced by a single-position puzzle.
    # today_composer already builds the correct href (/openings/{key}), and
    # /openings/:openingKey -> OpeningLesson.jsx is routed and rich: for
    # caro_kann it serves 10 lesson move steps, 2 traps, 2 variations, 3
    # middlegame plans and 4 golden rules against the workspace's one
    # position.
    #
    # Nothing is lost by not routing openings here: OpeningLesson.jsx posts
    # engine2/skill-seen for opening_{key}, opening_{key}_white/_black AND
    # trap_set_{key}, so study still registers on the skill tree.
    #
    # concept / trap / trap_set / endgame stay — for those the workspace IS
    # the right surface.
    if destination.content_kind not in {
        "concept",
        "trap",
        "trap_set",
        "endgame",
    }:
        return candidate
    from services.personalized_lesson_adapter import (
        personalized_lesson_source_ref,
        supports_personalized_lesson_identity,
    )

    if not supports_personalized_lesson_identity(
        destination.content_kind,
        destination.content_id,
    ):
        return candidate
    canonical_source = personalized_lesson_source_ref(
        destination.content_kind,
        destination.content_id,
    )
    if not canonical_source:
        return candidate
    query = urlencode({
        "personalized": "1",
        "kind": destination.content_kind,
        "lesson": destination.content_id,
    })
    return replace(
        candidate,
        destination=replace(
            destination,
            href=f"/training?{query}",
            medium="personalized_lesson",
            canonical_source=canonical_source,
        ),
    )


async def _with_latest_lesson_state(
    db,
    user_id: str,
    candidate: CurriculumCandidate,
) -> CurriculumCandidate:
    """Project only the highest state an exact personalized lesson proved."""
    sessions = getattr(db, "learning_sessions", None)
    if sessions is None:
        return candidate
    latest = await sessions.find_one(
        {
            "user_id": user_id,
            "lesson_type": "personalized_curriculum",
            "content_kind": candidate.destination.content_kind,
            "content_id": candidate.destination.content_id,
        },
        {
            "_id": 0,
            "highest_earned_state": 1,
            "updated_at": 1,
        },
        sort=[("updated_at", -1)],
    )
    if not latest:
        return candidate
    allowed = {
        StudentState.LEARNING,
        StudentState.CAN_DO_WITH_HELP,
        StudentState.CAN_DO_ALONE,
    }
    try:
        proved = StudentState(str(latest.get("highest_earned_state") or ""))
    except ValueError:
        return candidate
    if proved not in allowed:
        return candidate
    rank = {
        StudentState.NEW: 0,
        StudentState.LEARNING: 1,
        StudentState.CAN_DO_WITH_HELP: 2,
        StudentState.CAN_DO_ALONE: 3,
    }
    if rank.get(proved, 0) <= rank.get(candidate.student_state, 0):
        return candidate
    return replace(candidate, student_state=proved)


def _stored_datetime(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    if isinstance(value, str):
        try:
            parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
            return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)
        except ValueError:
            return None
    return None


async def _due_personalized_review(
    db,
    user_id: str,
    *,
    analyzed_games: int,
    now: datetime,
) -> Optional[CurriculumCandidate]:
    sessions = getattr(db, "learning_sessions", None)
    if sessions is None:
        return None
    latest = await sessions.find_one(
        {
            "user_id": user_id,
            "lesson_type": "personalized_curriculum",
            "status": "completed",
        },
        {
            "_id": 0,
            "content_kind": 1,
            "content_id": 1,
            "skill_id": 1,
            "highest_earned_state": 1,
            "descriptor": 1,
            "completed_at": 1,
            "analyzed_games_at_completion": 1,
        },
        sort=[("completed_at", -1)],
    )
    if not latest:
        return None
    try:
        state = StudentState(str(latest.get("highest_earned_state") or ""))
    except ValueError:
        return None
    if state not in {StudentState.CAN_DO_WITH_HELP, StudentState.CAN_DO_ALONE}:
        return None

    baseline = latest.get("analyzed_games_at_completion")
    games_since = (
        max(0, analyzed_games - int(baseline))
        if isinstance(baseline, (int, float))
        else 0
    )
    completed_at = _stored_datetime(latest.get("completed_at"))
    elapsed = (now - completed_at) if completed_at else timedelta(0)
    game_due = games_since >= 3
    backstop_due = elapsed >= timedelta(days=21)
    if not game_due and not backstop_due:
        return None

    descriptor = latest.get("descriptor") or {}
    kind = str(latest.get("content_kind") or descriptor.get("kind") or "")
    lesson_id = str(latest.get("content_id") or descriptor.get("id") or "")
    canonical_source = str(descriptor.get("canonical_source") or "")
    if not kind or not lesson_id or not canonical_source:
        return None
    query = urlencode({
        "personalized": "1",
        "kind": kind,
        "lesson": lesson_id,
        "review": "1",
    })
    if game_due:
        reason = (
            f"You have played {games_since} analyzed games since this lesson. "
            "Let us see whether you can find the idea again without help."
        )
        evidence = (
            "The review is due because you have new game evidence since the lesson."
        )
        evidence_status = EvidenceStatus.TRUSTWORTHY
    else:
        reason = (
            "It has been at least 21 days. This is a check-in, not proof from "
            "new games."
        )
        evidence = "No new game evidence is being claimed for this check-in."
        evidence_status = EvidenceStatus.STALE
    return CurriculumCandidate(
        outcome=CurriculumOutcome.REVIEW,
        student_state=state,
        title=str(descriptor.get("title") or "Review your lesson"),
        reason=reason,
        evidence_summary=evidence,
        evidence_status=evidence_status,
        destination=CurriculumDestination(
            href=f"/training?{query}",
            medium="personalized_lesson",
            capability=LessonCapability.REVIEW,
            content_kind=kind,
            content_id=lesson_id,
            canonical_source=canonical_source,
        ),
        evidence_owner="learning_sessions",
        evidence_ref=str(latest.get("skill_id") or lesson_id),
        observed_evidence={
            # Deliberately named games, not opportunities. Nobody has checked
            # that these games CONTAINED a chance to use the idea, so a review
            # falling due is "time has passed with play in it", not evidence
            # that he had chances and took them.
            "analyzed_games_since_lesson": games_since,
            "opportunities_since_lesson": None,
            "lesson_id": lesson_id,
            "counted_by": "learning_sessions",
        },
    )


def _evidence_watermark(
    primary: CurriculumCandidate,
    *,
    analyzed_games: int,
    focus: Optional[Mapping[str, Any]],
    knowledge: Optional[Mapping[str, Any]],
) -> str:
    payload = {
        "outcome": primary.outcome.value,
        "content": primary.content_identity,
        "games": min(analyzed_games, 5),
        "focus_id": (focus or {}).get("focus_id"),
        "focus_started": (focus or {}).get("started_at"),
        "focus_count": _focus_occurrence_count(focus or {}),
        "knowledge_stats": (knowledge or {}).get("stats") or {},
    }
    encoded = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()[:20]


async def _persist_active_plan(
    db,
    user_id: str,
    *,
    decision: Mapping[str, Any],
    primary: CurriculumCandidate,
    evidence_watermark: str,
    now: datetime,
) -> Dict[str, Any]:
    from services.coach_memory import get_or_create_memory

    await get_or_create_memory(db, user_id)
    memory_doc = await db.coach_memory.find_one(
        {"user_id": user_id},
        {"_id": 0, "learning.active_curriculum": 1},
    )
    existing = (
        ((memory_doc or {}).get("learning") or {}).get("active_curriculum")
        or {}
    )
    selected_at = (
        existing.get("selected_at")
        if (
            existing.get("decision_id") == decision["decision_id"]
            and existing.get("evidence_watermark") == evidence_watermark
        )
        else _iso_utc(now)
    )
    reference = {
        "decision_id": decision["decision_id"],
        "outcome": primary.outcome.value,
        "content_kind": primary.destination.content_kind,
        "content_id": primary.destination.content_id,
        "selected_at": selected_at,
        "evidence_watermark": evidence_watermark,
        "resume_destination": primary.destination.href,
    }
    if existing != reference:
        await db.coach_memory.update_one(
            {"user_id": user_id},
            {
                "$set": {
                    "learning.active_curriculum": reference,
                    "updated_at": _iso_utc(now),
                }
            },
        )
    return reference


async def build_player_curriculum(
    db,
    user_id: str,
    *,
    generated_at: Optional[datetime] = None,
    env: Optional[Mapping[str, str]] = None,
) -> Dict[str, Any]:
    """Compose the one read-only Phase 4 decision shared by Home and Learn."""
    now = generated_at or datetime.now(timezone.utc)
    if now.tzinfo is None:
        raise ContractViolation("generated_at must be timezone-aware")

    user_doc = await db.users.find_one(
        {"user_id": user_id},
        {"_id": 0, "role": 1, "feature_flags": 1},
    )
    # A plain student's row has no role; the auth model reads that as "user"
    # (routes/auth.py User.role), and so must this gate, or one student passes
    # the lesson gate (routes/training.py) and fails this one.
    role = (user_doc or {}).get("role") or DEFAULT_ROLE
    from services.complete_coaching_access import get_complete_coaching_access

    complete_access = await get_complete_coaching_access(
        db,
        user_id,
        user_doc=user_doc,
        env=env,
    )
    if not personal_curriculum_enabled(env):
        return {
            "enabled": False,
            "schema_version": CURRICULUM_SURFACE_SCHEMA_VERSION,
            "rollout": {"eligible": False, "reason": "flag_disabled"},
        }
    if complete_access.paused:
        return {
            "enabled": False,
            "paused": True,
            "schema_version": CURRICULUM_SURFACE_SCHEMA_VERSION,
            "message": complete_access.public_dict().get("message"),
            "rollout": complete_access.public_dict(),
        }
    legacy_eligible = personal_curriculum_eligible(role, env)
    if not (legacy_eligible or complete_access.enabled):
        return {
            "enabled": False,
            "schema_version": CURRICULUM_SURFACE_SCHEMA_VERSION,
            "rollout": {
                "eligible": False,
                "reason": complete_access.reason,
            },
        }

    analyzed_games = await db.games.count_documents(
        {"user_id": user_id, "is_analyzed": True}
    )
    focus = None
    knowledge = None
    primary = None
    if analyzed_games >= 5:
        from services.focus_bridge import get_active_focus_bundle
        from services.today_composer import (
            _detect_band,
            pick_knowledge_focus,
        )

        focus = await get_active_focus_bundle(db, user_id)
        focus_topic = str((focus or {}).get("topic_key") or "").strip()
        clock_profile = (
            await clock_control_profile(db, user_id)
            if focus_topic in _CLOCK_TOPICS
            else None
        )
        primary = _repair_candidate(focus or {}, clock_profile)
        knowledge = await pick_knowledge_focus(db, user_id)
        if primary is None and knowledge is not None:
            primary = _knowledge_candidate(
                knowledge,
                band_name=await _detect_band(db, user_id),
            )
    if primary is None:
        primary = _observe_candidate(analyzed_games)

    personalized_enabled = bool(
        personalized_teaching_enabled(env)
        and (legacy_eligible or complete_access.enabled)
    )
    if personalized_enabled:
        primary = _personalized_candidate(primary)
        primary = await _with_latest_lesson_state(db, user_id, primary)

    review_candidate = None
    if personalized_enabled:
        review_candidate = await _due_personalized_review(
            db,
            user_id,
            analyzed_games=analyzed_games,
            now=now,
        )
        if review_candidate and review_candidate.content_identity == primary.content_identity:
            primary = review_candidate
            review_candidate = None

    decision = build_curriculum_decision(
        primary,
        generated_at=now,
        review=review_candidate,
    )
    naturally_next = None
    if primary.outcome == CurriculumOutcome.REPAIR and knowledge is not None:
        next_candidate = _knowledge_candidate(
            knowledge,
            band_name=str((focus or {}).get("rating_band") or "beginner_high"),
        )
        if personalized_enabled:
            next_candidate = _personalized_candidate(next_candidate)
        naturally_next = {
            "title": next_candidate.title,
            "reason": "We will return to this after your current focus.",
            "destination": next_candidate.destination.public_dict(),
        }

    watermark = _evidence_watermark(
        primary,
        analyzed_games=analyzed_games,
        focus=focus,
        knowledge=knowledge,
    )
    active_plan = await _persist_active_plan(
        db,
        user_id,
        decision=decision,
        primary=primary,
        evidence_watermark=watermark,
        now=now,
    )
    teaching_profile = None
    if (
        personalized_enabled
        and primary.outcome != CurriculumOutcome.OBSERVE
        and primary.destination.medium == "personalized_lesson"
    ):
        from services.personal_teaching_profile import (
            build_personal_teaching_profile,
        )

        teaching_profile = await build_personal_teaching_profile(
            db,
            user_id,
            skill_id=primary.destination.content_id,
            canonical_lesson={
                "kind": primary.destination.content_kind,
                "id": primary.destination.content_id,
                "canonical_source": primary.destination.canonical_source,
                "content_version": "resolved_at_session_start",
            },
        )
    from services.personal_teaching_profile import build_player_understanding

    player_understanding = await build_player_understanding(
        db,
        user_id,
        decision=decision,
    )
    home_diagnostic = await _home_replay_diagnostic_projection(
        db,
        user_id,
        primary,
        env=env,
    )
    return {
        "enabled": True,
        "schema_version": CURRICULUM_SURFACE_SCHEMA_VERSION,
        "decision": decision,
        "naturally_next": naturally_next,
        "active_plan": {
            "decision_id": active_plan["decision_id"],
            "selected_at": active_plan["selected_at"],
        },
        "rollout": (
            complete_access.public_dict()
            if complete_access.enabled
            else {"eligible": True, "reason": "enabled_for_role"}
        ),
        "personalized_teaching": {
            "enabled": personalized_enabled,
            # Per-lesson delivery shaping. Only built when the destination is
            # a personalized lesson, so a clock focus leaves it null -- that
            # is correct, and it is why the player-level view below exists
            # separately rather than being squeezed into this slot.
            "profile": teaching_profile,
        },
        # What the app knows about the player, read from the existing owners.
        # Present for every decision, including the ones with no lesson.
        "player_understanding": player_understanding,
        "home_diagnostic": home_diagnostic,
    }


@dataclass(frozen=True)
class LessonResult:
    """Shared evidence event emitted by future lesson adapters."""

    content_kind: str
    content_id: str
    canonical_source: str
    content_version: str
    attempt_kind: AttemptKind
    occurred_at: datetime
    skill_id: Optional[str] = None
    primary_skill_id: Optional[str] = None
    stage: Optional[TeachingStage] = None
    correct: Optional[bool] = None
    assistance: Tuple[AssistanceKind, ...] = ()
    requested_help: Tuple[HelpAction, ...] = ()
    position_id: Optional[str] = None
    board_verified: bool = False
    distinct_position: bool = False
    prediction_correct: Optional[bool] = None
    reason_choice: Optional[str] = None
    reasoning_consistent: Optional[bool] = None
    reason_components: Tuple[Mapping[str, Any], ...] = ()
    misconception: Optional[str] = None
    corrective_action: Optional[str] = None
    source_type: EvidenceSourceType = EvidenceSourceType.LESSON
    application_outcome: ApplicationOutcome = ApplicationOutcome.NOT_MEASURED
    detector_quality_id: Optional[str] = None
    detector_version: Optional[str] = None
    grader_version: Optional[str] = None
    evidence_owner: Optional[str] = None
    evidence_ref: Optional[str] = None
    time_control: Optional[str] = None
    under_time_pressure: Optional[bool] = None
    source_event_id: Optional[str] = None
    attempt_id: Optional[str] = None
    response_move_uci: Optional[str] = None
    response_time_ms: Optional[int] = None
    first_answer: Optional[bool] = None
    retry_index: Optional[int] = None
    assistance_measured: bool = True
    evidence_complete: bool = True
    evidence_limitations: Tuple[str, ...] = ()
    rating: Optional[int] = None
    rating_source: Optional[str] = None
    rating_platform: Optional[str] = None
    rating_sample_games: Optional[int] = None
    rating_as_of: Optional[str] = None
    admission_version: Optional[str] = None
    admission_fingerprint: Optional[str] = None
    proof_contract_version: Optional[str] = None

    def __post_init__(self) -> None:
        for field_name in (
            "content_kind",
            "content_id",
            "canonical_source",
            "content_version",
        ):
            _require_text(getattr(self, field_name), field_name)
        if not isinstance(self.attempt_kind, AttemptKind):
            raise ContractViolation("attempt_kind must be an AttemptKind")
        if not isinstance(self.application_outcome, ApplicationOutcome):
            raise ContractViolation(
                "application_outcome must be an ApplicationOutcome"
            )
        _iso_utc(self.occurred_at)
        if any(not isinstance(item, AssistanceKind) for item in self.assistance):
            raise ContractViolation("assistance entries must be AssistanceKind values")
        if any(not isinstance(item, HelpAction) for item in self.requested_help):
            raise ContractViolation("requested_help entries must be HelpAction values")
        if self.stage is not None and not isinstance(self.stage, TeachingStage):
            raise ContractViolation("stage must be a TeachingStage")
        if not isinstance(self.source_type, EvidenceSourceType):
            raise ContractViolation("source_type must be an EvidenceSourceType")
        for field_name in ("skill_id", "primary_skill_id"):
            value = getattr(self, field_name)
            if value is not None:
                _require_text(value, field_name)
        for field_name in (
            "correct",
            "prediction_correct",
            "reasoning_consistent",
            "under_time_pressure",
        ):
            value = getattr(self, field_name)
            if value is not None and not isinstance(value, bool):
                raise ContractViolation(f"{field_name} must be boolean or absent")
        if not isinstance(self.board_verified, bool):
            raise ContractViolation("board_verified must be boolean")
        if not isinstance(self.distinct_position, bool):
            raise ContractViolation("distinct_position must be boolean")
        if self.source_event_id is not None:
            _require_text(self.source_event_id, "source_event_id")
        for field_name in (
            "attempt_id",
            "response_move_uci",
            "rating_source",
            "rating_platform",
            "rating_as_of",
            "admission_version",
            "admission_fingerprint",
            "proof_contract_version",
        ):
            value = getattr(self, field_name)
            if value is not None:
                _require_text(value, field_name)
        if self.response_move_uci is not None and not re.fullmatch(
            r"[a-h][1-8][a-h][1-8][qrbn]?",
            self.response_move_uci.lower(),
        ):
            raise ContractViolation("response_move_uci must be a UCI move")
        if self.response_time_ms is not None and (
            isinstance(self.response_time_ms, bool)
            or not isinstance(self.response_time_ms, int)
            or self.response_time_ms < 0
        ):
            raise ContractViolation("response_time_ms must be a non-negative integer")
        if self.first_answer is not None and not isinstance(self.first_answer, bool):
            raise ContractViolation("first_answer must be boolean or absent")
        if self.retry_index is not None and (
            isinstance(self.retry_index, bool)
            or not isinstance(self.retry_index, int)
            or self.retry_index < 0
        ):
            raise ContractViolation("retry_index must be a non-negative integer")
        if not isinstance(self.assistance_measured, bool):
            raise ContractViolation("assistance_measured must be boolean")
        if not isinstance(self.evidence_complete, bool):
            raise ContractViolation("evidence_complete must be boolean")
        if not isinstance(self.evidence_limitations, tuple):
            raise ContractViolation("evidence_limitations must be a tuple")
        if any(
            not isinstance(item, str) or not item.strip()
            for item in self.evidence_limitations
        ):
            raise ContractViolation("evidence_limitations entries must be non-empty")
        if not self.evidence_complete and not self.evidence_limitations:
            raise ContractViolation(
                "incomplete evidence requires an explicit limitation"
            )
        if self.rating is not None and (
            isinstance(self.rating, bool)
            or not isinstance(self.rating, int)
            or self.rating <= 0
        ):
            raise ContractViolation("rating must be a positive integer")
        if self.rating is not None and not self.rating_source:
            raise ContractViolation("rating_source is required with rating")
        if self.rating_sample_games is not None and (
            isinstance(self.rating_sample_games, bool)
            or not isinstance(self.rating_sample_games, int)
            or self.rating_sample_games < 0
        ):
            raise ContractViolation(
                "rating_sample_games must be a non-negative integer"
            )
        for component in self.reason_components:
            if not isinstance(component, Mapping):
                raise ContractViolation("reason_components entries must be mappings")
            _require_text(str(component.get("kind") or ""), "reason_component.kind")
            if not isinstance(component.get("correct"), bool):
                raise ContractViolation("reason_component.correct must be boolean")
        if self.attempt_kind in (
            AttemptKind.GUIDED,
            AttemptKind.INDEPENDENT,
            AttemptKind.REVIEW,
        ):
            _require_text(self.position_id or "", "position_id")
        if self.attempt_kind == AttemptKind.APPLICATION:
            if self.correct is not None:
                raise ContractViolation(
                    "application evidence uses application_outcome, not correct"
                )
            if self.application_outcome == ApplicationOutcome.NOT_MEASURED:
                raise ContractViolation(
                    "application attempts require an explicit opportunity outcome"
                )
            if self.source_type not in (
                EvidenceSourceType.COACHED_APPLICATION,
                EvidenceSourceType.ORGANIC_GAME,
            ):
                raise ContractViolation(
                    "application attempts must preserve coached or organic source"
                )
        elif self.application_outcome != ApplicationOutcome.NOT_MEASURED:
            raise ContractViolation(
                "only application attempts may carry an application outcome"
            )

    def earned_state(self) -> Optional[StudentState]:
        """Return only the state this single event can honestly prove."""
        if self.attempt_kind == AttemptKind.EXPLANATION:
            return StudentState.LEARNING

        if not self.evidence_complete:
            return (
                None
                if self.attempt_kind == AttemptKind.APPLICATION
                else StudentState.LEARNING
            )

        if self.attempt_kind == AttemptKind.APPLICATION:
            if (
                self.application_outcome == ApplicationOutcome.APPLIED
                and self.source_type == EvidenceSourceType.ORGANIC_GAME
                and _application_claim_authorized(self.detector_quality_id)
            ):
                return StudentState.USED_IN_GAMES
            return None

        if self.correct is not True:
            return StudentState.LEARNING

        if self.attempt_kind == AttemptKind.GUIDED:
            return StudentState.CAN_DO_WITH_HELP

        effective_help = tuple(
            item for item in self.requested_help
            if item != HelpAction.LET_ME_TRY
        )
        if self.assistance or effective_help:
            return StudentState.CAN_DO_WITH_HELP

        if self.reasoning_consistent is False:
            return StudentState.LEARNING
        if any(component.get("correct") is not True for component in self.reason_components):
            return StudentState.LEARNING

        if self.board_verified and self.distinct_position:
            return StudentState.CAN_DO_ALONE

        return StudentState.LEARNING

    def event_dict(self) -> Dict[str, Any]:
        earned = self.earned_state()
        stage = self.stage or {
            AttemptKind.EXPLANATION: TeachingStage.EXPLAIN,
            AttemptKind.GUIDED: TeachingStage.GUIDE,
            AttemptKind.INDEPENDENT: TeachingStage.TRANSFER,
            AttemptKind.REVIEW: TeachingStage.RETAIN,
            AttemptKind.APPLICATION: TeachingStage.APPLY,
        }[self.attempt_kind]
        payload = {
            "schema_version": LESSON_RESULT_SCHEMA_VERSION,
            "lesson": {
                "kind": self.content_kind,
                "id": self.content_id,
                "canonical_source": self.canonical_source,
                "content_version": self.content_version,
                "skill_id": self.skill_id or self.content_id,
                "primary_skill_id": self.primary_skill_id or self.skill_id or self.content_id,
            },
            "attempt": {
                "id": self.attempt_id,
                "kind": self.attempt_kind.value,
                "stage": stage.value,
                "correct": self.correct,
                "assistance": [item.value for item in self.assistance],
                "requested_help": [item.value for item in self.requested_help],
                "position_id": self.position_id,
                "board_verified": self.board_verified,
                "distinct_position": self.distinct_position,
                "prediction_correct": self.prediction_correct,
                "reason_choice": self.reason_choice,
                "reasoning_consistent": self.reasoning_consistent,
                "reason_components": [
                    dict(component) for component in self.reason_components
                ],
                "misconception": self.misconception,
                "corrective_action": self.corrective_action,
                "grader_version": self.grader_version,
                "response_move_uci": self.response_move_uci,
                "response_time_ms": self.response_time_ms,
                "first_answer": self.first_answer,
                "retry_index": self.retry_index,
                "assistance_measured": self.assistance_measured,
                "evidence_complete": self.evidence_complete,
                "evidence_limitations": list(self.evidence_limitations),
            },
            "application": {
                "outcome": self.application_outcome.value,
                "source_type": self.source_type.value,
                "detector_quality_id": self.detector_quality_id,
                "detector_version": self.detector_version,
                "plan_authorized": _application_claim_authorized(
                    self.detector_quality_id
                ),
                "time_control": self.time_control,
                "under_time_pressure": self.under_time_pressure,
            },
            "provenance": {
                "owner": self.evidence_owner,
                "ref": self.evidence_ref,
                **(
                    {"admission_version": self.admission_version}
                    if self.admission_version is not None
                    else {}
                ),
                **(
                    {"admission_fingerprint": self.admission_fingerprint}
                    if self.admission_fingerprint is not None
                    else {}
                ),
                **(
                    {"proof_contract_version": self.proof_contract_version}
                    if self.proof_contract_version is not None
                    else {}
                ),
            },
            "occurred_at": _iso_utc(self.occurred_at),
            "source_event_id": self.source_event_id,
            "earned_state": earned.value if earned else None,
        }
        if any(
            value is not None
            for value in (
                self.rating,
                self.rating_source,
                self.rating_platform,
                self.rating_sample_games,
                self.rating_as_of,
            )
        ):
            payload["rating"] = {
                "value": self.rating,
                "source": self.rating_source,
                "platform": self.rating_platform,
                "sample_games": self.rating_sample_games,
                "as_of": self.rating_as_of,
            }
        return payload

    @classmethod
    def from_event_dict(cls, payload: Mapping[str, Any]) -> "LessonResult":
        """Rehydrate stored evidence and reject forged earned-state claims."""
        if payload.get("schema_version") != LESSON_RESULT_SCHEMA_VERSION:
            raise ContractViolation("unsupported lesson result schema")
        lesson = payload.get("lesson")
        attempt = payload.get("attempt")
        application = payload.get("application")
        if not all(isinstance(item, Mapping) for item in (lesson, attempt, application)):
            raise ContractViolation("lesson result sections are incomplete")
        occurred_at = str(payload.get("occurred_at") or "")
        try:
            parsed_at = datetime.fromisoformat(occurred_at.replace("Z", "+00:00"))
        except (TypeError, ValueError) as exc:
            raise ContractViolation("lesson result occurred_at is invalid") from exc
        try:
            provenance = payload.get("provenance")
            if not isinstance(provenance, Mapping):
                provenance = {}
            rating = payload.get("rating")
            if not isinstance(rating, Mapping):
                rating = {}
            raw_limitations = attempt.get("evidence_limitations", ())
            evidence_limitations = (
                tuple(raw_limitations)
                if isinstance(raw_limitations, (list, tuple))
                else raw_limitations
            )
            result = cls(
                content_kind=str(lesson.get("kind") or ""),
                content_id=str(lesson.get("id") or ""),
                canonical_source=str(lesson.get("canonical_source") or ""),
                content_version=str(lesson.get("content_version") or ""),
                skill_id=lesson.get("skill_id"),
                primary_skill_id=lesson.get("primary_skill_id"),
                attempt_kind=AttemptKind(str(attempt.get("kind") or "")),
                occurred_at=parsed_at,
                stage=TeachingStage(str(attempt.get("stage") or "")),
                correct=attempt.get("correct"),
                assistance=tuple(
                    AssistanceKind(str(item))
                    for item in (attempt.get("assistance") or [])
                ),
                requested_help=tuple(
                    HelpAction(str(item))
                    for item in (attempt.get("requested_help") or [])
                ),
                position_id=attempt.get("position_id"),
                board_verified=bool(attempt.get("board_verified")),
                distinct_position=bool(attempt.get("distinct_position")),
                prediction_correct=attempt.get("prediction_correct"),
                reason_choice=attempt.get("reason_choice"),
                reasoning_consistent=attempt.get("reasoning_consistent"),
                reason_components=tuple(attempt.get("reason_components") or ()),
                misconception=attempt.get("misconception"),
                corrective_action=attempt.get("corrective_action"),
                grader_version=attempt.get("grader_version"),
                attempt_id=attempt.get("id"),
                response_move_uci=attempt.get("response_move_uci"),
                response_time_ms=attempt.get("response_time_ms"),
                first_answer=attempt.get("first_answer"),
                retry_index=attempt.get("retry_index"),
                assistance_measured=(
                    attempt.get("assistance_measured")
                    if "assistance_measured" in attempt
                    else True
                ),
                evidence_complete=(
                    attempt.get("evidence_complete")
                    if "evidence_complete" in attempt
                    else True
                ),
                evidence_limitations=evidence_limitations,
                source_type=EvidenceSourceType(
                    str(application.get("source_type") or "")
                ),
                application_outcome=ApplicationOutcome(
                    str(application.get("outcome") or "")
                ),
                detector_quality_id=application.get("detector_quality_id"),
                detector_version=application.get("detector_version"),
                evidence_owner=provenance.get("owner"),
                evidence_ref=provenance.get("ref"),
                admission_version=provenance.get("admission_version"),
                admission_fingerprint=provenance.get("admission_fingerprint"),
                proof_contract_version=provenance.get("proof_contract_version"),
                rating=rating.get("value"),
                rating_source=rating.get("source"),
                rating_platform=rating.get("platform"),
                rating_sample_games=rating.get("sample_games"),
                rating_as_of=rating.get("as_of"),
                time_control=application.get("time_control"),
                under_time_pressure=application.get("under_time_pressure"),
                source_event_id=payload.get("source_event_id"),
            )
        except (TypeError, ValueError) as exc:
            raise ContractViolation("lesson result enum value is invalid") from exc
        earned = result.earned_state()
        recomputed = earned.value if earned else None
        if payload.get("earned_state") != recomputed:
            raise ContractViolation("stored earned_state does not match evidence")
        return result
