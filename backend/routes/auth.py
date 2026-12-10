"""
Authentication Routes
=====================

Handles:
- Google OAuth login flow
- Emergent auth session exchange
- Dev mode login
- Session management (status, logout)
- Mobile auth
- Demo login
"""

from fastapi import APIRouter, HTTPException, Request, Response, Depends, BackgroundTasks
from fastapi.responses import HTMLResponse, RedirectResponse

from services.signup_gate import signup_allowed
from pydantic import BaseModel
from typing import Optional
from datetime import datetime, timezone, timedelta
from urllib.parse import urlencode, urlsplit
import base64
import binascii
import hashlib
import hmac
import json
import os
import secrets
import time

from services import admin_view_as as view_as
from services import coaching_room_gate
import uuid
import httpx
import logging

import bcrypt
if not hasattr(bcrypt, "__about__"):
    bcrypt.__about__ = type("about", (), {"__version__": getattr(bcrypt, "__version__", "4.0.0")})

from passlib.context import CryptContext

# Config imports
from config import SESSION_EXPIRY_DAYS, COOKIE_MAX_AGE_SECONDS

# Password hashing context. bcrypt cost is the passlib default (12),
# which is the right speed/security balance for an interactive login.
pwd_context = CryptContext(schemes=["bcrypt"], deprecated="auto")

logger = logging.getLogger(__name__)

# Create router for auth endpoints
router = APIRouter(prefix="/auth", tags=["Authentication"])

from pathlib import Path
from dotenv import load_dotenv

# Ensure environment variables are loaded
_env_path = Path(__file__).resolve().parent.parent / '.env'
if _env_path.exists():
    load_dotenv(_env_path)
_root_env = Path(__file__).resolve().parent.parent.parent / '.env'
if _root_env.exists():
    load_dotenv(_root_env)

# Database reference - will be set by server.py
db = None

def set_db(database):
    """Set the database reference for auth routes"""
    global db
    db = database

# ==================== MODELS ====================

class User(BaseModel):
    user_id: str
    # An academy child has none, on purpose: no email job may reach a child.
    email: Optional[str] = None
    name: str
    picture: Optional[str] = None
    created_at: Optional[datetime] = None
    chess_com_username: Optional[str] = None
    lichess_username: Optional[str] = None
    role: Optional[str] = "user"
    # Reviewer flag — when True, user can read games / analyses across
    # ALL users (not just their own). Used for content-quality auditors
    # like Parth Gilda, who flag bugs against any user's coaching output.
    is_reviewer: bool = False
    # Explicit provenance for analytics and test isolation. These fields are
    # returned to the authenticated client, but never contain identity data.
    is_demo: bool = False
    analytics_excluded: bool = False
    # Self-declared "why are you here" (compete/improve/learn/fun). Exposed so
    # the Home backfill prompt knows whether the user has answered yet.
    player_motivation: Optional[str] = None

    class Config:
        extra = "ignore"

    def model_dump(self):
        """Return dict representation for JSON response"""
        return {
            "user_id": self.user_id,
            "email": self.email,
            "name": self.name,
            "picture": self.picture,
            "created_at": self.created_at.isoformat() if self.created_at else None,
            "chess_com_username": self.chess_com_username,
            "lichess_username": self.lichess_username,
            "role": self.role or "user",
            "is_reviewer": self.is_reviewer,
            "is_demo": self.is_demo,
            "analytics_excluded": self.analytics_excluded,
            "player_motivation": self.player_motivation,
        }

class MobileAuthRequest(BaseModel):
    """Request for mobile Google authentication"""
    access_token: str

class DemoLoginRequest(BaseModel):
    """Request for demo login (testing only)"""
    email: str

class RegisterRequest(BaseModel):
    """Email + password signup."""
    email: str
    password: str
    name: Optional[str] = None

class LoginRequest(BaseModel):
    """Email + password sign-in."""
    email: str
    password: str

# Dev mode config
DEV_MODE = os.environ.get("DEV_MODE", "false").lower() == "true"
# Overridable so a developer can open the app AS a named student against a
# read-only copy of real data, which is the only way to see a personalised
# screen the way that student sees it. DEV_MODE already gates the whole path,
# so this changes nothing in production, and the default is unchanged.
DEV_USER_ID = os.environ.get("DEV_USER_ID", "dev_user_local")

OAUTH_STATE_VERSION = 1
OAUTH_STATE_MAX_AGE_SECONDS = 10 * 60
OAUTH_STATE_CLOCK_SKEW_SECONDS = 30
OAUTH_STATE_COOKIE = "oauth_state_nonce"
OAUTH_STATE_COOKIE_PATH = "/api/auth/google"


def _safe_frontend_redirect_path(value: Optional[str]) -> str:
    """Return a local path only; query, fragment, hosts and controls are rejected."""
    if not isinstance(value, str) or not value:
        return "/home"
    if any(ord(char) < 32 or ord(char) == 127 for char in value):
        return "/home"
    parsed = urlsplit(value)
    if parsed.scheme or parsed.netloc or parsed.query or parsed.fragment:
        return "/home"
    if not parsed.path.startswith("/") or parsed.path.startswith("//"):
        return "/home"
    return parsed.path


def _oauth_platform(value: Optional[str]) -> str:
    platform = (value or "web").strip().lower()
    if platform not in {"web", "mobile"}:
        raise HTTPException(status_code=400, detail="Unsupported OAuth platform")
    return platform


def _urlsafe_encode(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def _urlsafe_decode(value: str) -> bytes:
    return base64.urlsafe_b64decode(value + ("=" * (-len(value) % 4)))


def _encode_oauth_state(
    *,
    platform: str,
    redirect_to: str,
    nonce: str,
    secret: str,
    issued_at: Optional[int] = None,
) -> str:
    payload = {
        "iat": int(time.time()) if issued_at is None else int(issued_at),
        "nonce": nonce,
        "platform": platform,
        "redirect_to": redirect_to,
        "version": OAUTH_STATE_VERSION,
    }
    body = _urlsafe_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8"))
    signature = _urlsafe_encode(hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest())
    return f"{body}.{signature}"


def _decode_oauth_state(
    state: Optional[str],
    *,
    secret: str,
    expected_nonce: Optional[str],
    now: Optional[int] = None,
) -> dict:
    if not state or not expected_nonce or len(state) > 2048:
        raise HTTPException(status_code=400, detail="Invalid OAuth state")
    try:
        body, supplied_signature = state.split(".", 1)
        expected_signature = _urlsafe_encode(
            hmac.new(secret.encode("utf-8"), body.encode("ascii"), hashlib.sha256).digest()
        )
        if not hmac.compare_digest(supplied_signature, expected_signature):
            raise ValueError("signature mismatch")
        payload = json.loads(_urlsafe_decode(body).decode("utf-8"))
        issued_at = payload.get("iat")
        nonce = payload.get("nonce")
        platform = payload.get("platform")
        redirect_to = payload.get("redirect_to")
        if payload.get("version") != OAUTH_STATE_VERSION:
            raise ValueError("unsupported version")
        if not isinstance(issued_at, int) or isinstance(issued_at, bool):
            raise ValueError("invalid timestamp")
        current_time = int(time.time()) if now is None else int(now)
        if issued_at > current_time + OAUTH_STATE_CLOCK_SKEW_SECONDS:
            raise ValueError("future state")
        if current_time - issued_at > OAUTH_STATE_MAX_AGE_SECONDS:
            raise ValueError("expired state")
        if not isinstance(nonce, str) or not hmac.compare_digest(nonce, expected_nonce):
            raise ValueError("nonce mismatch")
        if platform not in {"web", "mobile"}:
            raise ValueError("invalid platform")
        if redirect_to != _safe_frontend_redirect_path(redirect_to):
            raise ValueError("unsafe redirect")
        return payload
    except HTTPException:
        raise
    except (ValueError, TypeError, binascii.Error, json.JSONDecodeError, UnicodeDecodeError):
        raise HTTPException(status_code=400, detail="Invalid OAuth state")


def _oauth_cookie_secure(effective_redirect_uri: str) -> bool:
    parsed = urlsplit(effective_redirect_uri)
    return parsed.scheme == "https" and parsed.hostname not in {"localhost", "127.0.0.1"}


def _set_oauth_state_cookie(response: Response, nonce: str, *, secure: bool) -> None:
    response.set_cookie(
        key=OAUTH_STATE_COOKIE,
        value=nonce,
        max_age=OAUTH_STATE_MAX_AGE_SECONDS,
        httponly=True,
        secure=secure,
        samesite="lax",
        path=OAUTH_STATE_COOKIE_PATH,
    )


def _delete_oauth_state_cookie(response: Response) -> None:
    response.delete_cookie(key=OAUTH_STATE_COOKIE, path=OAUTH_STATE_COOKIE_PATH)


def _web_auth_payload(user_doc: dict) -> dict:
    """Web auth credentials live only in the HttpOnly cookie."""
    return {"user": user_doc}

# Helper for current user
async def _resolve_view_as(request: Request, real_user: User) -> Optional[User]:
    """Swap in the viewed user when a super-admin has a view-as session open.

    Returns None for everybody else, which is almost every request, so the
    cost on the normal path is one absent cookie.

    The read-only rule is enforced here rather than per-endpoint. Every
    authenticated route already depends on `get_current_user`, so a new route
    inherits the block instead of opting into it -- there is nothing for it to
    forget. See services/admin_view_as.py and docs/admin_view_as_scope.md.
    """
    token = request.cookies.get(view_as.COOKIE_NAME)
    if not token or db is None:
        return None

    from routes.admin import _is_admin_email

    session = await view_as.resolve(db, token, real_user, _is_admin_email)
    if not session:
        return None

    if view_as.is_write(request.method, request.url.path):
        raise HTTPException(status_code=403, detail=view_as.READ_ONLY_MESSAGE)

    target_doc = await db.users.find_one(
        {"user_id": session["target_user_id"]}, {"_id": 0}
    )
    if not target_doc:
        return None

    # Carried so /auth/me can report it and the banner cannot be missed.
    request.state.view_as = session
    return User(**target_doc)


async def get_current_user(request: Request) -> Optional[User]:
    """Authenticate web cookies or explicitly mobile bearer sessions."""
    global db
    session_token = request.cookies.get("session_token")
    credential_source = "cookie" if session_token else None

    # Bearer auth is reserved for native sessions. A browser cookie always wins.
    auth_header = request.headers.get("Authorization")
    if not session_token and auth_header and auth_header.startswith("Bearer "):
        session_token = auth_header.split(" ", 1)[1].strip()
        credential_source = "bearer"
    
    if session_token and db is not None:
        session = await db.user_sessions.find_one({"session_token": session_token}, {"_id": 0})
        if session:
            if credential_source == "bearer" and session.get("is_mobile") is not True:
                raise HTTPException(status_code=401, detail="Not authenticated")
            # Check expiry
            expires_at = session.get("expires_at")
            if expires_at:
                if isinstance(expires_at, str):
                    expires_at = datetime.fromisoformat(expires_at.replace('Z', '+00:00'))
                if expires_at < datetime.now(timezone.utc):
                    raise HTTPException(status_code=401, detail="Not authenticated")
            
            user_doc = await db.users.find_one({"user_id": session["user_id"]}, {"_id": 0})
            if user_doc:
                real_user = User(**user_doc)
                viewed = await _resolve_view_as(request, real_user)
                return viewed if viewed is not None else real_user

    if credential_source is not None:
        raise HTTPException(status_code=401, detail="Not authenticated")
    
    # Dev mode fallback
    if DEV_MODE and db is not None:
        dev_user = await db.users.find_one({"user_id": DEV_USER_ID}, {"_id": 0})
        if not dev_user:
            dev_user = {
                "user_id": DEV_USER_ID,
                "email": "dev@localhost",
                "name": "Dev User",
                "created_at": datetime.now(timezone.utc).isoformat(),
                "rating": 1300
            }
            await db.users.insert_one(dev_user)
            logger.info(f"Created dev user: {DEV_USER_ID}")
        return User(**dev_user)
    
    # No valid authentication
    raise HTTPException(status_code=401, detail="Not authenticated")


async def _drop_expired_sessions(user_id: str) -> None:
    """Clear this account's dead sessions as a new one starts.

    Signing in used to end every other session too, so picking up a laptop
    signed the phone out. Now each device keeps its own until it signs out or
    expires. What ends all of them: signing out of all devices, a new password,
    or deleting the account.

    The database's own expiry index does not do this: it only reads real
    dates, and expires_at is stored as text (UTC, so it compares in order).
    """
    await db.user_sessions.delete_many({
        "user_id": user_id,
        "expires_at": {"$lt": datetime.now(timezone.utc).isoformat()},
    })


# ==================== WHO OWNS THE EMAIL ====================
# Signing up with a password never checks that the email is yours, so a stranger
# can open an account on someone else's. Google and a reset link do check. Until
# one of them has (`email_proven_at`), the password may be a stranger's.

def email_is_confirmed(user: dict) -> bool:
    """Is this account's email really its owner's?

    Ask before an email gives someone access to other people. No password means
    Google is the only way in, so Google has already checked it.
    """
    if not user.get("email") or user.get("is_demo"):
        return False
    return bool(user.get("email_proven_at")) or not user.get("password_hash")


def _google_has_checked(google_data: dict) -> None:
    """Google proves an email is yours only once it has checked it itself."""
    if google_data.get("verified_email") is False:
        raise HTTPException(status_code=403, detail="Confirm this email with Google first, then try again.")


async def _owner_came_in_with_google(user: dict, background: Optional[BackgroundTasks] = None) -> None:
    """The owner of this email is here. Turn off a password nobody proved.

    The password goes before the sessions: `_session_for_password` relies on
    that order. The owner is in through Google and can choose a new password
    with "Forgot password".
    """
    user_id = user["user_id"]
    if user.get("email_proven_at"):
        return
    now = datetime.now(timezone.utc).isoformat()
    unproven = {"user_id": user_id, "email_proven_at": {"$exists": False}}
    # Resets from before this field existed. Using the link proved the email,
    # and only someone who knew that password could have changed it since.
    if not await db.password_resets.find_one({"user_id": user_id, "used_at": {"$ne": None}}, {"_id": 1}):
        removed = await db.users.update_one(
            {**unproven, "password_hash": {"$exists": True}},
            {"$unset": {"password_hash": ""}, "$set": {"email_proven_at": now, "password_removed_at": now}})
        if removed.modified_count:
            await db.user_sessions.delete_many({"user_id": user_id})
            logger.info("unproven password removed, its owner signed in with Google: %s", user_id)
            if background is not None:
                background.add_task(_send_password_removed, user["email"])
            return
    await db.users.update_one(unproven, {"$set": {"email_proven_at": now}})


# ==================== GOOGLE OAUTH ====================

def _get_google_config():
    client_id = os.environ.get('GOOGLE_CLIENT_ID', '').strip()
    client_secret = os.environ.get('GOOGLE_CLIENT_SECRET', '').strip()
    redirect_uri = os.environ.get('GOOGLE_REDIRECT_URI', '').strip()
    frontend_url = os.environ.get('FRONTEND_URL', 'http://localhost:3000').strip()
    return client_id, client_secret, redirect_uri, frontend_url

@router.get("/google/login")
async def google_login(
    request: Request,
    response: Response,
    platform: Optional[str] = None,
    redirect_to: Optional[str] = None,
    flow: Optional[str] = None,
):
    """
    Redirect user to Google OAuth consent screen.
    Frontend should redirect to this endpoint to start login flow.
    """
    client_id, client_secret, redirect_uri, _ = _get_google_config()
    if not client_id:
        raise HTTPException(status_code=500, detail="Google OAuth not configured")
    
    effective_redirect_uri = redirect_uri or str(request.base_url).rstrip('/') + '/api/auth/google/callback'
    
    plat = _oauth_platform(platform or request.query_params.get("platform", "web"))
    dest = _safe_frontend_redirect_path(redirect_to or request.query_params.get("redirect_to", "/home"))
    nonce = secrets.token_urlsafe(32)
    state = _encode_oauth_state(
        platform=plat,
        redirect_to=dest,
        nonce=nonce,
        secret=client_secret,
    )

    google_auth_url = "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode({
        "client_id": client_id,
        "redirect_uri": effective_redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "access_type": "offline",
        "prompt": "consent",
        "state": state,
    })
    secure_cookie = _oauth_cookie_secure(effective_redirect_uri)

    if flow == "redirect":
        if plat != "mobile":
            raise HTTPException(status_code=400, detail="Redirect flow is mobile only")
        redirect_response = RedirectResponse(url=google_auth_url, status_code=302)
        _set_oauth_state_cookie(redirect_response, nonce, secure=secure_cookie)
        return redirect_response

    _set_oauth_state_cookie(response, nonce, secure=secure_cookie)
    return {"auth_url": google_auth_url}


@router.get("/google/callback")
async def google_callback(code: str, response: Response, request: Request, state: Optional[str] = None, background_tasks: BackgroundTasks = None):
    """
    Handle Google OAuth callback.
    Exchange authorization code for tokens and create user session.
    """
    global db
    print(f"[AUTH] OAuth callback - Origin: {request.headers.get('origin')}, Referer: {request.headers.get('referer')}")
    
    client_id, client_secret, redirect_uri, frontend_url = _get_google_config()
    if not client_id or not client_secret:
        raise HTTPException(status_code=500, detail="Google OAuth not configured")
    
    effective_redirect_uri = redirect_uri or str(request.base_url).rstrip('/') + '/api/auth/google/callback'
    
    state_payload = _decode_oauth_state(
        state or request.query_params.get("state"),
        secret=client_secret,
        expected_nonce=request.cookies.get(OAUTH_STATE_COOKIE),
    )
    oauth_platform = state_payload["platform"]
    redirect_to = state_payload["redirect_to"]

    try:
        async with httpx.AsyncClient() as client_http:
            token_resp = await client_http.post(
                "https://oauth2.googleapis.com/token",
                data={
                    "code": code,
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "redirect_uri": effective_redirect_uri,
                    "grant_type": "authorization_code"
                }
            )
            
            if token_resp.status_code != 200:
                logger.error(f"Token exchange failed: {token_resp.text}")
                raise HTTPException(status_code=401, detail="Failed to exchange authorization code")
            
            tokens = token_resp.json()
            access_token = tokens.get("access_token")
            
            user_resp = await client_http.get(
                "https://www.googleapis.com/oauth2/v2/userinfo",
                headers={"Authorization": f"Bearer {access_token}"}
            )
            
            if user_resp.status_code != 200:
                raise HTTPException(status_code=401, detail="Failed to get user info from Google")
            
            google_data = user_resp.json()
        
        _google_has_checked(google_data)
        email = google_data.get("email")
        name = google_data.get("name", email.split("@")[0] if email else "User")
        picture = google_data.get("picture")
        
        if not email:
            raise HTTPException(status_code=400, detail="Email not provided by Google")
        
        user_id = f"user_{uuid.uuid4().hex[:12]}"
        session_token = f"session_{uuid.uuid4().hex}"
        
        existing_user = await db.users.find_one({"email": email}, {"_id": 0})
        
        if existing_user:
            user_id = existing_user["user_id"]
            await _owner_came_in_with_google(existing_user, background_tasks)
            await db.users.update_one(
                {"user_id": user_id},
                {"$set": {
                    "name": name,
                    "picture": picture,
                    "last_login": datetime.now(timezone.utc).isoformat()
                }}
            )
        else:
            # INVITE-ONLY (2026-09-19). Creation is gated; authentication is
            # not. existing_user above matched on email, so every current user
            # still signs in -- only a brand-new email reaches this branch.
            # docs/invite_only_signup_scope.md
            if not await signup_allowed(db, email):
                logger.info(f"[INVITE-ONLY] blocked new signup for {email}")
                _fe = frontend_url or os.environ.get('FRONTEND_URL', 'http://localhost:3000').strip()
                bounce = RedirectResponse(url=f"{_fe.rstrip('/')}/invite?status=not_invited")
                _delete_oauth_state_cookie(bounce)
                return bounce
            user_doc = {
                "user_id": user_id,
                "email": email,
                "email_proven_at": datetime.now(timezone.utc).isoformat(),
                "name": name,
                "picture": picture,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "chess_com_username": None,
                "lichess_username": None
            }
            await db.users.insert_one(user_doc)
        
        await _drop_expired_sessions(user_id)
        
        session_doc = {
            "user_id": user_id,
            "session_token": session_token,
            "expires_at": (datetime.now(timezone.utc) + timedelta(days=SESSION_EXPIRY_DAYS)).isoformat(),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "is_mobile": oauth_platform == "mobile",
        }
        await db.user_sessions.insert_one(session_doc)

        # Backfill coach memory from imported games on first login (non-blocking)
        is_first_login = not existing_user or not existing_user.get("coach_memory_initialized")
        if is_first_login and background_tasks:
            from services.coach_memory import backfill_coach_memory_from_imported_games
            background_tasks.add_task(backfill_coach_memory_from_imported_games, db, user_id)

        if oauth_platform == "mobile":
            app_url = "chessguru://auth?" + urlencode({"token": session_token, "user_id": user_id})
            html_content = f"""<!DOCTYPE html>
<html>
<head>
    <meta charset="utf-8">
    <title>Signing in...</title>
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <meta http-equiv="refresh" content="0;url={app_url}">
    <style>
        * {{ box-sizing: border-box; margin: 0; padding: 0; }}
        body {{
            font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
            background: #09090b;
            color: #f4f4f5;
            display: flex;
            align-items: center;
            justify-content: center;
            min-height: 100vh;
            padding: 24px;
            text-align: center;
        }}
        .card {{
            background: #18181b;
            border: 1px solid #27272a;
            border-radius: 20px;
            padding: 36px 28px;
            max-width: 380px;
            width: 100%;
        }}
        .logo {{ font-size: 44px; margin-bottom: 16px; }}
        h2 {{ font-size: 20px; font-weight: 700; margin-bottom: 8px; color: #fff; }}
        p {{ font-size: 14px; color: #a1a1aa; line-height: 1.5; margin-bottom: 24px; }}
        .btn {{
            display: inline-block;
            width: 100%;
            padding: 14px 20px;
            background: #B7F34A;
            color: #0A1712;
            text-decoration: none;
            font-weight: 700;
            border-radius: 12px;
            font-size: 16px;
        }}
    </style>
    <script>
        window.onload = function() {{
            window.location.href = "{app_url}";
        }};
    </script>
</head>
<body>
    <div class="card">
        <div class="logo">♟️</div>
        <h2>Sign In Successful!</h2>
        <p>Connecting back to your ChessGuru App...</p>
        <a href="{app_url}" class="btn">Open ChessGuru App</a>
    </div>
</body>
</html>"""
            html_response = HTMLResponse(content=html_content)
            _delete_oauth_state_cookie(html_response)
            return html_response

        if not frontend_url:
            frontend_url = os.environ.get('FRONTEND_URL', 'http://localhost:3000').strip()
        redirect_url = f"{frontend_url.rstrip('/')}{redirect_to}?auth=success"

        is_localhost = "localhost" in frontend_url or "127.0.0.1" in frontend_url
        redirect_response = RedirectResponse(url=redirect_url)
        _delete_oauth_state_cookie(redirect_response)
        redirect_response.set_cookie(
            key="session_token",
            value=session_token,
            httponly=True,
            secure=False if is_localhost else True,
            samesite="lax",
            path="/",
            max_age=COOKIE_MAX_AGE_SECONDS
        )
        return redirect_response
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Google OAuth error: {e}")
        raise HTTPException(status_code=500, detail="Authentication failed")


@router.post("/session")
async def create_session(request: Request, response: Response):
    """Exchange session_id for session_token (Emergent auth - only works in Emergent environment)"""
    global db
    from llm_service import get_provider_mode
    
    if get_provider_mode() != "emergent":
        raise HTTPException(
            status_code=404, 
            detail="This auth method is not available. Use /api/auth/google/login instead."
        )
    
    body = await request.json()
    session_id = body.get("session_id")
    
    if not session_id:
        raise HTTPException(status_code=400, detail="session_id required")
    
    async with httpx.AsyncClient() as client_http:
        resp = await client_http.get(
            "https://demobackend.emergentagent.com/auth/v1/env/oauth/session-data",
            headers={"X-Session-ID": session_id}
        )
        
        if resp.status_code != 200:
            raise HTTPException(status_code=401, detail="Invalid session_id")
        
        data = resp.json()
    
    user_id = f"user_{uuid.uuid4().hex[:12]}"
    session_token = data.get("session_token", f"session_{uuid.uuid4().hex}")
    
    existing_user = await db.users.find_one({"email": data["email"]}, {"_id": 0})
    
    if existing_user:
        user_id = existing_user["user_id"]
        await _owner_came_in_with_google(existing_user)
        await db.users.update_one(
            {"user_id": user_id},
            {"$set": {
                "name": data["name"],
                "picture": data.get("picture")
            }}
        )
    else:
        # INVITE-ONLY (2026-09-19): same gate as the other creation paths.
        if not await signup_allowed(db, data["email"]):
            logger.info(f"[INVITE-ONLY] blocked session signup for {data['email']}")
            raise HTTPException(
                status_code=403,
                detail="ChessGuru is invite-only right now. Request an invite at chessguru.ai.",
            )
        user_doc = {
            "user_id": user_id,
            "email": data["email"],
            "email_proven_at": datetime.now(timezone.utc).isoformat(),
            "name": data["name"],
            "picture": data.get("picture"),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "chess_com_username": None,
            "lichess_username": None
        }
        await db.users.insert_one(user_doc)
    
    await _drop_expired_sessions(user_id)
    
    session_doc = {
        "user_id": user_id,
        "session_token": session_token,
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=SESSION_EXPIRY_DAYS)).isoformat(),
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    await db.user_sessions.insert_one(session_doc)
    
    response.set_cookie(
        key="session_token",
        value=session_token,
        httponly=True,
        secure=True,
        samesite="none",
        path="/",
        max_age=COOKIE_MAX_AGE_SECONDS
    )
    
    user_doc = await db.users.find_one({"user_id": user_id}, {"_id": 0})
    return user_doc


@router.get("/dev-login")
async def dev_login(response: Response):
    """
    DEV MODE ONLY: Auto-login without Google OAuth.
    Use this for local testing when Google OAuth redirect doesn't work.
    """
    global db
    
    if not DEV_MODE:
        raise HTTPException(status_code=403, detail="Dev login only available in DEV_MODE")
    
    dev_user = await db.users.find_one({"user_id": DEV_USER_ID}, {"_id": 0})
    if not dev_user:
        new_user = {
            "user_id": DEV_USER_ID,
            "email": "dev@localhost",
            "name": "Dev User",
            "created_at": datetime.now(timezone.utc).isoformat(),
            "rating": 1300,
            "chess_com_username": None,
            "lichess_username": None
        }
        await db.users.insert_one(new_user)
        dev_user = await db.users.find_one({"user_id": DEV_USER_ID}, {"_id": 0})
    
    session_token = str(uuid.uuid4())
    await _drop_expired_sessions(DEV_USER_ID)
    
    session_doc = {
        "user_id": DEV_USER_ID,
        "session_token": session_token,
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=SESSION_EXPIRY_DAYS)).isoformat(),
        "created_at": datetime.now(timezone.utc).isoformat()
    }
    await db.user_sessions.insert_one(session_doc)
    
    response.set_cookie(
        key="session_token",
        value=session_token,
        httponly=True,
        secure=_web_session_cookie_secure(),
        samesite="lax",
        path="/",
        max_age=COOKIE_MAX_AGE_SECONDS
    )
    
    logger.info(f"Dev user logged in: {DEV_USER_ID}")
    return {"status": "ok", "user": dev_user, "message": "Dev login successful"}


# ==================== EMAIL + PASSWORD AUTH ====================

def _web_session_cookie_secure() -> bool:
    """Keep production cookies Secure without breaking plain-http local QA."""
    frontend_url = os.environ.get("FRONTEND_URL", "").strip()
    if frontend_url:
        parsed = urlsplit(frontend_url)
        if parsed.scheme == "http" and parsed.hostname in {"localhost", "127.0.0.1"}:
            return False
        return True
    return not DEV_MODE


def _issue_session_cookie(response: Response, session_token: str) -> None:
    """Apply the standard session cookie used by every auth path here."""
    response.set_cookie(
        key="session_token",
        value=session_token,
        httponly=True,
        secure=_web_session_cookie_secure(),
        samesite="lax",
        path="/",
        max_age=COOKIE_MAX_AGE_SECONDS,
    )


async def _create_session(user_id: str) -> str:
    """Sign this browser in and return its token. Other devices stay signed in."""
    global db
    await _drop_expired_sessions(user_id)
    session_token = f"session_{uuid.uuid4().hex}"
    await db.user_sessions.insert_one({
        "user_id": user_id,
        "session_token": session_token,
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=SESSION_EXPIRY_DAYS)).isoformat(),
        "created_at": datetime.now(timezone.utc).isoformat(),
    })
    return session_token


async def _session_for_password(user_id: str, password_hash: str) -> str:
    """Sign in with a password that has just been checked.

    Checking takes long enough for the owner to arrive and turn that password
    off in the middle. Then this is the stranger, so it must not get in.
    """
    session_token = await _create_session(user_id)
    if not await db.users.find_one({"user_id": user_id, "password_hash": password_hash}, {"_id": 1}):
        await db.user_sessions.delete_many({"session_token": session_token})
        raise HTTPException(status_code=401, detail="Invalid email or password")
    return session_token


@router.post("/register")
async def register(req: RegisterRequest, response: Response):
    """Create a new user with email + password and log them in."""
    global db

    email = (req.email or "").strip().lower()
    if "@" not in email or len(email) < 5:
        raise HTTPException(status_code=400, detail="Valid email required")
    if len(req.password or "") < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")

    existing = await db.users.find_one({"email": email}, {"_id": 0})
    if existing:
        if existing.get("password_hash"):
            raise HTTPException(status_code=409, detail="Email already registered. Please log in.")
        # Account exists from Google/demo path with no password set. Tell the
        # user explicitly rather than silently overwriting or merging.
        raise HTTPException(
            status_code=409,
            detail="This email is already linked to another login method. Use that to sign in.",
        )

    name = (req.name or "").strip() or email.split("@")[0]
    user_id = f"user_{uuid.uuid4().hex[:12]}"

    # INVITE-ONLY (2026-09-19): password signup is closed unless the email was
    # invited from the waitlist. docs/invite_only_signup_scope.md
    if not await signup_allowed(db, email):
        logger.info(f"[INVITE-ONLY] blocked registration for {email}")
        raise HTTPException(
            status_code=403,
            detail="ChessGuru is invite-only right now. Request an invite and we will be in touch.",
        )

    user_doc = {
        "user_id": user_id,
        "email": email,
        "name": name,
        "picture": None,
        "password_hash": pwd_context.hash(req.password),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "chess_com_username": None,
        "lichess_username": None,
    }
    await db.users.insert_one(user_doc)

    session_token = await _create_session(user_id)
    _issue_session_cookie(response, session_token)

    user_doc.pop("_id", None)
    user_doc.pop("password_hash", None)
    return _web_auth_payload(user_doc)


@router.post("/login")
async def login(req: LoginRequest, response: Response):
    """Log in with email + password, or, for an academy child, the username
    and password the coach set (routes/academy.set_student_login)."""
    global db

    ident = (req.email or "").strip().lower()
    if "@" in ident:
        user = await db.users.find_one({"email": ident})
    else:
        # Children have no email; only accounts an academy manages carry a username.
        user = await db.users.find_one({"username": ident, "managed_by_academy": True}) if ident else None
    if not user or not user.get("password_hash"):
        raise HTTPException(status_code=401, detail="Invalid email or password")

    if not pwd_context.verify(req.password or "", user["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password")

    session_token = await _session_for_password(user["user_id"], user["password_hash"])
    _issue_session_cookie(response, session_token)

    user.pop("_id", None)
    user.pop("password_hash", None)
    return _web_auth_payload(user)


# ---- forgot, change and delete --------------------------------------------
# A password account had no way back in and no way out: no reset, no change, and
# a privacy page promising deletion with nothing to press. Found on 2026-11-07.

PASSWORD_RESET_MINUTES = 60
MAX_RESETS_PER_HOUR = 3


class ForgotPasswordRequest(BaseModel):
    email: str


class ResetPasswordRequest(BaseModel):
    token: str
    password: str


class ChangePasswordRequest(BaseModel):
    current_password: str
    new_password: str


class DeleteAccountRequest(BaseModel):
    confirm_email: str
    password: Optional[str] = None


def _reset_hash(token: str) -> str:
    """Only the hash is stored, so a database read cannot reset a password."""
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _site() -> str:
    return (os.environ.get("FRONTEND_URL") or "https://chessguru.ai").rstrip("/")


def _mail_page(*paragraphs: str) -> str:
    body = "".join(f'<p style="margin:0 0 14px">{p}</p>' for p in paragraphs)
    return ('<div style="font-family:Arial,sans-serif;font-size:15px;line-height:1.5;color:#1c1c1c;'
            f'max-width:520px">{body}</div>')


async def _send_password_help(user: dict, email: str) -> None:
    """Runs after the response, so the page answers the same either way."""
    from services.digest_email_service import _send_smtp

    now = datetime.now(timezone.utc)
    if not user.get("password_hash") and not user.get("password_removed_at"):
        await _send_smtp(email, "Signing in to ChessGuru", _mail_page(
            "You asked to reset your ChessGuru password.",
            "This account has no password. It signs in with Google, so use "
            f'<a href="{_site()}/login">Continue with Google</a> on the sign-in page.',
            "If this was not you, you can ignore this email."))
        return
    recent = await db.password_resets.count_documents(
        {"user_id": user["user_id"], "created_at": {"$gte": now - timedelta(hours=1)}})
    if recent >= MAX_RESETS_PER_HOUR:
        logger.info("password reset limit reached for %s", user["user_id"])
        return
    token = secrets.token_urlsafe(32)
    await db.password_resets.insert_one({
        "token_hash": _reset_hash(token), "user_id": user["user_id"], "created_at": now,
        "expires_at": now + timedelta(minutes=PASSWORD_RESET_MINUTES), "used_at": None})
    # "code", not "token": the app strips ?token= from every URL on load.
    link = f"{_site()}/reset-password?code={token}"
    await _send_smtp(email, "Reset your ChessGuru password", _mail_page(
        "You asked to reset your ChessGuru password.",
        f'<a href="{link}">Choose a new password</a>',
        "The link works once, for one hour. If this was not you, you can ignore this email."))


async def _send_password_removed(email: str) -> None:
    from services.digest_email_service import _send_smtp

    await _send_smtp(email, "We turned off your ChessGuru password", _mail_page(
        "You signed in to ChessGuru with Google. Your account also had a password, and we never checked "
        "that it was yours. To keep your account safe, we turned that password off and signed out your other devices.",
        "Nothing else has changed. Keep using "
        f'<a href="{_site()}/login">Continue with Google</a>.',
        "Want a password too? Press Forgot password on the sign-in page and choose a new one."))


# ---- confirm your email -----------------------------------------------------
# The link only works for whoever is signed in to the account it was sent for.
# So if a stranger signed up with your email, opening the link (or a mail
# scanner opening it) does not confirm the stranger's account.

CONFIRM_EMAIL_HOURS = 24
MAX_CONFIRMS_PER_HOUR = 3


class ConfirmEmailRequest(BaseModel):
    code: str


async def _account_email(user: User) -> dict:
    return await db.users.find_one(
        {"user_id": user.user_id},
        {"_id": 0, "email": 1, "email_proven_at": 1, "password_hash": 1, "is_demo": 1}) or {}


@router.post("/send-confirm-email")
async def send_confirm_email(user: User = Depends(get_current_user)):
    from services.digest_email_service import _send_smtp

    account = await _account_email(user)
    if not account.get("email"):
        raise HTTPException(status_code=409, detail="This account has no email.")
    if email_is_confirmed(account):
        return {"confirmed": True}
    now = datetime.now(timezone.utc)
    recent = await db.email_confirmations.count_documents(
        {"user_id": user.user_id, "created_at": {"$gte": now - timedelta(hours=1)}})
    if recent >= MAX_CONFIRMS_PER_HOUR:
        raise HTTPException(status_code=429, detail="We have sent you a few already. Look in your spam folder, or try again later.")
    token = secrets.token_urlsafe(32)
    row = {"token_hash": _reset_hash(token), "user_id": user.user_id, "created_at": now,
           "expires_at": now + timedelta(hours=CONFIRM_EMAIL_HOURS)}
    await db.email_confirmations.insert_one(dict(row))
    link = f"{_site()}/settings?confirm_email={token}"
    sent = await _send_smtp(account["email"], "Confirm your email for ChessGuru", _mail_page(
        "You asked to confirm your email for ChessGuru.",
        f'<a href="{link}">Confirm my email</a>',
        "Open it where you are signed in to ChessGuru. The link works for one day. "
        "If this was not you, you can ignore this email."))
    if not sent:
        # Not their fault, so it must not use up one of their tries.
        await db.email_confirmations.delete_one({"token_hash": row["token_hash"]})
        raise HTTPException(status_code=502, detail="We could not send the email. Please try again.")
    return {"confirmed": False, "sent": True}


@router.post("/confirm-email")
async def confirm_email(req: ConfirmEmailRequest, user: User = Depends(get_current_user)):
    if email_is_confirmed(await _account_email(user)):
        return {"confirmed": True}          # pressed twice, or Google got there first
    now = datetime.now(timezone.utc)
    row = await db.email_confirmations.find_one(
        {"user_id": user.user_id, "token_hash": _reset_hash(req.code or "")})
    expires = (row or {}).get("expires_at")
    if expires is not None and expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)  # Motor hands back naive dates
    if not expires or expires <= now:
        raise HTTPException(status_code=400, detail="This link is old or is for another account. Send yourself a new one.")
    await db.users.update_one({"user_id": user.user_id}, {"$set": {"email_proven_at": now.isoformat()}})
    await db.email_confirmations.delete_many({"user_id": user.user_id})
    return {"confirmed": True}


@router.post("/forgot-password")
async def forgot_password(req: ForgotPasswordRequest, background: BackgroundTasks):
    """The answer never says whether the email has an account."""
    email = (req.email or "").strip().lower()
    user = await db.users.find_one({"email": email},
                                   {"_id": 0, "user_id": 1, "password_hash": 1,
                                    "password_removed_at": 1}) if "@" in email else None
    if user:
        background.add_task(_send_password_help, user, email)
    return {"ok": True}


@router.post("/reset-password")
async def reset_password(req: ResetPasswordRequest):
    if len(req.password or "") < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")
    now = datetime.now(timezone.utc)
    row = await db.password_resets.find_one({"token_hash": _reset_hash(req.token or "")})
    expires = (row or {}).get("expires_at")
    if expires is not None and expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)  # Motor hands back naive dates
    if not row or row.get("used_at") or not expires or expires <= now:
        raise HTTPException(status_code=400, detail="This link has expired. Ask for a new one.")
    claimed = await db.password_resets.update_one(
        {"token_hash": row["token_hash"], "used_at": None}, {"$set": {"used_at": now}})
    if not getattr(claimed, "modified_count", 1):
        raise HTTPException(status_code=400, detail="This link has expired. Ask for a new one.")
    # The link went to the inbox, so this password is the owner's.
    await db.users.update_one({"user_id": row["user_id"]},
                              {"$set": {"password_hash": pwd_context.hash(req.password),
                                        "email_proven_at": now.isoformat()},
                               "$unset": {"password_removed_at": ""}})
    # Anyone who had the old password is signed out everywhere.
    await db.user_sessions.delete_many({"user_id": row["user_id"]})
    return {"ok": True}


@router.post("/change-password")
async def change_password(req: ChangePasswordRequest, response: Response,
                          user: User = Depends(get_current_user)):
    doc = await db.users.find_one({"user_id": user.user_id}, {"_id": 0, "password_hash": 1})
    if not (doc or {}).get("password_hash"):
        raise HTTPException(status_code=409, detail="You sign in with Google, so there is no password to change.")
    if not pwd_context.verify(req.current_password or "", doc["password_hash"]):
        raise HTTPException(status_code=400, detail="Your current password is not right.")
    if len(req.new_password or "") < 8:
        raise HTTPException(status_code=400, detail="Password must be at least 8 characters")
    new_hash = pwd_context.hash(req.new_password)
    # Only over the password just checked: it may have been turned off meanwhile.
    changed = await db.users.update_one({"user_id": user.user_id, "password_hash": doc["password_hash"]},
                                        {"$set": {"password_hash": new_hash}})
    if not changed.matched_count:
        raise HTTPException(status_code=400, detail="Your current password is not right.")
    # Every other device is signed out; this browser gets a new session.
    await db.user_sessions.delete_many({"user_id": user.user_id})
    _issue_session_cookie(response, await _session_for_password(user.user_id, new_hash))
    return {"ok": True}


@router.post("/delete-account")
async def delete_account(req: DeleteAccountRequest, request: Request, response: Response,
                         user: User = Depends(get_current_user)):
    """Delete this person and everything they hold. Cannot be undone.

    An academy owner must remove the children first: each child's data has its
    own parent, and removing it says so to that family.
    """
    from services.account_deletion import delete_user_rows
    from services.signup_gate import WAITLIST_COLLECTION

    if getattr(request.state, "view_as", None):
        raise HTTPException(status_code=403, detail="End the view-as session first.")
    doc = await db.users.find_one({"user_id": user.user_id},
                                  {"_id": 0, "email": 1, "password_hash": 1, "role": 1})
    if not doc:
        raise HTTPException(status_code=404, detail="Account not found.")
    if doc.get("role") == "admin":
        raise HTTPException(status_code=409, detail="An admin account cannot be deleted here.")
    if doc.get("role") == "student":
        # A child's parent decides this, from the link they were given.
        raise HTTPException(status_code=409, detail="Ask your parent or your coach to do this.")
    email = (doc.get("email") or "").strip().lower()
    if (req.confirm_email or "").strip().lower() != email:
        raise HTTPException(status_code=400, detail="Type your email to confirm.")
    if doc.get("password_hash") and not pwd_context.verify(req.password or "", doc["password_hash"]):
        raise HTTPException(status_code=400, detail="That password is not right.")
    owned = [r["academy_id"] async for r in db.academy_staff.find(
        {"user_id": user.user_id, "role": "owner"}, {"_id": 0, "academy_id": 1})]
    if owned and await db.academy_students.count_documents(
            {"academy_id": {"$in": owned}, "deleted_at": None}):
        raise HTTPException(status_code=409,
                            detail="Your academy still has children. Remove them first, so each family's data goes too.")
    for name in ("academy_batches", "academy_staff", "academies"):
        await db[name].delete_many({"academy_id": {"$in": owned}})
    await delete_user_rows(db, user.user_id, keep={"payment_intents"})  # tax records, see the privacy page
    await db[WAITLIST_COLLECTION].delete_many({"email": email})
    response.delete_cookie(key="session_token", path="/")
    logger.info("account deleted by its owner: %s", user.user_id)
    return {"ok": True}


@router.get("/status")
async def auth_status():
    """Check if DEV_MODE is enabled"""
    return {"dev_mode": DEV_MODE}


@router.get("/me")
async def get_me(request: Request, user: User = Depends(get_current_user)):
    """Get current user profile.

    While a view-as session is open this is the viewed user, and `viewing_as`
    says so. The banner reads it, so there is no state in which the admin is
    looking at somebody else's pages without the page saying whose.
    """
    payload = user.model_dump()
    # Settings offers a password change only to someone who has a password.
    account = await _account_email(user)
    payload["has_password"] = "password_hash" in account
    # None for a child, who has no email to confirm.
    payload["email_confirmed"] = email_is_confirmed(account) if account.get("email") else None
    session = getattr(request.state, "view_as", None)
    if session:
        payload["viewing_as"] = session
    # Presentation gate for the coaching-room redesign. During a view-as
    # session the person actually looking at the screen is the admin, so the
    # presentation follows their account rather than the one being read.
    # Presentation only: it never gates chess content, evidence or permission.
    viewer_id = (session or {}).get("admin_user_id") or user.user_id
    payload["coaching_room_v2"] = coaching_room_gate.is_enabled(viewer_id)
    # The five coach pages (docs/coach_pages_scope.md): the player's own flag,
    # or a super-admin viewing him, so any player can be reviewed live.
    from services import player_coach_file as pcf
    payload["coach_pages"] = pcf.is_enabled_for_request(request, user.user_id)
    payload["learn_page"] = pcf.learn_open_for_request(request, user.user_id)
    return payload


@router.post("/logout")
async def logout(request: Request, response: Response):
    """Logout and clear session"""
    global db
    
    session_token = request.cookies.get("session_token")
    session_query = {"session_token": session_token} if session_token else None
    if not session_query:
        auth_header = request.headers.get("Authorization", "")
        if auth_header.startswith("Bearer "):
            mobile_token = auth_header.split(" ", 1)[1].strip()
            if mobile_token:
                session_query = {"session_token": mobile_token, "is_mobile": True}
    if session_query:
        await db.user_sessions.delete_many(session_query)
    
    response.delete_cookie(key="session_token", path="/")
    return {"message": "Logged out successfully"}


@router.post("/logout-all")
async def logout_all(response: Response, user: User = Depends(get_current_user)):
    """Sign this account out everywhere, here included. For a lost or shared
    device: an account that signs in with Google has no password to change."""
    await db.user_sessions.delete_many({"user_id": user.user_id})
    response.delete_cookie(key="session_token", path="/")
    return {"ok": True}


@router.post("/reset-game-history")
async def reset_game_history(user: User = Depends(get_current_user)):
    """
    Reset all game history for the current user.
    This clears games, analyses, and resets the player profile stats.
    
    WARNING: This action is irreversible!
    """
    global db
    
    user_id = user.user_id
    logger.warning(f"🗑️ RESET GAME HISTORY requested for user: {user_id}")
    
    # Delete all games for this user
    games_deleted = await db.games.delete_many({"user_id": user_id})
    
    # Delete all game analyses
    analyses_deleted = await db.game_analyses.delete_many({"user_id": user_id})
    
    # Reset player profile stats (but keep the profile)
    await db.player_profiles.update_one(
        {"user_id": user_id},
        {"$set": {
            "games_analyzed_count": 0,
            "total_blunders": 0,
            "total_mistakes": 0,
            "total_best_moves": 0,
            "average_accuracy": 0,
            "top_weaknesses": [],
            "strengths": [],
            "habits": [],
            "recent_games": [],
            "estimated_elo": 1200,  # Reset to default
            "estimated_level": "casual"
        }}
    )
    
    # Delete chess understanding cache
    await db.chess_understanding.delete_many({"user_id": user_id})
    
    # Delete training progress
    await db.training_progress.delete_many({"user_id": user_id})
    
    logger.info(f"✅ Reset complete for {user_id}: {games_deleted.deleted_count} games, {analyses_deleted.deleted_count} analyses")
    
    return {
        "message": "Game history reset successfully",
        "games_deleted": games_deleted.deleted_count,
        "analyses_deleted": analyses_deleted.deleted_count
    }


# The app hands us a token it got from Google, and any site that offers "Sign in
# with Google" holds the same kind of token for the people who use it. So a
# token counts only if Google gave it to us. Only the Expo app (Chesss-Guru)
# signs in this way; the website and the Capacitor app never hand us a token.
OUR_GOOGLE_CLIENTS = (
    # Android: the project in Chesss-Guru/google-services.json. Each signing key
    # has its own client there, and only the project's owner can add one.
    "889695197064-",
    # iOS, from Chesss-Guru/src/context/GoogleAuthContext.js.
    "661715330732-krp7j6t365f81un5thpfml8iauen10bo.apps.googleusercontent.com",
)


def _is_our_google_client(client_id: str) -> bool:
    # GOOGLE_APP_CLIENT_IDS lets one be added without a release.
    extra = [c.strip() for c in os.environ.get("GOOGLE_APP_CLIENT_IDS", "").split(",") if c.strip()]
    ours = [*OUR_GOOGLE_CLIENTS, *extra]
    website = os.environ.get("GOOGLE_CLIENT_ID", "").strip()
    return bool(client_id) and (client_id == website or any(
        client_id.startswith(c) if c.endswith("-") else client_id == c for c in ours))


async def _refuse_another_apps_token(client_http, access_token: str) -> None:
    """Ask Google who this token was given to. Anyone but us is refused."""
    # In the body, not the address: httpx writes every address to the log.
    resp = await client_http.post("https://oauth2.googleapis.com/tokeninfo", data={"access_token": access_token})
    if resp.status_code != 200:
        raise HTTPException(status_code=401, detail="Invalid Google access token")
    given_to = str(resp.json().get("aud") or "")
    if not _is_our_google_client(given_to):
        # Says which app, so a real student refused by mistake can be found.
        logger.warning("app sign-in refused, the Google token belongs to another app: %s", given_to or "unknown")
        raise HTTPException(status_code=401, detail="Invalid Google access token")


@router.post("/google/mobile")
async def mobile_google_auth(request: MobileAuthRequest, background_tasks: BackgroundTasks = None):
    """
    Authenticate mobile users with Google access token.
    Fetches user info from Google and creates/updates user.
    """
    global db
    
    # Validate access token is not empty
    if not request.access_token or not request.access_token.strip():
        raise HTTPException(status_code=401, detail="Access token is required")
    
    try:
        async with httpx.AsyncClient() as client_http:
            await _refuse_another_apps_token(client_http, request.access_token.strip())
            resp = await client_http.get(
                "https://www.googleapis.com/oauth2/v2/userinfo",
                headers={"Authorization": f"Bearer {request.access_token}"}
            )
            
            if resp.status_code != 200:
                raise HTTPException(status_code=401, detail="Invalid Google access token")
            
            google_data = resp.json()
        
        _google_has_checked(google_data)
        email = google_data.get("email")
        name = google_data.get("name", email.split("@")[0])
        picture = google_data.get("picture")
        
        if not email:
            raise HTTPException(status_code=400, detail="Email not provided by Google")
        
        user_id = f"user_{uuid.uuid4().hex[:12]}"
        session_token = f"mobile_session_{uuid.uuid4().hex}"
        
        existing_user = await db.users.find_one({"email": email}, {"_id": 0})
        
        if existing_user:
            user_id = existing_user["user_id"]
            await _owner_came_in_with_google(existing_user, background_tasks)
            await db.users.update_one(
                {"user_id": user_id},
                {"$set": {
                    "name": name,
                    "picture": picture,
                    "last_login": datetime.now(timezone.utc).isoformat()
                }}
            )
        else:
            # INVITE-ONLY (2026-09-19). Creation is gated; authentication is
            # not. existing_user above matched on email, so every current user
            # still signs in -- only a brand-new email reaches this branch.
            # docs/invite_only_signup_scope.md
            if not await signup_allowed(db, email):
                logger.info(f"[INVITE-ONLY] blocked new mobile signup for {email}")
                raise HTTPException(
                    status_code=403,
                    detail="ChessGuru is invite-only right now. Request an invite at chessguru.ai.",
                )
            user_doc = {
                "user_id": user_id,
                "email": email,
                "email_proven_at": datetime.now(timezone.utc).isoformat(),
                "name": name,
                "picture": picture,
                "created_at": datetime.now(timezone.utc).isoformat(),
                "chess_com_username": None,
                "lichess_username": None
            }
            await db.users.insert_one(user_doc)
        
        await _drop_expired_sessions(user_id)
        
        session_doc = {
            "user_id": user_id,
            "session_token": session_token,
            "expires_at": (datetime.now(timezone.utc) + timedelta(days=30)).isoformat(),
            "created_at": datetime.now(timezone.utc).isoformat(),
            "is_mobile": True
        }
        await db.user_sessions.insert_one(session_doc)
        
        # The app keeps this on the phone, so never the password's hash.
        user_doc = await db.users.find_one({"user_id": user_id}, {"_id": 0, "password_hash": 0})
        
        return {
            "user": user_doc,
            "session_token": session_token
        }
        
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Mobile auth error: {e}")
        raise HTTPException(status_code=500, detail="Authentication failed")


@router.post("/demo-login")
async def demo_login(request: DemoLoginRequest):
    """
    Demo login for testing the mobile app without Google OAuth.
    Creates or logs in a user with the provided email.
    """
    global db

    if not DEV_MODE:
        raise HTTPException(status_code=403, detail="Demo login only available in DEV_MODE")
    
    email = request.email.strip().lower()
    
    if not email or "@" not in email:
        raise HTTPException(status_code=400, detail="Valid email required")
    
    # A demo identity must never alias a real account, even when a tester enters
    # the email address of an existing user. The stable hash also prevents the
    # analytics-safe user_id field from containing an email address.
    user_id = f"demo_{hashlib.sha256(email.encode('utf-8')).hexdigest()[:16]}"
    session_token = f"demo_session_{uuid.uuid4().hex}"
    name = email.split("@")[0].title()
    
    existing_user = await db.users.find_one({"user_id": user_id}, {"_id": 0})
    
    if existing_user:
        user_id = existing_user["user_id"]
        await db.users.update_one(
            {"user_id": user_id},
            {"$set": {"last_login": datetime.now(timezone.utc).isoformat()}}
        )
    else:
        user_doc = {
            "user_id": user_id,
            "email": email,
            "name": name,
            "picture": None,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "chess_com_username": None,
            "lichess_username": None,
            "is_demo": True
        }
        await db.users.insert_one(user_doc)
    
    await _drop_expired_sessions(user_id)
    
    session_doc = {
        "user_id": user_id,
        "session_token": session_token,
        "expires_at": (datetime.now(timezone.utc) + timedelta(days=SESSION_EXPIRY_DAYS)).isoformat(),
        "created_at": datetime.now(timezone.utc).isoformat(),
        "is_demo": True,
        "is_mobile": True,
    }
    await db.user_sessions.insert_one(session_doc)
    
    user_doc = await db.users.find_one({"user_id": user_id}, {"_id": 0})
    
    logger.info(f"Demo login: {email}")
    
    return {
        "user": user_doc,
        "session_token": session_token
    }
