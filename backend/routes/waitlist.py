"""Invite-only waitlist.

Public: anyone can ask for an invite from the landing page.
Admin:  Mohit reviews requests and invites with one click, which is the only
        thing needed — signup_gate treats an "invited" row as the allowlist,
        so the person just signs in with Google and the account is created on
        first login. No passwords, no invite codes.

See docs/invite_only_signup_scope.md.
"""
import logging
import re
from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from routes.admin import require_super_admin
from routes.auth import User
from services.request_limits import RequestLimit, caller_address
from services.signup_gate import (
    STATUS_INVITED,
    WAITLIST_COLLECTION,
    normalise_email,
    record_request,
    signups_open,
)

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Waitlist"])

db = None

# The longest address the mail rules allow.
MAX_EMAIL = 320
_EMAIL = re.compile(r"[^@\s]+@[^@\s.]+(\.[^@\s.]+)+")

# A class of thirty behind one school address can each ask twice in ten
# minutes before anyone is told to wait.
WAITLIST_LIMIT = RequestLimit(limit=60, window_seconds=600)
TOO_MANY = "Too many requests from here just now. Please wait ten minutes and try again."


def set_db(database):
    global db
    db = database


class InviteRequest(BaseModel):
    email: str
    name: str = ""
    note: str = ""
    source: str = "landing"


class InviteDecision(BaseModel):
    email: str


@router.get("/signup-status")
async def signup_status():
    """Lets the frontend render the right call-to-action without guessing."""
    return {"signups_open": signups_open()}


@router.get("/rating-journeys")
async def rating_journeys():
    """Public. Real rating curves since players joined, for the pricing page.

    Anonymous by construction and always returned WITH its denominator:
    of the 55 players with enough games to measure, 21 went down. A strip
    of winners without that number beside it is an advertisement, not
    proof. services/rating_journeys.py says the rest.
    """
    from services.rating_journeys import cached_rating_journeys

    return await cached_rating_journeys(db)


@router.post("/waitlist")
async def request_invite(req: InviteRequest, request: Request):
    """Public. Asking twice is fine and never changes the first request."""
    if not WAITLIST_LIMIT.allow(caller_address(request)):
        raise HTTPException(status_code=429, detail=TOO_MANY)

    email = normalise_email(req.email)
    if len(email) > MAX_EMAIL or not _EMAIL.fullmatch(email):
        raise HTTPException(status_code=400, detail="Please enter a valid email address")
    if len(req.note or "") > 2000 or len(req.name or "") > 200:
        raise HTTPException(status_code=400, detail="That is longer than we can store")

    await record_request(
        db,
        email=email,
        name=(req.name or "").strip(),
        note=(req.note or "").strip(),
        source=(req.source or "landing").strip()[:60],
    )
    # Never reveal whether this email is already on the list, invited, or a
    # user: the public form answers the same way for everyone.
    return {
        "ok": True,
        "message": "Thanks — you are on the list. We will be in touch.",
    }


@router.get("/admin/waitlist")
async def list_waitlist(
    status: Optional[str] = None,
    limit: int = 200,
    user: User = Depends(require_super_admin),
):
    """Every request, newest first."""
    query = {}
    if status:
        query["status"] = status
    rows: List[dict] = await (
        db[WAITLIST_COLLECTION]
        .find(query, {"_id": 0})
        .sort("created_at", -1)
        .to_list(max(1, min(limit, 1000)))
    )
    pending = await db[WAITLIST_COLLECTION].count_documents({"status": "pending"})
    invited = await db[WAITLIST_COLLECTION].count_documents({"status": STATUS_INVITED})
    return {"rows": rows, "counts": {"pending": pending, "invited": invited},
            "signups_open": signups_open()}


@router.post("/admin/waitlist/invite")
async def invite_from_waitlist(
    req: InviteDecision,
    user: User = Depends(require_super_admin),
):
    """One click. Marking the row invited IS the allowlist entry."""
    from datetime import datetime, timezone

    email = normalise_email(req.email)
    row = await db[WAITLIST_COLLECTION].find_one({"email": email}, {"_id": 0})
    if not row:
        raise HTTPException(status_code=404, detail="No waitlist request for that email")
    await db[WAITLIST_COLLECTION].update_one(
        {"email": email},
        {"$set": {
            "status": STATUS_INVITED,
            "invited_at": datetime.now(timezone.utc).isoformat(),
            "invited_by": getattr(user, "email", None),
        }},
    )
    logger.info(f"[INVITE-ONLY] invited {email} (by {getattr(user, 'email', None)})")
    return {"ok": True, "email": email, "status": STATUS_INVITED}


@router.post("/admin/waitlist/uninvite")
async def uninvite(req: InviteDecision, user: User = Depends(require_super_admin)):
    """Undo — an invite sent by mistake should be revocable before they sign in."""
    email = normalise_email(req.email)
    res = await db[WAITLIST_COLLECTION].update_one(
        {"email": email}, {"$set": {"status": "pending", "invited_at": None}}
    )
    if not res.matched_count:
        raise HTTPException(status_code=404, detail="No waitlist request for that email")
    return {"ok": True, "email": email, "status": "pending"}
