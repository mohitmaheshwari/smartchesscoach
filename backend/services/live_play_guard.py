"""Nothing engine-derived may be served while the user is in a live Lichess game.

Why this exists
---------------
`docs/play_through_lichess_scope.md` lets a player play a real Lichess opponent
on our board. Lichess permits that explicitly -- *"Play on Lichess with physical
boards and third-party clients"* -- on one condition: *"Engine assistance, or any
kind of outside help, is forbidden."*

The penalty does not land on us. `BoardReport.scala` matches the referer host
against a server-side regex of "referer domains that use engine"; a match
publishes `BoardApiMark`, which `ModApi.autoEngine` turns into
`userRepo.setEngine` -- a full engine mark on **the player's** account, their
reports auto-processed as cheating, their opponents' ratings refunded, and our
domain written into their mod note. It is checked once per game at a
pseudo-random ply and lands after a delay that is longest for the weakest
players (up to ~24h under 1800), so it cannot be found by testing.

So this is not a feature flag. A flag that flips the wrong way does not break a
page; it brands real people as cheats.

Why one layer above every route
-------------------------------
A static scan of `routes/` found **163 endpoints** where a client-supplied
position can reach the engine, across 25 files -- including `POST /api/best-moves`,
which returns best moves for an arbitrary FEN, and `POST /api/coach/line/move`,
which plays any line at depth 16. Guarding 163 call sites by hand would rot: one
would be missed, and new endpoints land weekly. So this denies **everything**
except a small, hand-reviewed allowlist, and a new endpoint is covered the day it
is written, by doing nothing at all.

Why it costs nothing when nobody is playing
-------------------------------------------
A middleware that queried Mongo on every request would tax the whole product to
protect a handful of games. Instead `_LIVE_PLAYERS` holds the user_ids currently
in a live Lichess game, in process. When it is empty -- nearly always -- the
middleware returns immediately, having done no I/O and resolved no session.

In-process state is sound here because the backend runs exactly one uvicorn
worker (`docker/supervisord.conf:15` and `Dockerfile.backend:56`, neither passing
`--workers`). If that ever changes to multiple workers, this set stops being
coherent and the guard must move to a shared store. `register_live_game` writes a
durable `lichess_live_play` row for exactly that reason, and
`load_live_players_from_db` rebuilds the set on startup so a deploy mid-game does
not silently unguard a player.

The state is keyed on the game, never on a flag: a row exists only between the
game starting and the game ending.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional, Set

logger = logging.getLogger(__name__)

COLLECTION = "lichess_live_play"

# A row says a game is running. Nothing in this process can end one it did not
# start: the streams that call release_live_game live in memory
# (lichess_board_play._GAMES), so a restart leaves the row with no way out and
# the player blocked for good. Measured 21 Dec: one row, a game aborted after
# three seconds, the account blocked for twelve hours and the owner unable to
# sign in. So the row is checked, not believed.
LICHESS = "https://lichess.org"
# Lichess's own word for a game that is over. Anything else keeps the guard on.
LICHESS_OVER = frozenset({
    "mate", "resign", "stalemate", "timeout", "draw", "outoftime", "cheat",
    "noStart", "unknownFinish", "variantEnd", "aborted"})
# How often one user's game may be checked against Lichess. The guard runs in
# front of every request, so this is a ceiling on the traffic we make, not a
# polling interval.
RECHECK_SECONDS = 60.0
# No Board-API game outlasts this. The clock is at most three hours a side
# plus increment, so a day is far past any real game and still catches a row
# whose game we can never reach.
HARD_LIMIT = timedelta(hours=24)
# user_id -> when we last asked Lichess about their game.
_LAST_CHECK: Dict[str, float] = {}

# Exactly what playing a game needs, and not one path more. Every entry here is
# reachable while a live Lichess game is in progress, so each one is reviewed by
# hand and must carry no engine-derived content: no evaluation, no best move, no
# coaching text, no opening name, no "are you sure?". The board, the clock, the
# opponent's move, and the controls to resign or offer a draw. Nothing else.
#
# `/api/auth/me` is here because without it the client cannot tell who is logged
# in and the page cannot render at all. It returns profile fields only.
PLAY_ALLOWLIST: frozenset[str] = frozenset(
    {
        "/api/coach/play/live/start",       # open a seek or accept a challenge
        "/api/coach/play/live/seek",        # create a public seek
        "/api/coach/play/live/seek/cancel",
        "/api/coach/play/live/state",       # board, clocks, opponent move
        # Says only that the board moved, never what moved. It is listed HERE
        # rather than with the no-chess paths on purpose: it is a path a
        # player reaches mid-game, so it belongs in the list that is capped
        # and read by hand, not in the one that cannot raise that cap.
        "/api/coach/play/live/events",      # one word: it moved, or it is over
        "/api/coach/play/live/move",        # relay our player's move to Lichess
        "/api/coach/play/live/resign",
        "/api/coach/play/live/draw",
        # Answering the opponent: they proposed a takeback, or they left the
        # board and Lichess now allows the win to be claimed. Both relay one
        # word to Lichess and return {"ok": true}. Neither reads the engine,
        # the position or anything a coach would say.
        "/api/coach/play/live/takeback",
        "/api/coach/play/live/claim-victory",
        "/api/coach/play/live/abort",
        "/api/coach/play/live/finish",      # the game ended; release the guard
        "/api/auth/me",                     # session identity; no game data
    }
)

# Who you are, not what you are playing. Signing in is not help in a game.
#
# Mohit sent a screenshot on 21 Dec of the sign-in form showing this guard's
# own refusal where the password error belongs: a browser still holding a
# mid-game player's session cookie sends it with the login POST, the guard
# resolves that user, and the person cannot sign in.
#
# These live apart from PLAY_ALLOWLIST on purpose. That list is capped and
# reviewed by hand because each entry is a path a PLAYER reaches mid-game and
# could carry engine output; these carry none by construction -- no board, no
# evaluation, no move, no coaching text -- and growing this list cannot
# quietly raise that cap.
# Paths that carry no chess at all -- not a board, not a move, not a name of
# an opening. /api/page-two answers with a list of PAGE names and whether this
# account sees them. Blocking it hid the Play with Coach 2 link from a player
# whose row was stale, which is how the stale row was found (21 Dec).
NO_CHESS_ALLOWLIST: frozenset[str] = frozenset({"/api/page-two"})

IDENTITY_ALLOWLIST: frozenset[str] = frozenset(
    {
        "/api/auth/login",
        "/api/auth/logout",
        "/api/auth/logout-all",
        "/api/auth/register",
        "/api/auth/session",
        "/api/auth/status",
        "/api/auth/dev-login",
        "/api/auth/demo-login",
        "/api/auth/google/login",
        "/api/auth/google/callback",
        "/api/auth/google/mobile",
        # A person locked out of their account is not being coached.
        "/api/auth/forgot-password",
        "/api/auth/reset-password",
        "/api/auth/change-password",
    }
)

# user_ids currently in a live Lichess game. Empty is the fast path.
_LIVE_PLAYERS: Set[str] = set()

# True when the set cannot be trusted: the startup load of the durable rows
# failed, so a player who was mid-game across the restart may be missing from
# `_LIVE_PLAYERS`. While unknown there is no fast path; every engine path asks
# the durable row for its caller, and any doubt refuses. The guard fails CLOSED.
_STATE_UNKNOWN: bool = False


def state_unknown() -> bool:
    return _STATE_UNKNOWN


def _mark_state_unknown(reason: str) -> None:
    global _STATE_UNKNOWN
    if not _STATE_UNKNOWN:
        logger.error(
            "live play guard: state UNKNOWN (%s); checking every engine request "
            "against the durable rows until a load succeeds",
            reason,
        )
    _STATE_UNKNOWN = True


def _mark_state_known() -> None:
    global _STATE_UNKNOWN
    _STATE_UNKNOWN = False


def _normalise(path: str) -> str:
    """Trailing slashes and duplicate slashes must not open a hole."""
    if not path:
        return "/"
    while "//" in path:
        path = path.replace("//", "/")
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")
    return path


def is_blocked_during_live_game(path: str) -> bool:
    """Would this path be refused *if* the caller has a live Lichess game?

    Deny by default. An endpoint invented next month is blocked because it is
    not in the allowlist, which is the only property that makes this safe over
    163 engine-reachable routes and 787 mounted paths.

    This answers a question about the PATH only. Whether the caller actually has
    a live game is `user_has_live_lichess_game`; the middleware combines them.
    """
    path = _normalise(path)
    return (path not in PLAY_ALLOWLIST
            and path not in IDENTITY_ALLOWLIST
            and path not in NO_CHESS_ALLOWLIST)


async def user_has_live_lichess_game(db: Any, user_id: Optional[str]) -> bool:
    """Is this user in a live Lichess Board-API game right now?

    Checks the in-process set first so the common answer costs nothing. Falls
    back to the durable row, which matters immediately after a restart and
    before `load_live_players_from_db` has run.
    """
    if not user_id:
        return False
    if db is None:
        # Nothing to check against: the set is all there is.
        return user_id in _LIVE_PLAYERS
    try:
        row = await db[COLLECTION].find_one(
            {"user_id": user_id, "status": "playing"},
            {"_id": 0, "lichess_game_id": 1, "started_at": 1},
        )
    except Exception as exc:  # a DB blip must not silently unguard a player
        logger.warning("live play guard: could not read %s: %s", COLLECTION, exc)
        if _STATE_UNKNOWN:
            # The set is not trusted, so "not in the set" proves nothing.
            return True
        return bool(_LIVE_PLAYERS and user_id in _LIVE_PLAYERS)
    if not row:
        # The row is the truth, not the set. A set entry outliving its row --
        # a release written straight to the database, a row loaded at startup
        # for a game that is long over -- used to keep the player blocked
        # until the next restart, because the set answered first.
        _LIVE_PLAYERS.discard(user_id)
        _LAST_CHECK.pop(user_id, None)
        return False
    _LIVE_PLAYERS.add(user_id)
    if await _row_is_stale(db, user_id, row):
        return False
    return True


def _started_at(row: Any) -> Optional[datetime]:
    try:
        when = datetime.fromisoformat(str(row.get("started_at") or ""))
    except ValueError:
        return None
    return when if when.tzinfo else when.replace(tzinfo=timezone.utc)


async def _row_is_stale(db: Any, user_id: str, row: Any) -> bool:
    """Is this "playing" row about a game that is already over?

    Two ways out, because one is not enough. Lichess is asked -- it is the
    only thing that KNOWS -- but it can be unreachable, and a row whose game
    we can never reach must still end. So a row older than HARD_LIMIT ends
    whatever Lichess says.
    """
    began = _started_at(row)
    if began is not None and datetime.now(timezone.utc) - began > HARD_LIMIT:
        logger.warning(
            "live play guard: %s's row is older than %s; releasing it",
            user_id, HARD_LIMIT)
        await release_live_game(db, user_id)
        return True

    game_id = str(row.get("lichess_game_id") or "")
    if not game_id:
        return False
    now = time.monotonic()
    if now - _LAST_CHECK.get(user_id, 0.0) < RECHECK_SECONDS:
        return False
    _LAST_CHECK[user_id] = now
    over = await _lichess_says_over(game_id)
    if over is not True:
        # Unreachable, or still being played: keep the guard on. Being wrong
        # the other way marks a real person as a cheat.
        return False
    logger.info("live play guard: lichess says %s is over; releasing %s",
                game_id, user_id)
    await release_live_game(db, user_id)
    return True


async def _lichess_says_over(game_id: str) -> Optional[bool]:
    """True over, False still running, None we could not find out."""
    try:
        import httpx

        async with httpx.AsyncClient(timeout=4.0) as client:
            answer = await client.get(
                f"{LICHESS}/game/export/{game_id}",
                params={"moves": "false", "clocks": "false", "evals": "false"},
                headers={"Accept": "application/json"},
            )
        if answer.status_code != 200:
            # Not even a 404 means over. An id we cannot read, a game we are
            # not allowed to see, Lichess having a bad minute -- none of them
            # is evidence that nobody is playing, and being wrong this way
            # marks a real person as a cheat. The time limit still ends a row
            # whose game we can never reach.
            return None
        status = str((answer.json() or {}).get("status") or "")
    except Exception as exc:                               # noqa: BLE001
        logger.info("live play guard: could not ask lichess about %s: %s",
                    game_id, exc)
        return None
    if not status:
        return None
    return status in LICHESS_OVER


def has_any_live_player() -> bool:
    """True when at least one user is mid-game. The middleware's fast path."""
    return bool(_LIVE_PLAYERS)


async def register_live_game(db: Any, user_id: str, lichess_game_id: str) -> None:
    """Called the moment a Lichess game starts for this user. Guard goes on."""
    from datetime import datetime, timezone

    _LIVE_PLAYERS.add(user_id)
    if db is None:
        return
    await db[COLLECTION].update_one(
        {"user_id": user_id},
        {
            "$set": {
                "user_id": user_id,
                "lichess_game_id": lichess_game_id,
                "status": "playing",
                "started_at": datetime.now(timezone.utc).isoformat(),
            }
        },
        upsert=True,
    )
    logger.info(
        "live play guard: ON for %s (lichess game %s)", user_id, lichess_game_id
    )


async def release_live_game(db: Any, user_id: str) -> None:
    """Called when the game ends. Guard comes off and the review may open."""
    from datetime import datetime, timezone

    _LIVE_PLAYERS.discard(user_id)
    if db is None:
        return
    await db[COLLECTION].update_one(
        {"user_id": user_id},
        {
            "$set": {
                "status": "finished",
                "finished_at": datetime.now(timezone.utc).isoformat(),
            }
        },
    )
    logger.info("live play guard: OFF for %s", user_id)


JUST_FINISHED_WITHIN = timedelta(hours=1)


async def just_finished_game(
    db: Any, user_id: str, *, within: timedelta = JUST_FINISHED_WITHIN
) -> Optional[str]:
    """The Lichess id of a game this user finished on OUR board, just now.

    None when there is no such game, when the row names a game still being
    played, or when it finished longer ago than `within`.

    This exists so the import can tell one game apart from every other game it
    stores: the one the student played here and is waiting on. The guard's own
    row already carries what is needed -- `register_live_game` writes
    `lichess_game_id` and `release_live_game` only `$set`s the status and the
    finish time, so the id survives the release -- which is why no new field or
    collection was added for this.

    The row is upserted on `user_id`, so it holds at most the student's most
    recent game. That bounds the whole thing by itself: one game per student,
    never a backlog.

    The `within` window is what stops an old finished row from promoting the
    same game when it is re-synced days later; the status check is what stops
    a game being promoted while it is still being played.
    """
    if db is None:
        return None
    try:
        row = await db[COLLECTION].find_one(
            {"user_id": user_id},
            {"_id": 0, "lichess_game_id": 1, "status": 1, "finished_at": 1},
        )
    except Exception as exc:                               # noqa: BLE001
        # A metric-grade read. It must never stop a sync from storing games.
        logger.info("live play guard: could not read the finished row: %s", exc)
        return None
    if not row or row.get("status") != "finished":
        return None
    game_id = str(row.get("lichess_game_id") or "").strip()
    if not game_id:
        return None
    try:
        finished = datetime.fromisoformat(str(row.get("finished_at")))
    except (TypeError, ValueError):
        # A row with no readable finish time is not evidence that it is fresh.
        return None
    if finished.tzinfo is None:
        finished = finished.replace(tzinfo=timezone.utc)
    if datetime.now(timezone.utc) - finished > within:
        return None
    return game_id


async def load_live_players_from_db(db: Any) -> int:
    """Rebuild the in-process set at startup.

    Without this, a deploy in the middle of somebody's game would drop the guard
    and the very next request could serve them an evaluation.
    """
    if db is None:
        _mark_state_unknown("no database at load time")
        return len(_LIVE_PLAYERS)
    try:
        async for row in db[COLLECTION].find({"status": "playing"}, {"user_id": 1}):
            if row.get("user_id"):
                _LIVE_PLAYERS.add(row["user_id"])
    except Exception as exc:
        logger.warning("live play guard: startup load failed: %s", exc)
        _mark_state_unknown(f"startup load failed: {exc}")
        return len(_LIVE_PLAYERS)
    _mark_state_known()
    if _LIVE_PLAYERS:
        logger.info(
            "live play guard: %d player(s) still mid-game after restart",
            len(_LIVE_PLAYERS),
        )
    return len(_LIVE_PLAYERS)


async def keep_loading_until_known(db_provider, interval_seconds: float = 15.0) -> None:
    """After a failed startup load, retry until the durable rows are read.

    `db_provider` is a callable returning the database, so a reconnect is
    picked up. Until a load succeeds the guard stays in the unknown state and
    fails closed, so retrying costs safety nothing; it only brings back the
    fast path for everyone else.
    """
    import asyncio

    while _STATE_UNKNOWN:
        await asyncio.sleep(interval_seconds)
        try:
            db = db_provider()
        except Exception:
            db = None
        await load_live_players_from_db(db)
    logger.info("live play guard: state known again; fast path restored")


# --------------------------------------------------------------- the middleware

_db_provider = None


def set_db_provider(provider) -> None:
    """server.py hands us a callable returning the motor database.

    A callable rather than the database itself because `server.db` is bound
    during startup, after this module is imported.
    """
    global _db_provider
    _db_provider = provider


def _db():
    try:
        return _db_provider() if _db_provider is not None else None
    except Exception:  # pragma: no cover - a provider must never break a request
        return None


def _session_token_from_scope(scope) -> Optional[str]:
    """The cookie, or a mobile bearer token. Same precedence as auth.py."""
    token = None
    for raw_name, raw_value in scope.get("headers") or []:
        name = raw_name.decode("latin-1").lower()
        if name == "cookie":
            for part in raw_value.decode("latin-1").split(";"):
                key, _, value = part.strip().partition("=")
                if key == "session_token" and value:
                    return value
        elif name == "authorization":
            value = raw_value.decode("latin-1")
            if value.startswith("Bearer "):
                token = value.split(" ", 1)[1].strip() or None
    return token


# Written for the player, not for us: they need to know this is deliberate and
# that nothing is lost, or it reads as a broken page.
_REFUSAL = (
    b'{"detail":"Your game is live, so the coach is quiet. Lichess forbids '
    b"outside help during a game, and ignoring that would get your own account "
    b'marked as an engine user. Finish the game and your review opens by '
    b'itself.","live_lichess_game":true,"open":"/play-with-coach-2",'
    b'"open_label":"Back to your game"}'
)


class LivePlayGuardMiddleware:
    """Refuses everything outside PLAY_ALLOWLIST while the caller is mid-game.

    Pure ASGI rather than BaseHTTPMiddleware: this sits in front of every
    request in the product, so it must not buffer bodies or add a task group.
    """

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope.get("type") != "http":
            return await self.app(scope, receive, send)

        # Fast path. Nobody is mid-game, so no I/O, no session resolution, and
        # no measurable cost to the 99.99% of requests this does not concern.
        if not _LIVE_PLAYERS and not _STATE_UNKNOWN:
            return await self.app(scope, receive, send)

        # A CORS preflight carries no data and must not be refused, or the
        # browser reports a CORS error instead of our explanation.
        if scope.get("method") == "OPTIONS":
            return await self.app(scope, receive, send)

        path = scope.get("path") or ""
        if not path.startswith("/api"):
            return await self.app(scope, receive, send)
        if not is_blocked_during_live_game(path):
            return await self.app(scope, receive, send)

        db = _db()
        user_id = None
        unsure = False
        token = _session_token_from_scope(scope)
        if token and db is not None:
            try:
                session = await db.user_sessions.find_one(
                    {"session_token": token}, {"_id": 0, "user_id": 1}
                )
                user_id = (session or {}).get("user_id")
            except Exception as exc:
                logger.warning("live play guard: session lookup failed: %s", exc)
                unsure = True
        elif token:
            unsure = True   # signed in, but nothing to check the session against

        # In the unknown state, a signed-in caller we could not identify might be
        # the player who was mid-game across the restart: refuse.
        refuse = bool(_STATE_UNKNOWN and unsure)
        if not refuse and user_id:
            refuse = await user_has_live_lichess_game(db, user_id)

        if refuse:
            logger.info("live play guard: refused %s for %s", path, user_id)
            await send(
                {
                    "type": "http.response.start",
                    "status": 403,
                    "headers": [
                        (b"content-type", b"application/json"),
                        (b"content-length", str(len(_REFUSAL)).encode()),
                    ],
                }
            )
            await send({"type": "http.response.body", "body": _REFUSAL})
            return

        return await self.app(scope, receive, send)
