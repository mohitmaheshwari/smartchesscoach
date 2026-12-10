"""Does this Chess.com or Lichess account actually exist?

Why this exists
---------------
A student signed up on 2026-12-09 at 18:30 IST, pressed "connect games" eleven
seconds later, and the site stored `chess_com_username = "p"` and
`lichess_username = "u"` -- one character each. No game could ever import, and
every coaching surface is downstream of having games, so that account reached
nothing. Nobody told the student.

Two separate holes let it through:

`POST /settings/link-account` (routes/settings.py), which is the one the
website actually calls, has a comment reading "Validate and fetch games" and
then validates nothing: it fetches, ignores the result, and saves the name
whatever came back.

`POST /journey/link-account` (routes/journey.py) does have a block commented
"Validate account exists", and it cannot fire:

    if not games and games != []:

`fetch_recent_chesscom_games` returns `[]` for a name that does not exist --
every monthly archive URL 404s and the loop continues -- so `not games` is
True, `games != []` is False, and the error is never raised. It only triggers
when the fetch returns None, i.e. on an exception. Lichess was not checked at
all on that path.

Why the archives endpoint cannot answer this
--------------------------------------------
A 404 from `/games/{year}/{month}` means "this player has no archive for that
month", not "there is no such player". So an empty result cannot tell a typo
from a real newcomer who has not played recently -- and refusing the newcomer
would be worse than the bug. Existence has to come from the profile endpoint,
which answers about the account itself and does not care whether they have
ever played.

Three answers, not two
----------------------
"Not found" and "I could not ask" are different facts and the student is owed
different sentences. A typo must be refused; an outage must not cost them
their name. So this returns one of EXISTS / NOT_FOUND / UNAVAILABLE, and
anything that is not a clean 404 is UNAVAILABLE -- a timeout, a 5xx, a rate
limit, a DNS failure. Guessing NOT_FOUND on an outage would tell a student
their own username is wrong.
"""
from __future__ import annotations

import logging
from typing import Optional, Tuple

import httpx

logger = logging.getLogger(__name__)

EXISTS = "exists"
NOT_FOUND = "not_found"
UNAVAILABLE = "unavailable"

CHESSCOM = "chess.com"
LICHESS = "lichess"

#: Where each platform's link state is kept on the user document, used by the
#: sync to stop retrying a name the platform says does not exist. A plain field
#: per platform rather than one sub-document keyed by platform name, because
#: "chess.com" holds a dot and is awkward as a Mongo field path.
LINK_STATE_FIELD = {
    CHESSCOM: "chesscom_link_state",
    LICHESS: "lichess_link_state",
}

# Short on purpose. A student is watching this run before anything else can
# happen, and the fallback on a slow platform is UNAVAILABLE, which keeps their
# name rather than losing it.
TIMEOUT_SECONDS = 8.0

# Chess.com asks automated clients to identify themselves. Deliberately a
# generic client name with no personal details in it.
_HEADERS = {"User-Agent": "ChessCoachAI/1.0"}


def profile_url(username: str, platform: str) -> Optional[str]:
    """The endpoint that answers about the ACCOUNT, not about its games."""
    name = (username or "").strip()
    if not name:
        return None
    if platform == CHESSCOM:
        return f"https://api.chess.com/pub/player/{name}"
    if platform == LICHESS:
        return f"https://lichess.org/api/user/{name}"
    return None


def platform_label(platform: str) -> str:
    return "Chess.com" if platform == CHESSCOM else "Lichess"


async def account_exists(username: str, platform: str,
                         client: Optional[httpx.AsyncClient] = None) -> str:
    """EXISTS, NOT_FOUND or UNAVAILABLE. Never raises.

    `client` is for tests, which must not reach the network.
    """
    url = profile_url(username, platform)
    if url is None:
        # An empty name or an unknown platform is not something to ask about.
        return NOT_FOUND
    try:
        if client is not None:
            response = await client.get(url, headers=_HEADERS)
        else:
            async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as owned:
                response = await owned.get(url, headers=_HEADERS)
    except Exception as exc:                                   # noqa: BLE001
        # A student must not be told their name is wrong because we could not
        # ask. Every transport failure lands here on purpose.
        logger.warning("could not check %s account on %s: %r",
                       "<name withheld>", platform, exc)
        return UNAVAILABLE

    status = getattr(response, "status_code", None)
    if status == 404:
        return NOT_FOUND
    if status == 200:
        # Lichess answers 200 with {"closed": true} for a closed account, and
        # those cannot be read either, so they count as not found rather than
        # as a working link the student will wait on for ever.
        if platform == LICHESS:
            try:
                body = response.json() or {}
            except Exception:                                  # noqa: BLE001
                return EXISTS
            if body.get("closed") is True or body.get("disabled") is True:
                return NOT_FOUND
        return EXISTS
    logger.warning("unexpected %s from %s while checking an account",
                   status, platform)
    return UNAVAILABLE


def messages(username: str, platform: str) -> Tuple[str, str]:
    """(refusal, kept-anyway) in the student's words. No numbers, no jargon."""
    label = platform_label(platform)
    return (
        f"We can't find that name on {label}. Please check the spelling and "
        f"try again.",
        f"{label} isn't answering right now. We've saved your name and we'll "
        f"try again shortly.",
    )
