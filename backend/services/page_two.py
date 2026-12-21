"""Who can see a page 2.

Mohit, 10 Dec 2026 (through the coordinator): the new Home goes on the live
site as a second page, for Mohit's own account only, and nothing already
there may change. Three sessions need the same answer to "is page 2 on for
this person", so it is decided here, on the server, once.

Why email and not a user id: the id in our scripts for this account is
`user_8b599930d7ef` (backend/scripts/backfill_pattern_decay.py:23,
phase1_gap_audit.py:22, send_mohit_reengagement.py:2), but those are notes
in scripts, not the live database, and this session cannot read prod to
confirm it. The email on the authenticated account comes from the account
itself, so it needs no such confirmation, and it is what the existing owner
gate in routes/admin.py already keys on.

Why not `require_admin`: that is two accounts, and this is meant to be one.

PAGE_TWO_EMAILS overrides the default, comma separated, so another account
can be let in or taken out without a deploy.

coach-test@chessguru.ai is the test login, added 14 Dec 2026 so a tester
can use the page-2 pages.
"""
import os
from typing import Optional

DEFAULT_PAGE_TWO_EMAILS = "bhutramohit@gmail.com,coach-test@chessguru.ai"


def page_two_emails() -> set:
    raw = os.environ.get("PAGE_TWO_EMAILS", DEFAULT_PAGE_TWO_EMAILS)
    return {part.strip().lower() for part in raw.split(",") if part.strip()}


def page_two_on_for_email(email: Optional[str]) -> bool:
    """`all` in PAGE_TWO_EMAILS means every signed-in account, read by the
    same helper as the role rollouts (focus_bridge._role_matches,
    caece677a), so "everyone" is spelled the same way on every gate. The
    default list is unchanged, so this on its own opens nothing (Mohit,
    17 Dec: the page-2 gate itself stays shut for now)."""
    from services.focus_bridge import _role_matches

    return _role_matches(email, page_two_emails())


def page_two_on(user) -> bool:
    """True when this account may see page 2. Never raises: a caller that
    only wants to hide a menu item should not have to catch anything."""
    return page_two_on_for_email(getattr(user, "email", None))


def play_two_for_all() -> bool:
    """Play with Coach 2 for every signed-in account, without opening the
    other page-2 surfaces. Its own switch, off unless PLAY_WITH_COACH_2_FOR_ALL
    is set (Mohit, 21 Dec 2026, through the coordinator): putting "all" in
    PAGE_TWO_EMAILS would open Home 2, Home 3, My Coach, Progress 2 and the
    second review too. Turning it off again brings the old page back, with
    no build."""
    raw = os.environ.get("PLAY_WITH_COACH_2_FOR_ALL", "0")
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def play_two_on(user) -> bool:
    """True when this account opens Play with Coach 2. Never raises."""
    return play_two_for_all() or page_two_on(user)
