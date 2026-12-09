"""Real rating curves since a player joined, for the public page.

Mohit pointed twice at Chessiro's "Since they joined" strip -- a row of real
players with a rating sparkline from the day they joined to now -- and said
we never built it. This is the data behind ours.

WHAT IS TRUE HERE, AND WHAT IS NOT. Measured on production 2026-11-27:

  139 users
   76  have no games at all since the day they signed up
    7  have fewer than ten
   55  are usable

  of those 55:  32 went up,  2 flat,  21 went DOWN

So a strip of winners is a real but SELECTED view: 38% of the players with
enough games to measure lost rating over the same period. The module
therefore always returns the full counts next to the curves, and the page
is expected to print them. A proof strip that cannot be checked against its
own denominator is an advertisement, not proof.

AND IT IS NOT A CLAIM ABOUT US. On 2026-11-26 one user's rating rose 337
points across 754 analysed games while their mistake rates barely moved
(memory: rating_rose_causes_flat). Most of these 139 accounts predate the
coaching features entirely. "Since they joined" is a true statement about
when the clock started, not about what moved the needle, and nothing here
may be worded as "because of ChessGuru".

ANONYMOUS BY DEFAULT. The reference shows handles and avatars. A chess.com
or Lichess handle is public, but publishing it NEXT TO our product name
states that this person uses ChessGuru, which they never agreed to. No
consent field exists on the user document -- I looked. So this returns no
handle, no avatar and no user id, and turning that on is Mohit's decision
to make with a consent flow behind it, not a default.

ONE RATING, NOT SEVERAL (2026-12-09). Until today a curve ran through every
game a player had, so the top card on the public page read "800 to 2015,
+1215". 800 is the number Chess.com hands a new account before it knows
anything, and the very next game on that curve was 1939. Two faults, both
of which print a gain nobody made:

  - A Chess.com blitz rating and a Lichess classical rating are different
    scales. Joining them end to end measures the move between sites. So a
    journey is now one pool: one site, one time control, one username. We
    take the pool with the MOST GAMES, never the one with the biggest gain.
  - A starting rating the site assigned is not a rating the player earned.
    A player whose pool starts on one is left out altogether and counted
    under `placeholder_start`.
"""

import time
from collections import defaultdict
from typing import Any, Dict, List, Optional, Tuple

from services.game_context_enricher import classify_time_control
from services.rating_resolver import _normalized_platform

# A curve needs enough games to be a curve rather than two points.
MIN_GAMES = 10
# How many points to draw. Any more is noise at sparkline size.
CURVE_POINTS = 24
# The strip shows this many. The counts beside it still describe all of them.
STRIP_SIZE = 8
# Recomputed at most this often: it is the same answer for every visitor and
# it reads every game of every user.
CACHE_SECONDS = 3600

# What each site writes down for an account it knows nothing about: the four
# levels Chess.com offers at sign-up, and Lichess's single figure. Somebody
# can stand at exactly 1200 honestly, and loses their place here for it. On
# a public claim that is the right way round to be wrong.
PLACEHOLDER_RATINGS = {
    "chess.com": {400, 800, 1200, 1600},
    "lichess": {1500},
}
# The rating Chess.com hands us is the one AFTER the game, so a new account
# is often already off its placeholder by the first game we hold. What still
# gives it away is the size of the steps: a settled rating moves by about ten
# a game, a rating the site is still guessing moves by a hundred.
SETTLING_GAMES = 10
SETTLED_STEP = 60

_cache: Dict[str, Any] = {"at": 0.0, "value": None}


def _parse(value: Any):
    """users.created_at is an ISO string; games.played_at_utc is a naive
    datetime. Comparing the two without this returned zero of everything,
    which looks exactly like a real finding and was a bug."""
    from datetime import datetime

    if value is None:
        return None
    if isinstance(value, str):
        try:
            value = datetime.fromisoformat(value)
        except ValueError:
            return None
    return value.replace(tzinfo=None) if getattr(value, "tzinfo", None) else value


def _curve(ratings: List[int], points: int = CURVE_POINTS) -> List[int]:
    """Evenly sampled, first and last always kept."""
    if len(ratings) <= points:
        return ratings
    step = (len(ratings) - 1) / (points - 1)
    return [ratings[round(i * step)] for i in range(points)]


def _pool(game: Dict[str, Any]) -> Optional[Tuple[str, str, str]]:
    """(site, time control, username) -- the one scale this rating is on.

    None when we cannot say which scale that is, because then the number
    cannot honestly be compared with any other.
    """
    site = _normalized_platform(game.get("platform"))
    if site not in PLACEHOLDER_RATINGS:
        return None
    speed = classify_time_control(
        game.get("time_control") or game.get("time_control_category")
    )
    if speed is None:
        return None
    if speed == "correspondence":
        speed = "daily"
    return site, speed, str(game.get("username") or "").strip().lower()


def _main_pool(games: List[Dict[str, Any]]) -> Tuple[Optional[str], Optional[str], List[int]]:
    """The pool this player has played most, as (site, speed, ratings)."""
    pools: Dict[Tuple[str, str, str], List[int]] = defaultdict(list)
    for game in games:
        key = _pool(game)
        rating = int(game["user_rating"])
        if key and rating > 0:
            pools[key].append(rating)
    if not pools:
        return None, None, []
    (site, speed, _), ratings = max(pools.items(), key=lambda kv: len(kv[1]))
    return site, speed, ratings


def _starts_on_a_placeholder(site: str, ratings: List[int]) -> bool:
    """Did this curve start before the site knew how strong the player was?"""
    if ratings[0] in PLACEHOLDER_RATINGS[site]:
        return True
    opening = ratings[:SETTLING_GAMES]
    return any(abs(b - a) > SETTLED_STEP for a, b in zip(opening, opening[1:]))


async def build_rating_journeys(db) -> Dict[str, Any]:
    """Every user's rating, in their main pool, from signup to now."""
    rows: List[Dict[str, Any]] = []
    no_games = 0
    too_few = 0
    placeholder_start = 0

    async for user in db.users.find({}, {"_id": 0, "user_id": 1, "created_at": 1}):
        joined = _parse(user.get("created_at"))
        if not joined:
            continue
        games = await (
            db.games.find(
                {
                    "user_id": user["user_id"],
                    "user_rating": {"$exists": True, "$ne": None},
                    "played_at_utc": {"$gte": joined},
                },
                {
                    "_id": 0,
                    "user_rating": 1,
                    "platform": 1,
                    "time_control": 1,
                    "time_control_category": 1,
                    "username": 1,
                },
            )
            .sort("played_at_utc", 1)
            .to_list(5000)
        )
        if not games:
            no_games += 1
            continue
        site, speed, ratings = _main_pool(games)
        if len(ratings) < MIN_GAMES:
            too_few += 1
            continue
        if _starts_on_a_placeholder(site, ratings):
            placeholder_start += 1
            continue
        rows.append(
            {
                "site": site,
                "speed": speed,
                "games": len(ratings),
                "start": ratings[0],
                "end": ratings[-1],
                "delta": ratings[-1] - ratings[0],
                "curve": _curve(ratings),
            }
        )

    up = sum(1 for r in rows if r["delta"] > 0)
    down = sum(1 for r in rows if r["delta"] < 0)
    flat = len(rows) - up - down

    rows.sort(key=lambda r: -r["delta"])

    return {
        "schema_version": CACHE_ID,
        # No handle, no avatar, no user id. See the note at the top.
        "journeys": [r for r in rows if r["delta"] > 0][:STRIP_SIZE],
        # Always returned, so the page can state the denominator beside the
        # curves rather than showing winners alone.
        "counts": {
            "measurable": len(rows),
            "up": up,
            "flat": flat,
            "down": down,
            "no_games_since_joining": no_games,
            "too_few_games": too_few,
            "placeholder_start": placeholder_start,
        },
    }


CACHE_COLLECTION = "public_cache"
# v2: one pool per player and no placeholder starts. The stored v1 value holds
# the +1215, and a stale value is served before it is replaced.
CACHE_ID = "rating_journeys.v2"

_refreshing = False


async def _refresh(db) -> Dict[str, Any]:
    """Recompute and store. Also updates the in-process copy."""
    global _refreshing
    _refreshing = True
    try:
        value = await build_rating_journeys(db)
        await db[CACHE_COLLECTION].update_one(
            {"_id": CACHE_ID},
            {"$set": {"value": value, "at": time.time()}},
            upsert=True,
        )
        _cache["at"] = time.time()
        _cache["value"] = value
        return value
    finally:
        _refreshing = False


async def cached_rating_journeys(db, now: Optional[float] = None) -> Dict[str, Any]:
    """Never blocks a visitor on the full computation.

    It reads every game of every user, which measured 14,795ms over the ssh
    tunnel -- fine as an hourly job, unacceptable on a page load, and this
    is a PUBLIC page where the visitor has no reason to wait for us. So:
    serve whatever is stored, even if stale, and kick the recomputation off
    behind the response. The very first call after the collection is empty
    returns an empty strip rather than holding the request open; the page
    simply does not draw the strip that once.

    Persisted in Mongo rather than only in memory so a deploy does not send
    the next visitor back to the empty case.
    """
    import asyncio

    stamp = time.time() if now is None else now

    if _cache["value"] is not None and stamp - _cache["at"] < CACHE_SECONDS:
        return _cache["value"]

    stored = await db[CACHE_COLLECTION].find_one({"_id": CACHE_ID}, {"_id": 0})
    if stored and stored.get("value"):
        _cache["at"] = stored.get("at", 0.0)
        _cache["value"] = stored["value"]
        if stamp - _cache["at"] >= CACHE_SECONDS and not _refreshing:
            asyncio.create_task(_refresh(db))
        return _cache["value"]

    if not _refreshing:
        asyncio.create_task(_refresh(db))
    return {
        "schema_version": CACHE_ID,
        "journeys": [],
        "counts": None,
        "warming": True,
    }
