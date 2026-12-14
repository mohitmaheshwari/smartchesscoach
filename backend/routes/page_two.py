"""Does this account see a page 2?

One address for every page-2 surface, so Home 2, Progress 2 and the rest
cannot drift into three different answers. The decision is the server's:
the frontend asks, it does not decide. A page-2 route must still check the
gate itself -- hiding a menu item is not a gate.
"""
import logging

from fastapi import APIRouter, Depends, HTTPException

from routes.auth import User, get_current_user
from services.page_two import page_two_on

logger = logging.getLogger(__name__)

router = APIRouter()

# Every page-2 surface, by the name the frontend knows it as. Add a line
# here when a surface is built; the gate itself stays one decision.
PAGE_TWO_SURFACES = ["home_2", "home_3", "play_2", "progress_2", "review_2", "my_coach",
                      "home_dashboard"]


@router.get("/page-two")
async def get_page_two(user: User = Depends(get_current_user)):
    """What this account may see. `{on: false, pages: []}` for everyone else,
    rather than an error: asking is not a mistake."""
    on = page_two_on(user)
    return {"on": on, "pages": PAGE_TWO_SURFACES if on else []}


async def require_page_two(user: User = Depends(get_current_user)) -> User:
    """Dependency for a page-2 endpoint. 404, not 403: an account that is not
    in the gate should not learn that the page exists."""
    if not page_two_on(user):
        raise HTTPException(status_code=404, detail="Not found")
    return user
