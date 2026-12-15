"""
Coach Game Session - Core session management for Play With Coach

Step 1: Bare Session Infrastructure
- Session persistence in MongoDB
- Legal move validation via python-chess
- Board state tracking
- Coach responding with engine move
- Session lifecycle: start → move → coach move → end → summary

No interception, no CPR, no identity yet.
"""

import chess
import chess.engine
from datetime import datetime, timezone
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field, asdict
from enum import Enum
import uuid
import asyncio
import logging
from motor.motor_asyncio import AsyncIOMotorDatabase

logger = logging.getLogger(__name__)

from config import STOCKFISH_PATH as _CONFIGURED_STOCKFISH_PATH
STOCKFISH_PATH = _CONFIGURED_STOCKFISH_PATH or "/usr/games/stockfish"


def public_session_document(session_payload: Dict[str, Any]) -> Dict[str, Any]:
    """Remove internal rollout and shadow evidence from a browser payload."""
    visible = dict(session_payload)
    visible.pop("pwc_v2_shadow_enabled", None)
    decisions = visible.get("coaching_decisions")
    if isinstance(decisions, list):
        visible["coaching_decisions"] = [
            {
                key: value
                for key, value in decision.items()
                if key != "pwc_v2_shadow"
            }
            if isinstance(decision, dict)
            else decision
            for decision in decisions
        ]
    if isinstance(visible.get("coaching_context"), dict):
        from services.focus_bridge import student_view_of_context

        visible["coaching_context"] = student_view_of_context(
            visible["coaching_context"]
        )
    if visible.get("home_lesson"):
        visible["coaching_context"] = show_home_lesson(
            visible.get("coaching_context"), visible["home_lesson"])
    return visible


def checkpoint_may_run(primary_focus: Dict[str, Any],
                       home_lesson: Optional[Dict[str, Any]]) -> bool:
    """The destination-safety checkpoint runs on a verified focus, and stays
    quiet for a game opened on a different Home 2 lesson, so the student
    hears one lesson."""
    from services.analysis_completion_evidence import (
        pwc_checkpoint_focus_available,
    )

    return bool(pwc_checkpoint_focus_available(primary_focus or {})
                and (not home_lesson or home_lesson.get("piece_safety")))


def show_home_lesson(context: Optional[Dict[str, Any]],
                     lesson: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """A game opened from Home 2's "Play a game" says the lesson Home 2 just
    taught, under the name and in the words Home 2 used.

    Pure, and for the student's eyes only: the saved focus, the opponent's
    teaching focus, the scoreboard and the progress records keep reading the
    stored context exactly as it was (coordinator, 14 Dec, option A)."""
    if not isinstance(lesson, dict) or not lesson.get("instruction_text"):
        return context
    said = {"label": lesson.get("label"),
            "instruction_text": lesson["instruction_text"],
            "instruction_source": "home_2_lesson"}
    if not isinstance(context, dict):
        # No saved focus: the lesson is all the game has to say.
        return {"primary_focus": said}
    primary = context.get("primary_focus")
    if not isinstance(primary, dict):
        return dict(context, primary_focus=said)
    return dict(context, primary_focus=dict(primary, **said))


class SessionStatus(str, Enum):
    ACTIVE = "active"
    COMPLETED = "completed"
    ABANDONED = "abandoned"
    RESIGNED = "resigned"


class GameResult(str, Enum):
    WIN = "win"
    LOSS = "loss"
    DRAW = "draw"
    ONGOING = "ongoing"


@dataclass
class CoachGameSession:
    """Represents a single Play With Coach game session"""
    session_id: str
    user_id: str
    status: SessionStatus
    user_color: str  # "white" or "black"
    
    # Game state
    fen_history: List[str] = field(default_factory=list)
    move_history: List[Dict] = field(default_factory=list)  # [{move, by, timestamp, fen_before}]
    current_fen: str = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
    
    # Time control (15+10 rapid)
    time_control: str = "15+10"
    user_time_remaining: float = 900.0  # 15 minutes in seconds
    coach_time_remaining: float = 900.0
    increment: float = 10.0

    # Game mode: "coach" (with captions) or "play" (pure chess)
    game_mode: str = "coach"
    # Stored at session creation so rollout changes cannot switch an active
    # game's interaction controller halfway through.
    experience_version: str = "legacy"
    # Read-only PWC V2 policy comparison. This never changes the selected
    # experience or authorizes a player-facing V2 decision.
    pwc_v2_shadow_enabled: bool = False
    # Started on the second Play with Coach page. Kept through every save, and
    # left out of the document of any other game.
    pwc2: bool = False
    # Evidence intent is separate from presentation mode.  Coach mode is
    # assisted practice; a silent Play-mode game becomes a checkpoint only
    # when the player explicitly selected that purpose.
    evidence_mode: str = "just_play"

    # Result
    result: Optional[GameResult] = None
    termination_reason: str = ""
    
    # Timestamps
    created_at: datetime = field(default_factory=lambda: datetime.now(timezone.utc))
    last_move_at: Optional[datetime] = None
    ended_at: Optional[datetime] = None
    
    # For later phases (empty for now)
    coach_interventions: List[Dict] = field(default_factory=list)
    behavior_events: List[Dict] = field(default_factory=list)
    cpr_before: Optional[float] = None
    cpr_after: Optional[float] = None
    
    # Guardian state (Step 2)
    remaining_interventions: int = 3  # How many times guardian can interrupt
    guardian_overrides: List[Dict] = field(default_factory=list)  # Moves user made despite warnings
    
    # Coach difficulty (based on user rating)
    user_rating: int = 1200  # User's rating for difficulty matching
    # How the coach should SPEAK to this player. Separate from user_rating on
    # purpose: strength may be re-estimated downward from recent play, register
    # may not. Never below the imported platform rating.
    coaching_rating: int = 1200
    coach_skill_level: int = 5  # Stockfish skill level (0-20)

    # Pedagogical Coach inputs — populated at session start from the
    # user's established patterns (same source as Home page Mirror).
    # Drives the V2 teaching move selector's intent ranking so the
    # coach steers toward patterns the user has actually been losing
    # to in their imported games.
    student_weaknesses: List[str] = field(default_factory=list)
    teaching_focus: Optional[str] = None

    # Coaching-presence v1 (spine arc): one session goal set at start, derived
    # from the player identity engine (personal) or a rating-band default.
    # {text, focus_area, source, confidence, band?}. See session_goal_service.
    session_goal: Optional[Dict] = None

    # 2026-07-03 (spine wiring — P1 MissionScoreboard):
    mission_scoreboard: Optional[Dict] = None

    # 2026-07-03 (spine wiring — P3 warm greeting):
    # Coach's opening line stitching current focus + last session.
    # {text, day_num, topic_key, dominant_subtype, referenced_last_session}
    session_greeting: Optional[Dict] = None

    # 2026-07-19: session_focus was previously only populated by the
    # conductor block in coach_play.py (gated on PWC_COACH_CONDUCTOR
    # env flag, default false). That gate meant FocusCoachingBranch
    # dispatch never reached real users — only 1 session in 30 days
    # had session_focus set. Now written at session start from the
    # same focus_bundle already loaded for mission_scoreboard, so
    # focus dispatch works whether the conductor is on or off.
    # Shape: full focus_bridge bundle (see focus_bridge.get_active_
    # focus_bundle) — topic_key + subtype + narrative + histogram.
    session_focus: Optional[Dict] = None

    # Default-off canonical cross-surface context. This is an immutable
    # historical snapshot for the session; the next session rebuilds it from
    # focus_bridge rather than chaining from this stored copy.
    coaching_context: Optional[Dict] = None

    # The lesson Home 2 taught just before "Play a game" opened this session:
    # {key, label, instruction_text, piece_safety}. None for every other game.
    home_lesson: Optional[Dict] = None

    # Async coaching state
    coach_move_pending: bool = False  # Whether coach is still thinking
    last_coach_move: Optional[Dict] = None  # Last move made by coach
    evaluation: Optional[Dict] = None  # Current position evaluation
    action_revision: int = 0  # Incremented whenever board state advances or rewinds
    
    # Opening Teaching State (Interactive Learning)
    teaching_mode: Optional[str] = None  # "main_line", "trap", or None
    teaching_opening: Optional[str] = None  # Opening key being taught
    teaching_data: Optional[Dict] = field(default_factory=dict)  # Current teaching state
    detected_opening: Optional[str] = None  # Opening detected in this game
    opening_offer_shown: bool = False  # Whether we've offered teaching for this opening
    
    # Learning Progress (per game)
    openings_taught_this_game: List[str] = field(default_factory=list)
    habits_checked: List[str] = field(default_factory=list)  # Which habits were monitored
    habit_violations: List[Dict] = field(default_factory=list)  # Habit violations detected
    
    # Move evaluations for post-game analysis
    evaluations: List[Dict] = field(default_factory=list)  # [{move_number, move, score, eval_before, eval_after}]

    # Unified experience evidence must live on the session dataclass as well
    # as in Mongo. Several legacy lifecycle functions replace the full session
    # document; omitting these fields would silently erase the new controller's
    # decisions, help requests, and journey measurements on resign/resume.
    coaching_decisions: List[Dict] = field(default_factory=list)
    coaching_help_events: List[Dict] = field(default_factory=list)
    unified_journey: Dict = field(default_factory=dict)
    # The Apply row this game was started from ({"id", "day"}; HOME_AND_MY_
    # COACH piece 6). On the dataclass for the same reason: a resign replaces
    # the whole document, and the day plan reads this after the game ends.
    day_task: Dict = field(default_factory=dict)
    
    # What this game is a practice OF: {"fen", "user_color", "lesson_key",
    # "objective_key"} from opening_practice_play.session_fields, or empty when
    # the game is not one. On the dataclass for the same reason as day_task
    # above, and it was not: a $set wrote it (routes/coach_play.py), from_dict
    # filtered it out as unknown, and _save_session's replace_one then erased
    # it -- so every /coach/play/end, resign or normal, wiped the field and
    # /coach/play/opening-practice/card went silent on a game that WAS one.
    # Proved by the round trip, not read off the code: see
    # tests/test_a_finished_game_remembers_it_was_a_practice.py
    opening_practice: Dict = field(default_factory=dict)

    # Proactive Opening Teaching State
    opening_to_teach: Optional[str] = None  # Opening key to teach this game
    opening_teaching_moves: List[str] = field(default_factory=list)  # Moves to guide player through
    opening_teaching_index: int = 0  # Current teaching move index
    opening_teaching_active: bool = False  # Whether we're actively teaching
    opening_teaching_complete: bool = False  # Whether teaching has been completed
    suggested_trap: Optional[Dict] = field(default_factory=dict)  # Trap suggestion for this opening
    available_traps: List[Dict] = field(default_factory=list)  # All traps available in this opening
    
    # Pedagogical Opponent State (P0 Feature)
    pedagogical_mode_active: bool = False  # Whether we're in pedagogical mode
    last_pedagogical_move_index: int = -10  # Move index of last pedagogical move (-10 = never)
    pending_opportunity: Optional[Dict] = field(default_factory=dict)  # Current opportunity awaiting user response
    # {type, expected_moves, target_squares, reason, fen_after_coach_move, hide_eval}
    opportunity_history: List[Dict] = field(default_factory=list)  # Record of all opportunities created
    # [{created_at_move, type, found, user_move, expected_move, eval_change}]
    opportunities_found: int = 0  # How many opportunities user has exploited
    opportunities_missed: int = 0  # How many opportunities user has missed
    
    # Curriculum Training State
    curriculum_active: bool = False  # Whether structured curriculum training is active
    opening_assessment: Optional[Dict] = field(default_factory=dict)  # Cached assessment of user's opening knowledge
    
    def to_dict(self) -> Dict:
        """Convert to dictionary for MongoDB storage"""
        data = asdict(self)
        data['status'] = self.status.value
        data['result'] = self.result.value if self.result else None
        data['created_at'] = self.created_at.isoformat()
        if self.last_move_at:
            data['last_move_at'] = self.last_move_at.isoformat()
        if self.ended_at:
            data['ended_at'] = self.ended_at.isoformat()
        if not self.pwc2:
            data.pop('pwc2')
        if not self.home_lesson:
            data.pop('home_lesson')
        return data

    def to_public_dict(self) -> Dict:
        """Serialize browser-safe session state without rollout internals."""
        return public_session_document(self.to_dict())
    
    @classmethod
    def from_dict(cls, data: Dict) -> 'CoachGameSession':
        """Create from MongoDB document"""
        data['status'] = SessionStatus(data['status'])
        # Handle None result (game in progress)
        if data.get('result') is not None:
            data['result'] = GameResult(data['result'])
        else:
            data['result'] = None
        data['created_at'] = datetime.fromisoformat(data['created_at']) if isinstance(data['created_at'], str) else data['created_at']
        if data.get('last_move_at'):
            data['last_move_at'] = datetime.fromisoformat(data['last_move_at']) if isinstance(data['last_move_at'], str) else data['last_move_at']
        if data.get('ended_at'):
            data['ended_at'] = datetime.fromisoformat(data['ended_at']) if isinstance(data['ended_at'], str) else data['ended_at']
        # Remove MongoDB _id if present
        data.pop('_id', None)
        
        # Ensure current_fen is never None - use first FEN from history or default
        if data.get('current_fen') is None:
            fen_history = data.get('fen_history', [])
            if fen_history:
                data['current_fen'] = fen_history[-1]  # Use last known position
            else:
                data['current_fen'] = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
        
        # Filter out unknown fields that may have been added to DB but not to dataclass
        # This prevents TypeError when new fields are added to DB documents
        import dataclasses
        valid_fields = {f.name for f in dataclasses.fields(cls)}
        filtered_data = {k: v for k, v in data.items() if k in valid_fields}
        
        return cls(**filtered_data)


async def start_coach_session(
    db: AsyncIOMotorDatabase,
    user_id: str,
    user_color: str = "white",
    time_control: str = "15+10",
    starting_fen: str = None,
    practice_mode: bool = False,
    source_game_id: str = None,
    game_mode: str = "coach",  # "coach" (with captions) | "play" (pure chess)
    evidence_mode: str = None,
    experience_version: str = "legacy",
    pwc_v2_shadow_enabled: bool = False,
    pwc2: bool = False,
    home_lesson: Optional[Dict[str, Any]] = None,
) -> CoachGameSession:
    """
    Start a new Play With Coach session.
    
    Args:
        db: MongoDB database
        user_id: User's ID
        user_color: "white" or "black"
        time_control: Time format (default 15+10 rapid)
        starting_fen: Custom starting position (optional, for practice mode)
        practice_mode: Whether this is practice mode
        source_game_id: Game ID this practice is from
    
    Returns:
        New CoachGameSession
    """
    # ── SINGLE-ACTIVE-SESSION INVARIANT (2026-06-27) ──────────────────────────
    # Abandon any of THIS user's still-"active" sessions before creating the new
    # one. Nothing closed them before, so they piled up (bhutramohit had 12). The
    # frontend resumes /active -> active_sessions[0], so stale actives meant
    # "starting a new game takes me back to a previous game", and moves could land
    # on a desynced board (a checkmate not recognized). One active session at a
    # time makes resume unambiguous.
    try:
        await db.coach_sessions.update_many(
            {"user_id": user_id, "status": "active",
             # Each Play with Coach page closes only its own unfinished game.
             "pwc2": True if pwc2 else {"$ne": True}},
            {"$set": {
                "status": "abandoned",
                "termination_reason": "superseded_by_new_session",
                "ended_at": datetime.now(timezone.utc).isoformat(),
            }},
        )
    except Exception as _e:
        logger.warning(f"[start_coach_session] could not abandon prior active sessions: {_e}")

    # Parse time control
    base_time, increment = 900.0, 10.0  # Default 15+10
    if time_control:
        parts = time_control.split("+")
        if len(parts) == 2:
            base_time = float(parts[0]) * 60  # Convert minutes to seconds
            increment = float(parts[1])
    
    # Get user's rating from their synced games (actual rating from Lichess/Chess.com)
    from .coach_opponent import rating_to_skill_level
    from services.coach_memory import get_user_rating_from_games
    
    rating_data = await get_user_rating_from_games(db, user_id)
    user_rating = rating_data.get('rating', 1200)
    rating_source = rating_data.get('source', 'default')

    # `get_user_rating_from_games` reads synced games and platform profiles
    # only. A player who has never connected an account has neither, so it
    # returned a hard 1200 -- and onboarding had just asked that player where
    # they are with chess and stored the answer as `assessed_rating`.
    #
    # The effect was worst for exactly the person the question was added for:
    # someone who answered "I'm still learning how the pieces move" was given a
    # 1200 opponent and addressed as a 1200, because the beginner register is
    # gated on `user_rating < 1000` (realtime_coaching_feedback). Their honest
    # answer was on file and this path never looked at it.
    #
    # Only consulted when the games read found NOTHING ('default'). A real
    # platform rating always wins over self-assessment -- the canonical
    # resolver orders it that way too, but narrowing it here means this cannot
    # change what an existing player with games already gets.
    if rating_source == 'default':
        try:
            from services.rating_resolver import get_coaching_rating
            resolved = int(await get_coaching_rating(db, user_id))
            if resolved > 0 and resolved != user_rating:
                logger.info(
                    "[coach_play] no game history for %s; using the level they "
                    "gave us at onboarding: %s (was a blind %s)",
                    user_id, resolved, user_rating,
                )
                user_rating = resolved
                rating_source = 'self_assessed'
        except Exception as exc:
            # A missing rating must never stop someone starting a game.
            logger.warning(
                "[coach_play] self-assessed rating lookup failed for %s: %s",
                user_id, exc,
            )

    # The imported platform rating is kept separately as the COACHING REGISTER:
    # how the coach should speak to this player. One number used to drive both
    # that and the opponent's strength, and the move-quality override below
    # legitimately lowers the strength estimate -- which then silently changed
    # the voice. A 1490-rapid player resolved to 984, landing in the
    # beginner_low band, and was told his pieces were "friends coming out to
    # play" (realtime_coaching_feedback: is_beginner = user_rating < 1000).
    #
    # Strength may be re-estimated from how someone plays. Register may not:
    # addressing an intermediate player as a beginner is wrong regardless of
    # how badly the last ten games went.
    # The register comes from the canonical resolver, not from this path's own
    # read. get_user_rating_from_games takes the MEAN of the last 10 games with
    # every platform mixed together; resolve_coaching_rating takes the MEDIAN
    # of the last 3 on one chosen platform, and drops a platform that has gone
    # stale. One tester's end screen showed "your 1200" beside "usual level
    # 1407" while Home said 1321 -- three numbers for one player, because three
    # places each worked it out their own way (report_2026-12-14).
    #
    # Resolved ONCE, here, and stored on the session. Every surface that grades
    # a move or chooses how to speak reads the stored number.
    # Kept because the move-quality override below REASSIGNS user_rating. The
    # register's fallback has to be the imported number, not a strength
    # estimate taken from the last ten games -- that is the whole split.
    imported_rating, imported_rating_source = int(user_rating), rating_source

    coaching_rating = imported_rating
    coaching_rating_source = rating_source
    try:
        from services.rating_resolver import resolve_coaching_rating
        _resolved = await resolve_coaching_rating(db, user_id)
        if int(_resolved.get("rating") or 0) > 0:
            coaching_rating = int(_resolved["rating"])
            coaching_rating_source = _resolved.get("source") or "recent_game_median"
    except Exception as _rr_exc:
        # A rating lookup must never stop someone starting a game.
        logger.warning(
            "[coach_play] coaching rating lookup failed for %s: %s", user_id, _rr_exc
        )

    # Move-quality override (flag-gated, docs/move_quality_rating_scope.md): the
    # coach's OWN read of strength from how the user plays — not the platform Elo,
    # which is contaminated by timeouts/disconnects. Only when we have >= MIN_GAMES
    # and it isn't saturated (move-quality can't resolve above ~1600, so we defer
    # to the imported number there).
    try:
        from services.move_quality_rating import enabled as _mq_enabled, compute_move_quality_rating
        if _mq_enabled():
            _mq = await compute_move_quality_rating(db, user_id)
            if _mq and not _mq.get("saturated"):
                user_rating = _mq["rating"]
                rating_source = "move_quality"
    except Exception as _mq_exc:
        logger.warning(f"[move_quality_rating] fell back to imported: {_mq_exc}")

    # The register is the resolver's number and nothing overwrites it.
    #
    # This used to read "register never drops below the imported rating", which
    # it needed when the register was a copy of user_rating made a few lines
    # up: the guard let it rise with a higher move-quality read. It is not a
    # copy any more, and leaving the guard in would let the move-quality read
    # overwrite the canonically resolved number -- which is the one thing this
    # change exists to stop. The split it protected is intact: strength may
    # still be re-estimated downward from recent play, the register may not --
    # and the fallback below reads the IMPORTED rating, captured before the
    # override ran. Reading user_rating here would hand the register the very
    # 984 that the 1490-rapid player was addressed as a beginner for.
    if coaching_rating <= 0:
        coaching_rating = imported_rating
        coaching_rating_source = imported_rating_source

    # Log for debugging
    logger.info(
        f"User {user_id} rating: {user_rating} (source: {rating_source}) "
        f"| coaching register: {coaching_rating} (source: {coaching_rating_source})"
    )

    skill_level = rating_to_skill_level(user_rating)

    # Use custom starting position or default
    initial_fen = starting_fen if starting_fen else "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"

    # Pull the user's established patterns. 2026-07-03: focus_bridge
    # (primary_weakness_picker's active focus) is the AUTHORITATIVE source.
    # game_mirror kept as fallback for users without a picked focus yet.
    student_weaknesses: List[str] = []
    focus_bundle = None
    coaching_context = None
    try:
        from services.focus_bridge import get_active_focus_bundle
        focus_bundle = await get_active_focus_bundle(db, user_id)
        if focus_bundle and focus_bundle.get("topic_key"):
            student_weaknesses = [focus_bundle["topic_key"]]
            dom = focus_bundle.get("dominant_subtype")
            if dom:
                student_weaknesses.append(dom)
            logger.info(
                f"Pedagogical session for {user_id}: focus_bridge → "
                f"topic={focus_bundle['topic_key']} subtype={dom}"
            )
    except Exception as e:
        logger.warning(f"focus_bridge lookup failed for {user_id}: {e}")

    # Eligible flag-on sessions must carry the same strict Plan-authorized
    # context as Home/Review/Training. A canonical no-focus state deliberately
    # clears the permissive legacy bundle instead of falling through to a rival
    # picker.
    try:
        from services.focus_bridge import build_coaching_context
        coaching_context = await build_coaching_context(
            db,
            user_id,
            surface="coach_play",
        )
        if coaching_context is not None:
            primary = coaching_context.get("primary_focus")
            if not primary:
                focus_bundle = None
                student_weaknesses = []
            elif (
                not focus_bundle
                or focus_bundle.get("focus_id") != primary.get("focus_id")
            ):
                logger.warning(
                    "canonical coaching context did not match focus bundle; "
                    "session focus failed closed"
                )
                focus_bundle = None
                student_weaknesses = []
    except Exception as e:
        logger.warning(f"coaching_context build failed for {user_id}: {e}")
        coaching_context = None

    # Legacy fallback — only if focus_bridge has nothing
    if not student_weaknesses and coaching_context is None:
        try:
            from services.game_mirror import get_established_patterns
            patterns, _ = await get_established_patterns(db, user_id)
            student_weaknesses = patterns or []
            if student_weaknesses:
                logger.info(
                    f"Pedagogical session for {user_id} (fallback): "
                    f"student_weaknesses={student_weaknesses}"
                )
        except Exception as e:
            logger.warning(f"established_patterns lookup failed for {user_id}: {e}")

    # Coaching-presence v1 (spine arc — Session Goal): derive ONE goal for today
    # from the existing player identity engine (personal) or a rating-band default.
    # Best-effort — never blocks the session start.
    session_goal = None
    if coaching_context is not None:
        primary = coaching_context.get("primary_focus")
        if primary:
            session_goal = {
                "text": primary.get("instruction_text"),
                "focus_area": primary.get("topic_key"),
                "source": "coaching_context.v1",
                "confidence": "verified",
                "focus_id": primary.get("focus_id"),
                "instruction_id": primary.get("instruction_id"),
            }
    else:
        try:
            from services.session_goal_service import derive_session_goal
            session_goal = await derive_session_goal(db, user_id, user_rating)
            logger.info(
                f"session_goal for {user_id}: source={session_goal.get('source')} "
                f"focus={session_goal.get('focus_area')}"
            )
        except Exception as e:
            logger.warning(f"session_goal derivation failed for {user_id}: {e}")

    # Opened from Home 2: today's goal is the lesson Home 2 just taught.
    if home_lesson and game_mode == "coach":
        session_goal = dict(
            session_goal or {},
            text=home_lesson["instruction_text"],
            source="home_2_lesson",
        )

    # 2026-07-03 (P3): warm greeting from session_greeting_service (uses focus + last-session)
    session_greeting: Optional[Dict] = None
    if coaching_context is None:
        try:
            from services.session_greeting_service import build_session_greeting
            session_greeting = await build_session_greeting(db, user_id)
        except Exception as e:
            logger.warning(f"session_greeting failed for {user_id}: {e}")

    # 2026-07-03 (P1): initialize mission_scoreboard from focus_bridge bundle
    initial_scoreboard: Optional[Dict] = None
    if focus_bundle and focus_bundle.get("topic_key"):
        initial_scoreboard = {
            "focus_topic": focus_bundle["topic_key"],
            "focus_subtype": focus_bundle.get("dominant_subtype"),
            "focus_label": focus_bundle.get("topic_label"),
            "matched_moments": 0,
            "handled_correctly": 0,
            "handled_incorrectly": 0,
            "events": [],
            # Sprint 2 (docs/one_surviving_instruction_scope.md): an
            # IMMUTABLE SNAPSHOT for historical evidence only -- this
            # session showed this exact wording. The next session does
            # NOT read this back; it re-reads focus_bridge fresh
            # (Correction #6). Already None here for any user not
            # eligible under the rollout gate (focus_bridge.py) --
            # nothing further to check at this call site.
            "instruction_id": focus_bundle.get("instruction_id"),
            "instruction_text": focus_bundle.get("instruction_text"),
            "instruction_version": focus_bundle.get("instruction_version"),
        }

    from services.analysis_completion_evidence import (
        effective_pwc_evidence_mode,
    )

    primary_focus = (
        (coaching_context or {}).get("primary_focus") or {}
    )
    effective_evidence_mode = effective_pwc_evidence_mode(
        evidence_mode,
        game_mode=game_mode,
        has_verified_focus=checkpoint_may_run(primary_focus, home_lesson),
    )

    session = CoachGameSession(
        session_id=str(uuid.uuid4()),
        user_id=user_id,
        status=SessionStatus.ACTIVE,
        user_color=user_color,
        time_control=time_control,
        user_time_remaining=base_time,
        coach_time_remaining=base_time,
        increment=increment,
        fen_history=[initial_fen],
        current_fen=initial_fen,
        user_rating=user_rating,
        coaching_rating=coaching_rating,
        coach_skill_level=skill_level,
        pedagogical_mode_active=True,  # Enable pedagogical opponent by default
        student_weaknesses=student_weaknesses,
        session_goal=session_goal,
        mission_scoreboard=initial_scoreboard,
        session_greeting=session_greeting,
        # Populate session_focus at session start so FocusCoachingBranch
        # dispatch (in coach_play.py move handler) can gate on
        # session_focus.topic_key without depending on the conductor's
        # lazy-load path. focus_bundle is already loaded above (line ~286).
        session_focus=focus_bundle,
        coaching_context=coaching_context,
        game_mode=game_mode,  # "coach" (with captions) | "play" (pure chess)
        evidence_mode=effective_evidence_mode,
        experience_version=experience_version,
        pwc_v2_shadow_enabled=bool(pwc_v2_shadow_enabled),
        pwc2=bool(pwc2),
        home_lesson=dict(home_lesson) if home_lesson else None,
    )

    logger.info(f"[start_coach_session] Created session with game_mode={session.game_mode}")
    
    # Add practice mode and game mode metadata
    session_dict = session.to_dict()
    session_dict['game_mode'] = game_mode  # "coach" or "play"
    # The opponent's real strength for this session (docs/coaching_intelligence_scope.md, 1b).
    from coach_play.coach_opponent import opponent_strength_record
    from coach_play import human_opponent
    session_dict['opponent_strength'] = opponent_strength_record(
        user_rating, game_mode, human=human_opponent.enabled_for(user_id))
    logger.info(f"[start_coach_session] game_mode={game_mode} for session {session.session_id[:8]}")
    if practice_mode:
        session_dict['practice_mode'] = True
        session_dict['source_game_id'] = source_game_id
    await db.coach_sessions.insert_one(session_dict)
    
    # Determine whose turn based on FEN
    fen_parts = initial_fen.split(' ')
    to_move = fen_parts[1] if len(fen_parts) > 1 else 'w'
    coach_color = "black" if user_color == "white" else "white"
    coach_to_move = (to_move == 'w' and coach_color == "white") or (to_move == 'b' and coach_color == "black")
    
    # If it's coach's turn, coach plays first -- and the move is saved. It used
    # to live only in this reply: the page showed it, the stored game did not
    # have it, and the student's first answer was refused as an illegal move.
    #
    # A unified game leaves the move to POST /start, which asks the same
    # opponent that plays the rest of the game, once the lesson it may have to
    # follow is stored.
    if coach_to_move and experience_version != "unified_v1":
        session = await _make_coach_move(db, session)
        await db.coach_sessions.update_one(
            {"session_id": session.session_id},
            {"$set": {
                "move_history": session.move_history,
                "fen_history": session.fen_history,
                "current_fen": session.current_fen,
                "last_move_at": (
                    session.last_move_at.isoformat() if session.last_move_at else None
                ),
                "last_pedagogical_move_index": session.last_pedagogical_move_index,
                "pending_opportunity": session.pending_opportunity,
            }},
        )

    return session


async def make_player_move(
    db: AsyncIOMotorDatabase,
    session_id: str,
    move_san: str,
    time_spent: float = 0.0
) -> Dict[str, Any]:
    """
    Process a player's move in the session.
    
    Args:
        db: MongoDB database
        session_id: Session ID
        move_san: Move in SAN notation (e.g., "e4", "Nf3", "O-O")
        time_spent: Time spent on this move in seconds
    
    Returns:
        Dict with:
        - success: bool
        - session: Updated session state
        - coach_move: Coach's response move (if game continues)
        - game_over: bool
        - result: Game result if over
        - error: Error message if failed
    """
    # Load session
    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        return {"success": False, "error": "Session not found"}
    
    session = CoachGameSession.from_dict(session_doc)
    
    if session.status != SessionStatus.ACTIVE:
        return {"success": False, "error": f"Session is {session.status.value}"}
    
    # Validate it's player's turn
    board = chess.Board(session.current_fen)
    is_white_turn = board.turn == chess.WHITE
    is_player_turn = (is_white_turn and session.user_color == "white") or \
                     (not is_white_turn and session.user_color == "black")
    
    if not is_player_turn:
        return {"success": False, "error": "Not your turn"}
    
    # Validate and make move
    try:
        move = board.parse_san(move_san)
    except ValueError:
        return {"success": False, "error": f"Invalid move: {move_san}"}
    
    if move not in board.legal_moves:
        return {"success": False, "error": f"Illegal move: {move_san}"}
    
    # Record move
    fen_before = session.current_fen
    board.push(move)
    new_fen = board.fen()
    
    # Extract behaviors for this move (Step 3)
    from .live_behavior_extractor import extract_behaviors_from_move
    
    behavior_events = extract_behaviors_from_move(
        fen_before=fen_before,
        move_san=move_san,
        fen_after=new_fen,
        time_spent=time_spent,
        time_remaining=session.user_time_remaining,
        move_quality="accurate",  # Simplified - would need engine eval for real classification
        session_behavior_history=session.behavior_events
    )
    
    # Add new behavior events to session
    session.behavior_events.extend(behavior_events)
    
    # === CONSEQUENCE TRACKING: Check if user responded to a pedagogical move ===
    consequence_feedback = None
    if session.pending_opportunity and session.pending_opportunity.get("hide_eval"):
        try:
            from services.pedagogical_opportunity_service import PedagogicalOpportunityService, OpportunityType
            
            # 2026-07-03: Wire the user's active focus into the opponent so
            # opportunities of the matching type fire more often. Focus stored
            # on the session by start_coach_session().
            _sb = session.mission_scoreboard or {}
            ped_service = PedagogicalOpportunityService(
                db, session.user_id,
                focus_topic=_sb.get("focus_topic"),
                focus_subtype=_sb.get("focus_subtype"),
            )
            
            # Get the board state from before this move
            board_before = chess.Board(fen_before)
            
            # Evaluate user's response
            opportunity_type = OpportunityType(session.pending_opportunity.get("type", "general"))
            expected_moves = session.pending_opportunity.get("expected_moves", [])
            
            consequence = await ped_service.evaluate_user_response(
                board_after_coach=board_before,
                user_move=move,
                opportunity_type=opportunity_type,
                expected_exploit_moves=expected_moves
            )
            
            consequence_feedback = consequence
            
            # Update opportunity stats
            if consequence.get("found_opportunity"):
                session.opportunities_found += 1
            else:
                session.opportunities_missed += 1
            
            # Record in opportunity history
            session.opportunity_history.append({
                "created_at_move": session.pending_opportunity.get("created_at_move_index"),
                "type": session.pending_opportunity.get("type"),
                "found": consequence.get("found_opportunity", False),
                "user_move": move_san,
                "expected_move": expected_moves[0] if expected_moves else None,
                "eval_change": consequence.get("eval_change", 0)
            })
            
            # Clear the pending opportunity
            session.pending_opportunity = {}
            
            logger.info(f"[PedagogicalOpponent] User {'found' if consequence.get('found_opportunity') else 'missed'} opportunity")
            
        except Exception as e:
            logger.warning(f"Consequence tracking failed: {e}")
            session.pending_opportunity = {}
    
    session.move_history.append({
        "move": move_san,
        "uci": move.uci(),
        "by": "player",
        "fen_before": fen_before,
        "fen_after": new_fen,
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "time_spent": time_spent,
        "behavior_events": behavior_events  # Attach behaviors to move
    })
    session.fen_history.append(new_fen)
    session.current_fen = new_fen
    session.last_move_at = datetime.now(timezone.utc)
    
    # Deduct time (add increment)
    session.user_time_remaining = max(0, session.user_time_remaining - time_spent + session.increment)
    
    # Check if game is over after player move
    game_over, result, reason = _check_game_over(board, session)
    if game_over:
        session.status = SessionStatus.COMPLETED
        session.result = result
        session.termination_reason = reason
        session.ended_at = datetime.now(timezone.utc)
        await _save_session(db, session)
        return {
            "success": True,
            "session": session.to_public_dict(),
            "game_over": True,
            "result": result.value,
            "termination_reason": reason,
            "evaluation": {"score": 0.0, "mate_in": None}  # Game over, eval not meaningful
        }
    
    # Coach responds
    session = await _make_coach_move(db, session)
    
    # Check if game is over after coach move
    board = chess.Board(session.current_fen)
    game_over, result, reason = _check_game_over(board, session)
    if game_over:
        session.status = SessionStatus.COMPLETED
        session.result = result
        session.termination_reason = reason
        session.ended_at = datetime.now(timezone.utc)
    
    await _save_session(db, session)
    
    # Get evaluation for the eval bar
    from .coach_opponent import CoachOpponent
    eval_score, mate_in = 0.0, None
    if not game_over:
        opponent = CoachOpponent(user_rating=session.user_rating)
        eval_score, mate_in = await opponent.get_evaluation(session.current_fen)
    
    return {
        "success": True,
        "session": session.to_public_dict(),
        "coach_move": session.move_history[-1] if session.move_history and session.move_history[-1]["by"] == "coach" else None,
        "game_over": game_over,
        "result": result.value if game_over else None,
        "termination_reason": reason if game_over else None,
        "evaluation": {
            "score": eval_score,
            "mate_in": mate_in
        },
        # Consequence feedback from pedagogical move
        "consequence_feedback": consequence_feedback,
        # Current pedagogical state (for next move)
        "pedagogical": {
            "pending_opportunity": session.pending_opportunity if session.pending_opportunity else None,
            "hide_eval": session.pending_opportunity.get("hide_eval", False) if session.pending_opportunity else False,
            "opportunities_found": session.opportunities_found,
            "opportunities_missed": session.opportunities_missed
        }
    }


# Eval-bar cache keyed by FEN. /state is POLLED many times per move (waiting for the
# coach's reply), and each poll was re-running a Stockfish eval for the SAME position
# (~600ms each — the dominant remaining PWC latency per the HAR). The eval for a FEN
# doesn't change between polls, so cache it: only the first poll of a new position pays
# the Stockfish cost; the rest are instant. 2026-06-24.
_EVAL_BAR_CACHE: Dict[str, tuple] = {}
_EVAL_BAR_CACHE_MAX = 1000


async def get_session_state(
    db: AsyncIOMotorDatabase,
    session_id: str
) -> Optional[Dict]:
    """Get current state of a session"""
    from .coach_opponent import CoachOpponent
    
    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        return None
    
    session = CoachGameSession.from_dict(session_doc)
    
    # Determine whose turn it is
    board = chess.Board(session.current_fen)
    is_white_turn = board.turn == chess.WHITE
    is_player_turn = (is_white_turn and session.user_color == "white") or \
                     (not is_white_turn and session.user_color == "black")
    
    # Get position evaluation for the eval bar — cached by FEN so repeat /state
    # polls of the same position don't each re-run Stockfish (the HAR's 637ms/state).
    _fen_key = session.current_fen
    _cached_eval = _EVAL_BAR_CACHE.get(_fen_key)
    if _cached_eval is not None:
        eval_score, mate_in = _cached_eval
    else:
        opponent = CoachOpponent(user_rating=session.user_rating)
        eval_score, mate_in = await opponent.get_evaluation(session.current_fen)
        if len(_EVAL_BAR_CACHE) >= _EVAL_BAR_CACHE_MAX:
            for _k in list(_EVAL_BAR_CACHE.keys())[:100]:
                _EVAL_BAR_CACHE.pop(_k, None)
        _EVAL_BAR_CACHE[_fen_key] = (eval_score, mate_in)
    
    # Check for opening teaching guidance
    opening_guidance = None
    if session_doc.get("opening_teaching_active"):
        from services.opening_mastery import get_move_guidance, OPENING_DATABASE
        
        opening_key = session_doc.get("opening_to_teach")
        teaching_index = session_doc.get("opening_teaching_index", 0)
        suggested_trap = session_doc.get("suggested_trap")
        available_traps = session_doc.get("available_traps", [])
        
        if opening_key:
            guidance = get_move_guidance(opening_key, teaching_index, session.user_color)
            
            # Check if moves played match the trap line (only show trap if on correct line)
            trap_valid = False
            if suggested_trap and session.move_history:
                # Only consider trap valid if user has played at least the first moves of the line
                opening = OPENING_DATABASE.get(opening_key)
                if opening:
                    # Need at least 2 moves to suggest a trap (e.g., e4 e5)
                    min_moves_for_trap = 2
                    if len(session.move_history) >= min_moves_for_trap:
                        # Find the trap
                        trap_moves = suggested_trap.get("moves", [])
                        if trap_moves:
                            trap_valid = True
                            for i, trap_move in enumerate(trap_moves):
                                if i < len(session.move_history):
                                    played = session.move_history[i].get("move", "")
                                    if played.replace("+", "").replace("#", "") != trap_move.replace("+", "").replace("#", ""):
                                        trap_valid = False
                                        break
                                else:
                                    break
            # Don't show trap at move 0 - user needs to play first
            elif suggested_trap and not session.move_history:
                # No moves yet - don't show trap, let user start playing first
                trap_valid = False
            
            if guidance:
                # The NAME, not the key. The coach panel printed the key with
                # its underscores swapped for spaces, so a student playing
                # White read "Italian Game Black" over his own game
                # (report_2026-12-14). "" when the curriculum has no name for
                # the key: the panel then shows nothing, which is honest.
                from services.opening_unified_source import display_name
                opening_guidance = {
                    "opening_key": opening_key,
                    "opening_name": display_name(opening_key),
                    "teaching_active": True,
                    "move_index": teaching_index,
                    "guidance": guidance,
                    "suggested_trap": suggested_trap if trap_valid else None,  # Only include if valid
                    "available_traps": available_traps if trap_valid else []
                }
    
    return {
        "session": session.to_public_dict(),
        "current_fen": session.current_fen,
        "is_player_turn": is_player_turn,
        "legal_moves": [board.san(m) for m in board.legal_moves],
        "move_count": len(session.move_history),
        "game_over": session.status != SessionStatus.ACTIVE,
        "evaluation": {
            "score": eval_score,  # From white's perspective
            "mate_in": mate_in    # None or number of moves to mate
        },
        "opening_teaching": opening_guidance,
        # Pedagogical Opponent State
        "pedagogical": {
            "pending_opportunity": session.pending_opportunity if session.pending_opportunity else None,
            "hide_eval": session.pending_opportunity.get("hide_eval", False) if session.pending_opportunity else False,
            "opportunities_found": session.opportunities_found,
            "opportunities_missed": session.opportunities_missed
        }
    }


async def end_coach_session(
    db: AsyncIOMotorDatabase,
    session_id: str,
    reason: str = "resigned"
) -> Dict[str, Any]:
    """
    End a session (resign, abort, etc.)
    
    Computes CPR (Step 4) and updates Identity (Step 5) on session end.
    
    Args:
        db: MongoDB database
        session_id: Session ID
        reason: Reason for ending (resigned, abandoned, timeout)
    
    Returns:
        Dict with session summary, CPR, and identity
    """
    from .cpr_engine import compute_session_cpr
    from .identity_engine import update_player_identity
    
    session_doc = await db.coach_sessions.find_one({"session_id": session_id})
    if not session_doc:
        return {"success": False, "error": "Session not found"}
    
    session = CoachGameSession.from_dict(session_doc)
    
    if session.status != SessionStatus.ACTIVE:
        return {"success": False, "error": f"Session already {session.status.value}"}
    
    # End the session
    session.status = SessionStatus.RESIGNED if reason == "resigned" else SessionStatus.ABANDONED
    session.result = GameResult.LOSS  # User loses if they resign/abandon
    session.termination_reason = reason
    session.ended_at = datetime.now(timezone.utc)
    if session.experience_version == "unified_v1":
        journey = dict(session.unified_journey or {})
        journey["abandoned_at"] = session.ended_at.isoformat()
        journey["abandonment_reason"] = reason
        journey["abandonment_player_move_count"] = sum(
            1 for item in session.move_history if item.get("by") == "player"
        )
        session.unified_journey = journey
    
    # Generate basic summary
    summary = _generate_session_summary(session)
    
    # Compute CPR (Step 4)
    player_moves = [m for m in session.move_history if m.get("by") == "player"]
    avg_time = sum(m.get("time_spent", 0) for m in player_moves) / len(player_moves) if player_moves else 10.0
    
    session_stats = {
        "move_count": len(player_moves),
        "accuracy": 70.0,  # Default - would need engine analysis for real value
        "avg_time_per_move": avg_time,
        "time_control_base": session.user_time_remaining + sum(m.get("time_spent", 0) for m in player_moves),
        "blunders": 0,
        "mistakes": 0,
        "guardian_overrides": len(session.guardian_overrides)
    }
    
    cpr_result = compute_session_cpr(session.behavior_events, session_stats)
    session.cpr_after = cpr_result["overall_cpr"]
    
    # Update player identity (Step 5)
    existing_identity = await db.player_identity.find_one({"user_id": session.user_id})
    identity_dict = existing_identity if existing_identity else None
    if identity_dict:
        identity_dict.pop("_id", None)
    
    updated_identity = update_player_identity(
        user_id=session.user_id,
        existing_identity=identity_dict,
        behavior_events=session.behavior_events,
        session_result=session.result.value,
        cpr_score=cpr_result["overall_cpr"]
    )
    
    # Save updated identity
    await db.player_identity.replace_one(
        {"user_id": session.user_id},
        updated_identity,
        upsert=True
    )
    
    await _save_session(db, session)
    
    return {
        "success": True,
        "session": session.to_public_dict(),
        "summary": summary,
        "cpr": cpr_result,
        "identity": updated_identity
    }


async def _make_coach_move(
    db: AsyncIOMotorDatabase,
    session: CoachGameSession
) -> CoachGameSession:
    """
    Coach makes a move - either best move or pedagogical move.
    
    The Pedagogical Opponent feature:
    - In openings: Always play correct theory (teach accuracy)
    - In middle/endgame: Sometimes play "good but not best" moves to create
      learning opportunities based on user's known weaknesses
    - Track whether user exploits the opportunity for consequence-based feedback
    """
    from .coach_opponent import CoachOpponent
    from services.pedagogical_opportunity_service import PedagogicalOpportunityService
    from services.game_phase_service import get_game_phase
    
    board = chess.Board(session.current_fen)
    
    # Determine game phase
    phase_info = get_game_phase(session.current_fen)
    game_phase = phase_info.get("phase_label", "middlegame")
    
    # Calculate moves since last pedagogical move
    current_move_index = len(session.move_history)
    moves_since_pedagogical = current_move_index - session.last_pedagogical_move_index
    
    # Get current evaluation from coach's perspective
    coach_color = "black" if session.user_color == "white" else "white"
    opponent = CoachOpponent(user_rating=session.user_rating)
    eval_score, _ = await opponent.get_evaluation(session.current_fen)
    # Convert to coach's perspective
    coach_eval = eval_score if coach_color == "white" else -eval_score
    
    # === PEDAGOGICAL DECISION ===
    coach_move = None
    is_pedagogical = False
    pending_opportunity = None
    
    try:
        # Try pedagogical move in middle/endgame (not opening)
        # Phase labels can be: opening, early_middlegame, middlegame, late_middlegame, early_endgame, endgame, deep_endgame
        non_opening_phases = ("early_middlegame", "middlegame", "late_middlegame", "early_endgame", "endgame", "deep_endgame")
        if game_phase in non_opening_phases and session.pedagogical_mode_active:
            # 2026-07-03: Wire the user's active focus into the opponent so
            # opportunities of the matching type fire more often. Focus stored
            # on the session by start_coach_session().
            _sb = session.mission_scoreboard or {}
            ped_service = PedagogicalOpportunityService(
                db, session.user_id,
                focus_topic=_sb.get("focus_topic"),
                focus_subtype=_sb.get("focus_subtype"),
            )
            decision = await ped_service.should_create_opportunity(
                board=board,
                game_phase=game_phase,
                user_rating=session.user_rating,
                moves_since_last_pedagogical=moves_since_pedagogical,
                coach_eval_advantage=coach_eval
            )
            
            if decision.create_opportunity and decision.pedagogical_move:
                coach_move = decision.pedagogical_move
                is_pedagogical = True
                
                # Store pending opportunity for consequence tracking
                pending_opportunity = {
                    "type": decision.opportunity_type.value if decision.opportunity_type else "general",
                    "expected_moves": decision.expected_exploit_moves,
                    "target_squares": decision.target_squares,
                    "reason": decision.reason,
                    "skill_explanation": decision.skill_explanation,
                    "eval_sacrifice": decision.eval_sacrifice,
                    "created_at_move_index": current_move_index,
                    "hide_eval": True  # Hide eval bar until user responds
                }
                
                logger.info(f"[PedagogicalOpponent] Playing {coach_move} - {decision.reason}")
            elif decision.best_move:
                coach_move = decision.best_move
    except Exception as e:
        logger.warning(f"Pedagogical decision failed: {e}")
    
    # Fallback to regular opponent if no pedagogical move
    if not coach_move:
        from coach_play.coach_opponent import session_history_to_uci
        coach_move = await opponent.get_move(
            session.current_fen,
            session_history_to_uci(session.move_history, session.current_fen),
        )
    
    if not coach_move:
        # No legal moves - game might be over
        return session
    
    # Apply the move
    try:
        move = board.parse_san(coach_move)
        fen_before = session.current_fen
        board.push(move)
        new_fen = board.fen()
        
        move_record = {
            "move": coach_move,
            "uci": move.uci(),
            "by": "coach",
            "fen_before": fen_before,
            "fen_after": new_fen,
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "time_spent": 0,
            "is_pedagogical": is_pedagogical
        }
        
        session.move_history.append(move_record)
        session.fen_history.append(new_fen)
        session.current_fen = new_fen
        session.last_move_at = datetime.now(timezone.utc)
        
        # Update pedagogical state
        if is_pedagogical:
            session.last_pedagogical_move_index = current_move_index
            session.pending_opportunity = pending_opportunity
        else:
            # Clear any pending opportunity if playing best move
            if session.pending_opportunity and session.pending_opportunity.get("hide_eval"):
                session.pending_opportunity = {}
        
    except Exception as e:
        logger.error(f"Error making coach move: {e}")
    
    return session


async def _save_session(db: AsyncIOMotorDatabase, session: CoachGameSession):
    """Save session to database"""
    await db.coach_sessions.replace_one(
        {"session_id": session.session_id},
        session.to_dict()
    )


def _check_game_over(board: chess.Board, session: CoachGameSession) -> tuple:
    """
    Check if game is over.
    
    Returns:
        (game_over: bool, result: GameResult, reason: str)
    """
    if board.is_checkmate():
        # Who got checkmated?
        loser_is_white = board.turn == chess.WHITE
        user_lost = (loser_is_white and session.user_color == "white") or \
                    (not loser_is_white and session.user_color == "black")
        return (True, GameResult.LOSS if user_lost else GameResult.WIN, "checkmate")
    
    if board.is_stalemate():
        return (True, GameResult.DRAW, "stalemate")
    
    if board.is_insufficient_material():
        return (True, GameResult.DRAW, "insufficient_material")
    
    if board.can_claim_fifty_moves():
        return (True, GameResult.DRAW, "fifty_moves")
    
    if board.can_claim_threefold_repetition():
        return (True, GameResult.DRAW, "threefold_repetition")
    
    # Check time (simplified - would need real clock tracking)
    if session.user_time_remaining <= 0:
        return (True, GameResult.LOSS, "timeout")
    
    return (False, GameResult.ONGOING, "")


def _generate_session_summary(session: CoachGameSession) -> Dict:
    """Generate a summary of the completed session"""
    total_moves = len(session.move_history)
    player_moves = [m for m in session.move_history if m["by"] == "player"]
    coach_moves = [m for m in session.move_history if m["by"] == "coach"]
    
    # Calculate average time per move
    player_times = [m.get("time_spent", 0) for m in player_moves]
    avg_time = sum(player_times) / len(player_times) if player_times else 0
    
    return {
        "session_id": session.session_id,
        "result": session.result.value,
        "termination_reason": session.termination_reason,
        "total_moves": total_moves,
        "player_moves": len(player_moves),
        "coach_moves": len(coach_moves),
        "avg_time_per_move": round(avg_time, 2),
        "duration_seconds": (session.ended_at - session.created_at).total_seconds() if session.ended_at else 0,
        "user_color": session.user_color,
        # Placeholders for later phases
        "interventions_count": len(session.coach_interventions),
        "behavior_events_count": len(session.behavior_events),
        "cpr_change": None  # Will be implemented in Phase 4
    }
