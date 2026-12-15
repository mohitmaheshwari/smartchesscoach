"""
Settings Routes
===============

Handles user settings, email notifications, profile, and onboarding.

Endpoints:
- GET /settings/email-notifications - Get email notification preferences
- PUT /settings/email-notifications - Update email notification preferences
- POST /settings/test-email - Send test email
- GET /onboarding/status - Check onboarding status
- GET /onboarding/first-discovery/{game_id} - What the coach found in game one
- POST /onboarding/first-discovery/{game_id}/answer - The student's answer to it
- POST /settings/profile - Update profile settings
- POST /settings/link-account - Link chess account
"""

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel, Field
from typing import Literal, Optional
from datetime import datetime, timezone
import logging

logger = logging.getLogger(__name__)

from services import product_event_log as pel

# Create router for settings endpoints
router = APIRouter(tags=["Settings"])

# Database reference - will be set by server.py
db = None

def set_db(database):
    """Set the database reference for settings routes"""
    global db
    db = database


# Import User model and get_current_user from auth routes
from routes.auth import User, get_current_user


# ==================== MODELS ====================

class EmailNotificationSettings(BaseModel):
    game_analyzed: bool = True
    weekly_summary: bool = True
    weakness_alert: bool = True


# What a player says about themselves when there is no account to read.
#
# Deliberately NOT a rating box. Someone who has never played online cannot
# answer "what is your rating?", and that is exactly the player this is for.
# These are things anyone can answer about themselves, mapped to the middle of
# a band so the first positions they see are at their level.
#
# Before this, puzzle selection used no rating at all -- one beginner, one
# intermediate, one advanced from each category for everybody -- and new
# players got 12% of the FIRST position right, then left.
SELF_ASSESSED_LEVELS = {
    "learning_moves": 500,    # still learning how the pieces move
    "know_rules": 800,        # plays with friends, knows the rules well
    "plays_regularly": 1200,  # plays online or at a club, knows some openings
    "experienced": 1600,      # comfortable, knows theory
}


class FirstLessonPlace(BaseModel):
    """Where a new student is in the first lesson, so that closing the page or
    picking up another device does not lose it. Reading their first game takes
    minutes, and nobody holds a phone open for that."""
    scene: Literal["meet", "why", "level", "moments", "steps", "connect", "start",
                   "reading", "discovery", "objective"]
    game_id: Optional[str] = Field(default=None, max_length=100)
    was_loss: Optional[bool] = None
    found: Optional[int] = None
    reading_since: Optional[int] = None  # ms since 1970, by their own clock
    at: Optional[int] = None             # when they reached this scene, likewise


# The scenes about their first game. They come after a game has been read,
# which is also when a student stops counting as new.
FIRST_GAME_SCENES = ("reading", "discovery", "objective")


class ProfileSettingsRequest(BaseModel):
    fide_rating: Optional[int] = None
    detected_rating: Optional[int] = None  # Auto-detected from linked account
    detected_platform: Optional[str] = None  # chess.com or lichess
    focus_intent: Optional[str] = None  # tactics, openings, endgames, stability
    player_motivation: Optional[str] = None  # compete, improve, learn, fun (self-declared "why are you here")
    self_assessed_level: Optional[str] = None  # one of SELF_ASSESSED_LEVELS
    # The first lesson saves an answer as it is given. Until it ends, that
    # must not mark onboarding finished.
    still_in_lesson: bool = False
    first_lesson: Optional[FirstLessonPlace] = None


class LinkAccountRequest(BaseModel):
    """Request model for linking chess accounts"""
    platform: str  # "chess.com" or "lichess"
    username: str


# ==================== EMAIL NOTIFICATION SETTINGS ====================

@router.get("/settings/email-notifications")
async def get_email_notification_settings(user: User = Depends(get_current_user)):
    """Get user's email notification preferences"""
    global db
    
    user_doc = await db.users.find_one(
        {"user_id": user.user_id},
        {"_id": 0, "email_notifications": 1, "email": 1}
    )
    
    if not user_doc:
        raise HTTPException(status_code=404, detail="User not found")
    
    # Default settings if not set
    default_settings = {
        "game_analyzed": True,
        "weekly_summary": True,
        "weakness_alert": True
    }
    
    return {
        "email": user_doc.get("email", ""),
        "notifications": user_doc.get("email_notifications", default_settings)
    }


@router.put("/settings/email-notifications")
async def update_email_notification_settings(
    settings: EmailNotificationSettings,
    user: User = Depends(get_current_user)
):
    """Update user's email notification preferences"""
    global db
    
    await db.users.update_one(
        {"user_id": user.user_id},
        {"$set": {
            "email_notifications": {
                "game_analyzed": settings.game_analyzed,
                "weekly_summary": settings.weekly_summary,
                "weakness_alert": settings.weakness_alert
            }
        }}
    )
    
    return {
        "message": "Email notification settings updated",
        "notifications": {
            "game_analyzed": settings.game_analyzed,
            "weekly_summary": settings.weekly_summary,
            "weakness_alert": settings.weakness_alert
        }
    }


@router.post("/settings/test-email")
async def send_test_email(user: User = Depends(get_current_user)):
    """Send a test email to verify email configuration"""
    global db
    # SMTP is what sends mail in production; email_service is an unconfigured
    # SendGrid stub, so this button always failed with a 503.
    from services.digest_email_service import _send_smtp

    user_doc = await db.users.find_one(
        {"user_id": user.user_id},
        {"_id": 0, "email": 1, "name": 1}
    )
    
    if not user_doc or not user_doc.get("email"):
        raise HTTPException(status_code=400, detail="No email address found for user")
    
    subject = "Chess Coach AI - Test Email"
    html_content = f"""
    <html>
    <body style="font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;">
        <div style="max-width: 600px; margin: 0 auto; padding: 20px;">
            <h2>Email Test Successful!</h2>
            <p>Hey {user_doc.get('name', 'Chess Player')}!</p>
            <p>Great news - your email notifications are working correctly.</p>
            <p>You'll receive notifications when:</p>
            <ul>
                <li>New games are analyzed</li>
                <li>Weekly progress summaries are ready</li>
                <li>Recurring weaknesses are detected</li>
            </ul>
            <p>Keep improving your game!</p>
            <p><em>— Your Chess Coach</em></p>
        </div>
    </body>
    </html>
    """
    
    success = await _send_smtp(user_doc["email"], subject, html_content)
    
    if success:
        return {"message": "Test email sent successfully", "email": user_doc["email"]}
    else:
        raise HTTPException(status_code=500, detail="Failed to send test email")


# ==================== ONBOARDING ====================

# The commit that first saved where a student was in the first lesson
# (4a3f9ebdc, 2026-12-10 04:26 +0530). Before it nothing wrote `first_lesson`,
# so a missing one says nothing at all about an older account, and those keep
# the old rule. After it, a missing one means the lesson never got going.
FIRST_LESSON_SAVED_FROM = datetime(2026, 12, 9, 22, 56, 33, tzinfo=timezone.utc)


def _made_at(user_doc: dict):
    """When the account was made, as an aware datetime, or None if unreadable."""
    raw = (user_doc or {}).get("created_at")
    if isinstance(raw, datetime):
        return raw if raw.tzinfo else raw.replace(tzinfo=timezone.utc)
    if isinstance(raw, str):
        try:
            made = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
        return made if made.tzinfo else made.replace(tzinfo=timezone.utc)
    return None


def lesson_was_never_started(user_doc: dict) -> bool:
    """Games, a linked name, and no lesson -- on an account new enough that a
    missing lesson can only mean the connect was interrupted.

    A student who skipped or finished never reaches this: `onboarding_completed`
    is set by POST /settings/profile for both (see below), and the caller
    returns on it before asking this.

    False whenever we cannot be sure: no linked name, an unreadable or missing
    created_at, or an account older than the day the lesson began saving. Being
    wrong here drags somebody back into an onboarding they already left.
    """
    if (user_doc or {}).get("first_lesson"):
        return False
    linked = any((user_doc or {}).get(f) for f in
                 ("chess_com_username", "chesscom_username", "lichess_username"))
    if not linked:
        return False
    made = _made_at(user_doc)
    return bool(made and made >= FIRST_LESSON_SAVED_FROM)


@router.get("/onboarding/status")
async def get_onboarding_status(user: User = Depends(get_current_user)):
    """
    Check if user needs onboarding.
    Returns needs_onboarding=true if the user has no linked account, no
    analyzed (imported) games, AND no real Play-with-Coach history, or if they
    are part-way through the first lesson's scenes about their own game.
    `lesson` is where they were.
    """
    global db

    # An academy child goes to their classes, never the adult onboarding.
    if user.role == "student":
        return {"needs_onboarding": False}

    user_doc = await db.users.find_one(
        {"user_id": user.user_id},
        {"_id": 0, "chess_com_username": 1, "chesscom_username": 1, "lichess_username": 1, "onboarding_completed": 1,
         "onboarding_completed_at": 1, "first_lesson": 1, "player_motivation": 1,
         "self_assessed_level": 1, "created_at": 1}
    )

    if not user_doc:
        return {"needs_onboarding": True, "reason": "user_not_found"}

    # Check if onboarding was explicitly completed
    if user_doc.get("onboarding_completed"):
        done = {"needs_onboarding": False}
        # So a device left part-way through the lesson knows it ended since.
        if user_doc.get("onboarding_completed_at"):
            done["finished_at"] = user_doc["onboarding_completed_at"]
        return done

    # Real Play-with-Coach engagement also counts as activated. Found via
    # visual testing: a user with 33 real ended coach sessions and no
    # linked account got sent to the brand-new-user onboarding hub on
    # every single page load, because this endpoint only ever checked
    # linked accounts + imported games — never coach_sessions.
    coach_session_count = await db.coach_sessions.count_documents({
        "user_id": user.user_id,
        "ended_at": {"$exists": True, "$ne": None},
    })
    if coach_session_count > 0:
        return {"needs_onboarding": False}

    lesson = user_doc.get("first_lesson")
    here = {}
    if lesson:
        here = {"lesson": {**lesson, "motivation": user_doc.get("player_motivation"),
                           "level": user_doc.get("self_assessed_level")}}
        # Their game may well have been read while they were away. They have
        # not seen it yet, so that does not finish the lesson: leaving it does.
        if lesson.get("scene") in FIRST_GAME_SCENES and lesson.get("game_id"):
            return {"needs_onboarding": True, "reason": "lesson_in_progress", **here}

    # Check if user has analyzed (imported) games
    game_count = await db.game_analyses.count_documents({"user_id": user.user_id})
    if game_count > 0:
        # ...but an analysed game is not a lesson. A student whose connect was
        # interrupted before it could save where they were has games and no
        # lesson, and used to be counted as activated and sent to /home --
        # dropped out of the first lesson without ever seeing their first game
        # read. If their account is younger than the day we started saving
        # that place, the missing lesson means exactly that.
        if lesson_was_never_started(user_doc):
            return {"needs_onboarding": True, "reason": "lesson_never_started", **here}
        return {"needs_onboarding": False}

    # Check if user has linked accounts (support both field names)
    has_linked = user_doc.get("chess_com_username") or user_doc.get("chesscom_username") or user_doc.get("lichess_username")

    if not has_linked:
        return {"needs_onboarding": True, "reason": "no_linked_accounts", **here}

    return {"needs_onboarding": True, "reason": "no_analyzed_games", **here}


class FirstDiscoveryAnswer(BaseModel):
    """A student's two taps on one moment from their own first game."""
    idea: str                      # which of the moment's `ideas` they tapped
    answer: str = ""               # their move on the board; "" = show me


async def _first_discovery_game(game_id: str, user: User):
    """The student's own game and its moment. Not a reviewer's view of it."""
    from services.first_discovery import load_moment

    game = await db.games.find_one(
        {"game_id": game_id, "user_id": user.user_id},
        {"_id": 0, "game_id": 1, "user_id": 1, "user_color": 1, "pgn": 1,
         # The moment they were already told about, if the express worker
         # proved one from the opening (services/first_moment.py).
         "first_moment_ply": 1})
    if not game:
        raise HTTPException(status_code=404, detail="Game not found")
    return game, await load_moment(db, game)


@router.get("/onboarding/first-discovery/{game_id}")
async def get_first_discovery(game_id: str, user: User = Depends(get_current_user)):
    """What the coach found in a new student's first game
    (docs/meet_your_coach_scope.md, Scenes 6 and 7). Any part may be null."""
    from services import first_discovery as fd

    game, moment = await _first_discovery_game(game_id, user)
    return {
        "praise": await fd.praise_for(db, game),
        "moment": fd.public_moment(game_id, moment) if moment else None,
        "objective": await fd.objective_for(db, user.user_id, moment),
    }


@router.post("/onboarding/first-discovery/{game_id}/answer")
async def answer_first_discovery(
    game_id: str, data: FirstDiscoveryAnswer, user: User = Depends(get_current_user),
):
    from services import first_discovery as fd

    _, moment = await _first_discovery_game(game_id, user)
    if not moment:
        raise HTTPException(status_code=404, detail="Moment not found")
    idea = next((i for i in fd.ideas(moment["before"], moment["move"])
                 if i["id"] == data.idea), None)
    if idea is None:
        raise HTTPException(status_code=422, detail="Unknown idea")
    graded = fd.grade(moment, data.answer)
    try:
        await fd.remember(db, user_id=user.user_id, game_id=game_id, m=moment,
                          idea=idea, graded=graded)
    except Exception:
        # They still get their answer; only the coach's memory of it is lost.
        logger.exception("first discovery not stored for %s", user.user_id)
    return graded


@router.post("/settings/profile")
async def update_profile_settings(req: ProfileSettingsRequest, user: User = Depends(get_current_user)):
    """
    Update user profile settings from onboarding.
    - fide_rating: Official FIDE rating (optional)
    - detected_rating: Auto-detected from Chess.com/Lichess
    - focus_intent: What user wants to improve (doesn't override diagnosis)
    """
    global db
    
    update_data = {}
    user_doc = await db.users.find_one(
        {"user_id": user.user_id}, {"_id": 0, "detected_rating": 1}
    )
    
    if req.fide_rating is not None:
        update_data["fide_rating"] = req.fide_rating
    if req.detected_rating is not None:
        update_data["detected_rating"] = req.detected_rating
        update_data["detected_platform"] = req.detected_platform
        # Auto-classify skill level based on rating
        if req.detected_rating >= 1800:
            update_data["skill_level"] = "advanced"
        elif req.detected_rating >= 1200:
            update_data["skill_level"] = "intermediate"
        else:
            update_data["skill_level"] = "developing"
    if req.focus_intent is not None:
        update_data["focus_intent"] = req.focus_intent
    if req.player_motivation is not None:
        update_data["player_motivation"] = req.player_motivation
    if req.self_assessed_level is not None:
        level = str(req.self_assessed_level).strip()
        rating = SELF_ASSESSED_LEVELS.get(level)
        if rating:
            update_data["self_assessed_level"] = level
            update_data["assessed_rating"] = rating
            # rating_resolver checks users[users.rating_source] first, so this
            # is what makes the answer actually reach puzzle selection. A real
            # platform rating set later wins, because connecting an account
            # overwrites rating_source with the platform.
            if not (user_doc or {}).get("detected_rating"):
                update_data["rating_source"] = "assessed_rating"
            update_data["skill_level"] = (
                "advanced" if rating >= 1800
                else "intermediate" if rating >= 1200
                else "developing"
            )

    if req.first_lesson is not None:
        update_data["first_lesson"] = req.first_lesson.model_dump(exclude_none=True)
    if not req.still_in_lesson:
        update_data["onboarding_completed"] = True
        update_data["onboarding_completed_at"] = datetime.now(timezone.utc).isoformat()
    if not update_data:
        return {"message": "Nothing to update"}
    
    await db.users.update_one(
        {"user_id": user.user_id},
        {"$set": update_data}
    )
    
    return {"message": "Profile updated successfully"}


async def _record_connect(user_id: str, platform: str, result: str) -> None:
    """One funnel row for the verdict on a typed username. Never raises, and
    never carries the name itself."""
    try:
        await pel.record(db, pel.OnboardingEvent.CONNECT_RESULT,
                         user_id=user_id,
                         props={"platform": platform, "result": result})
    except Exception:                                          # noqa: BLE001
        logger.warning("[connect] could not record a connect result",
                       exc_info=True)


@router.post("/settings/link-account")
async def settings_link_account(req: LinkAccountRequest, user: User = Depends(get_current_user)):
    """
    Link chess account and calculate assessed skill rating.
    """
    global db
    from skill_calibration_service import classify_time_control
    from journey_service import fetch_newest_games
    
    platform = req.platform.lower()
    username = req.username.strip()
    
    if platform not in ["chess.com", "lichess"]:
        raise HTTPException(status_code=400, detail="Invalid platform")
    
    if not username:
        raise HTTPException(status_code=400, detail="Username is required")
    
    # Does the account exist?
    #
    # This comment used to read "Validate and fetch games" above code that
    # validated nothing: it fetched, ignored the result, and saved the name
    # whatever came back. On 2026-12-09 that stored `chess_com_username = "p"`
    # and `lichess_username = "u"` for a real student eleven seconds after
    # they signed up. No game could import, every coaching surface is
    # downstream of having games, so that account reached nothing -- and the
    # student was never told why.
    #
    # The games list cannot answer this. Empty means "has not played
    # recently", which is also true of a real newcomer, and refusing the
    # newcomer would be worse than the bug. Existence is asked of the profile
    # endpoint instead. See services/platform_account.py.
    from services import platform_account as pa

    existence = await pa.account_exists(username, platform)
    not_found_message, unavailable_message = pa.messages(username, platform)

    # The verdict is recorded here, by the server, with its reason. The browser
    # cannot be the witness: a refusal is the exact moment a student closes the
    # tab. On 2026-12-09 one student's whole visit left a single row saying
    # they had pressed the button, and nothing saying it had failed or why.
    # The name itself is never recorded -- the platform and the verdict are
    # what a funnel needs. See services/product_event_log.OnboardingEvent.
    await _record_connect(
        user.user_id, platform,
        pel.ConnectResult.REFUSED_NOT_FOUND if existence == pa.NOT_FOUND
        else pel.ConnectResult.SAVED_UNCONFIRMED if existence == pa.UNAVAILABLE
        else pel.ConnectResult.LINKED)

    if existence == pa.NOT_FOUND:
        # Refused, and nothing is written. A name that cannot exist must never
        # reach the database, because quick_sync_loop then retries it for ever.
        raise HTTPException(status_code=404, detail=not_found_message)

    # The newest games only: they are what the rating below is read from, and
    # the student is watching this run. The sync fetchers return the OLDEST
    # first, so the rating used to come from games months or years old.
    #
    # Skipped when the platform is unreachable: there is nothing to fetch, and
    # no reason to make the student wait out the same outage twice.
    games = [] if existence == pa.UNAVAILABLE else await fetch_newest_games(
        username, platform, 20)
    update_field = "chess_com_username" if platform == "chess.com" else "lichess_username"
    
    # Calculate performance rating from recent games
    assessed_rating = None
    if games:
        time_controls = {}
        for g in games:
            tc = g.get("time_control") or g.get("time_class", "rapid")
            classified = classify_time_control(tc)
            if classified not in time_controls:
                time_controls[classified] = []
            
            # Extract rating from game
            rating = None
            if platform == "chess.com":
                white_rating = g.get("white", {}).get("rating")
                black_rating = g.get("black", {}).get("rating")
                white_user = g.get("white", {}).get("username", "").lower()
                if white_user == username.lower():
                    rating = white_rating
                else:
                    rating = black_rating
            else:
                players = g.get("players", {})
                white_rating = players.get("white", {}).get("rating")
                black_rating = players.get("black", {}).get("rating")
                white_user = players.get("white", {}).get("user", {}).get("name", "").lower()
                if white_user == username.lower():
                    rating = white_rating
                else:
                    rating = black_rating
            
            if rating:
                time_controls[classified].append(rating)
        
        # Get blitz or rapid rating
        if "blitz" in time_controls and time_controls["blitz"]:
            assessed_rating = sum(time_controls["blitz"]) // len(time_controls["blitz"])
        elif "rapid" in time_controls and time_controls["rapid"]:
            assessed_rating = sum(time_controls["rapid"]) // len(time_controls["rapid"])
        elif time_controls:
            # Use first available
            first_tc = list(time_controls.values())[0]
            if first_tc:
                assessed_rating = sum(first_tc) // len(first_tc)
    
    # Update user
    update_data = {
        update_field: username,
        "last_game_sync": None,  # Trigger sync
        # Clear any "this name does not exist" marker the sync wrote earlier.
        # The marker is name-scoped, so a corrected name is unblocked anyway;
        # this covers re-linking the SAME name after the platform recovers.
        pa.LINK_STATE_FIELD[platform]: None,
    }
    
    if assessed_rating:
        update_data["assessed_rating"] = assessed_rating
        update_data["rating_source"] = platform

    # Country (2026-08-24). chess.com's public profile needs no auth, so this
    # costs one extra request at link time. Lichess is captured in its OAuth
    # callback instead, where the token is available. A failed lookup adds
    # nothing rather than writing null, so linking never regresses a country
    # the other platform already gave us.
    if platform == "chess.com" and existence != pa.UNAVAILABLE:
        from services.player_country import fetch_chesscom_country, country_update_fields
        update_data.update(
            country_update_fields(await fetch_chesscom_country(username), "chesscom")
        )

    await db.users.update_one(
        {"user_id": user.user_id},
        {"$set": update_data}
    )

    response = {
        "message": "Account linked successfully",
        "platform": platform,
        "username": username,
        "assessed_rating": assessed_rating
    }
    if existence == pa.UNAVAILABLE:
        # Saved, but unconfirmed. The student is told plainly rather than being
        # shown an empty rating with no explanation; the sync picks the name up
        # and confirms it when the platform answers again.
        response["platform_unavailable"] = True
        response["message"] = unavailable_message
    return response
