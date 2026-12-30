"""Play a real Lichess opponent on our board (docs/play_through_lichess_scope.md).

What this is
------------
A thin, honest client for the Lichess **Board API**, plus the per-user state of
one live game. Lichess permits exactly this -- *"Play on Lichess with physical
boards and third-party clients"* -- on one condition: *"Engine assistance, or
any kind of outside help, is forbidden."*

So this module deliberately contains **no engine, no evaluation and no coaching
text**. It moves pieces and reports the board. The structural guarantee that
nothing else can reach the player mid-game lives in `live_play_guard.py`, and
this module is what turns that guard on and off: `register_live_game` the moment
Lichess says a game started, `release_live_game` the moment it is over.

Why polling and not a socket to the browser
-------------------------------------------
Lichess streams ndjson. We consume that stream in a background task and keep the
latest board in memory; the browser polls `/api/coach/play/live/state`, which is
one of the ten paths the guard allows. That matches how the rest of Play with
Coach already works (move-feedback is polled), so the frontend needs no new
transport, and it means a dropped browser tab cannot lose the game -- the task
keeps the Lichess stream alive regardless.

In-process state is sound because the backend runs exactly one uvicorn worker
(`docker/supervisord.conf:15`, `Dockerfile.backend:56`, neither passing
`--workers`). A restart loses the stream tasks, which is why
`live_play_guard.load_live_players_from_db` re-arms the guard at startup and why
`state()` reports `reconnecting` rather than claiming the game is gone: the game
still exists on Lichess and the player can finish it there.

Time controls
-------------
The Board API restricts pool seeks to Rapid, Classical and Correspondence --
*"Time controls: Rapid, Classical and Correspondence only"*. We offer 10+0, 10+5
and 15+10, which is the same set Chessiro ships, and refuse anything faster
rather than letting Lichess refuse it for us.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

import httpx

from services.live_play_guard import register_live_game, release_live_game

logger = logging.getLogger(__name__)

LICHESS = "https://lichess.org"

# Identify us honestly. If we ever break the fair-play rule, Lichess must be
# able to find us -- and we must never look like a client trying to hide.
# Deliberately carries no user identity: not a username, not an email.
USER_AGENT = "ChessGuru/1.0 (+https://chessguru.ai)"

# Rapid only. The Board API's own restriction, and the safe reading of it.
TIME_CONTROLS: Dict[str, Dict[str, int]] = {
    "10+0": {"time": 10, "increment": 0},
    "10+5": {"time": 10, "increment": 5},
    "15+10": {"time": 15, "increment": 10},
}
# 10+0 by default: it is the busiest Rapid pool on Lichess by a wide margin,
# and the first version defaulted to 10+5 and left Mohit sitting in a quiet
# pool for a minute while Chessiro paired him in seconds at 10+0.
DEFAULT_TIME_CONTROL = "10+0"

# Rated by default, for the same reason: the casual pool is a fraction of the
# rated one, so casual-by-default looks like "nobody is here". It is a real
# choice though -- it moves the player's own Lichess rating -- so the UI states
# it plainly rather than deciding quietly on their behalf.
DEFAULT_RATED = True


class LichessPlayError(Exception):
    """Something Lichess refused, phrased for the player."""


@dataclass
class LiveGame:
    """One live Lichess game, as our board needs to see it. No engine data."""

    user_id: str
    game_id: str
    color: str = "white"            # the colour OUR player has
    initial_fen: str = "startpos"
    moves: str = ""                 # space-separated UCI, as Lichess sends it
    status: str = "started"
    winner: Optional[str] = None
    white_time_ms: Optional[int] = None
    black_time_ms: Optional[int] = None
    # When those two numbers were true, on a monotonic clock. Lichess sends a
    # clock reading with each board update and nothing in between, so without
    # this the browser cannot tell a 10:00 that just arrived from a 10:00 that
    # is eight seconds stale -- and the clock on screen moves in poll-sized
    # jumps. Monotonic, not wall clock, so an NTP correction cannot make a
    # player's remaining time jump.
    clock_at: Optional[float] = None
    opponent: Dict[str, Any] = field(default_factory=dict)
    rated: bool = False
    speed: Optional[str] = None
    draw_offer_from: Optional[str] = None
    # Filled in from Lichess's own export once the game is over. We never
    # compute a rating change ourselves: Lichess owns that number.
    our_rating: Optional[int] = None
    our_rating_diff: Optional[int] = None
    opponent_rating_after: Optional[int] = None
    started_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    last_event_at: Optional[str] = None
    stream_alive: bool = False
    # True whenever `gameStart` told us which end of the board we have, which
    # is every game this process started itself. False only for a game picked
    # back up after a restart, where nobody has told us yet: then `gameFull`
    # resolves it against our own Lichess id, once, and never guesses.
    # NEW FIELDS GO AT THE END: callers build this positionally.
    color_known: bool = True
    our_lichess_id: str = ""
    # The opponent has closed their tab or lost their connection. Lichess tells
    # us this on its own `opponentGone` event and nothing else carries it --
    # the clock keeps running, the position does not change, and before this
    # the student just watched a frozen board with no idea why. `gone: false`
    # arrives when they come back, so this is cleared as well as set.
    opponent_gone: bool = False
    # How many seconds until Lichess will let us claim the win, as it sent it.
    # Absent on a `gone` event that offers no claim yet, which is normal: a
    # later event carries it. None therefore means "no claim on offer", never
    # "claim now" -- that is 0.
    claim_win_seconds: Optional[int] = None
    # When that reading arrived, on a monotonic clock, for the same reason
    # `clock_at` exists: we report an AGE, never an instant, so the two
    # machines' wall clocks stay out of it.
    gone_at: Optional[float] = None
    # "white" or "black" while that side is proposing a takeback. Read exactly
    # like a draw offer, and cleared the same way when the proposal goes.
    takeback_from: Optional[str] = None
    # Lichess's own `expiration`: how long the side to move has before the game
    # is called off. Sent in the opening moves and when a player goes away.
    move_by_ms: Optional[int] = None
    expiration_at: Optional[float] = None
    # Does this game have a clock at all? `gameFull` carries a `clock` object
    # ({initial, increment}) only for a game created with a time control, so
    # its absence is the fact that there is none. True/False once gameFull has
    # been seen; None means nobody has told us yet (a game picked back up
    # after a restart, before its first event), and then NOT_A_CLOCK_MS below
    # is what keeps a nonsense reading off the board.
    has_clock: Optional[bool] = None

    @property
    def finished(self) -> bool:
        return self.status not in ("started", "created")

    def board_fen(self) -> str:
        """Current position, derived from the moves Lichess has sent."""
        import chess

        board = (
            chess.Board()
            if self.initial_fen in ("startpos", "", None)
            else chess.Board(self.initial_fen)
        )
        for uci in (self.moves or "").split():
            try:
                board.push_uci(uci)
            except ValueError:
                logger.warning(
                    "live play: Lichess sent a move we cannot replay (%s in %s)",
                    uci,
                    self.game_id,
                )
                break
        return board.fen()

    def our_turn(self) -> bool:
        plies = len((self.moves or "").split())
        return (plies % 2 == 0) == (self.color == "white")

    def clock_age_ms(self) -> Optional[int]:
        """How stale the clock readings are, in milliseconds.

        The browser subtracts this once and then runs the clock down itself,
        re-syncing on every reading. That keeps the two machines' wall clocks
        out of it entirely: we report an age, never an instant.
        """
        if self.clock_at is None:
            return None
        return max(0, int((time.monotonic() - self.clock_at) * 1000))

    def ticking(self) -> Optional[str]:
        """Whose clock is actually running, or None if neither is.

        None in three cases, and each one is a case where ticking would be a
        guess rather than a reading:

        * the game is over -- both clocks stopped;
        * the game has no clock at all (see `has_clock`);
        * the stream is dead -- we no longer know the position, so we do not
          know whose turn it is, and we would run down the wrong player;
        * no move has been played yet. Lichess's own handling of the clock
          before the first move is not something we have verified, and a clock
          that counts down and then jumps *back up* on the first reading reads
          as a broken clock. Sitting still and then stepping down does not.
        """
        if self.finished or not self.stream_alive:
            return None
        if self.has_clock is False:
            # A game with no clock has nothing to run down. Saying "black" here
            # was harmless on screen -- there is no number to move -- but it is
            # still a reading we do not have, and it started a redraw timer in
            # the browser that had nothing to redraw.
            return None
        plies = len((self.moves or "").split())
        if plies == 0:
            return None
        return "white" if plies % 2 == 0 else "black"

    def claim_win_in_ms(self) -> Optional[int]:
        """How long until we may claim this win, counted down from the reading.

        None when no claim is on offer. 0 means the wait is over -- the button
        is live. Never negative, so the browser can trust it as a countdown.
        """
        if self.claim_win_seconds is None or self.gone_at is None:
            return None
        if self.finished or not self.opponent_gone:
            return None
        waited_ms = int((time.monotonic() - self.gone_at) * 1000)
        return max(0, self.claim_win_seconds * 1000 - waited_ms)

    def move_deadline_ms(self) -> Optional[int]:
        """How long the side to move has left before the game is called off."""
        if self.move_by_ms is None or self.expiration_at is None:
            return None
        if self.finished:
            return None
        gone_ms = int((time.monotonic() - self.expiration_at) * 1000)
        return max(0, self.move_by_ms - gone_ms)

    def as_payload(self) -> Dict[str, Any]:
        """Exactly what the board needs, and nothing a coach would say."""
        return {
            "game_id": self.game_id,
            "color": self.color,
            "fen": self.board_fen(),
            # The client replays the moves from here to build the move list and
            # the captured material, so it must know where the game began.
            "initial_fen": self.initial_fen,
            "moves": self.moves,
            "status": self.status,
            "winner": self.winner,
            "finished": self.finished,
            "our_turn": (not self.finished) and self.our_turn(),
            "white_time_ms": self.white_time_ms,
            "black_time_ms": self.black_time_ms,
            "clock_age_ms": self.clock_age_ms(),
            "ticking": self.ticking(),
            "opponent": self.opponent,
            "rated": self.rated,
            "speed": self.speed,
            "draw_offer_from": self.draw_offer_from,
            # Why the board is not moving, when it is not moving because of
            # them. Nothing here is engine-derived: it is who is at the board.
            "opponent_gone": self.opponent_gone and not self.finished,
            "claim_win_in_ms": self.claim_win_in_ms(),
            "takeback_from": self.takeback_from,
            "move_deadline_ms": self.move_deadline_ms(),
            "our_rating": self.our_rating,
            "our_rating_diff": self.our_rating_diff,
            "opponent_rating_after": self.opponent_rating_after,
            "stream_alive": self.stream_alive,
            "lichess_url": f"{LICHESS}/{self.game_id}",
            "started_at": self.started_at,
            # When Lichess last told us anything. After the end it says how old
            # the result is, so a student back hours later is not shown it again.
            "last_event_at": self.last_event_at,
        }


@dataclass
class SeekState:
    """A pending pool seek. Alive only while its HTTP connection is held open."""

    user_id: str
    time_control: str
    rated: bool = DEFAULT_RATED
    created_at: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    cancelled: bool = False


# user_id -> state. Single worker, so these are coherent.
_GAMES: Dict[str, LiveGame] = {}
_SEEKS: Dict[str, SeekState] = {}
_TASKS: Dict[str, List[asyncio.Task]] = {}


def current_game(user_id: str) -> Optional[LiveGame]:
    game = _GAMES.get(user_id)
    # A game picked back up after a restart is not shown, and cannot be moved
    # in, until Lichess has said which end of the board we have. The colour it
    # carries until then is a placeholder, and serving it would draw the board
    # the wrong way round -- the exact thing the resume refuses to guess.
    # `start_seek` reads `_GAMES` itself, so this cannot let a second game
    # start underneath an unresolved one.
    if game is not None and not game.color_known:
        return None
    return game


def current_seek(user_id: str) -> Optional[SeekState]:
    return _SEEKS.get(user_id)


def _headers(token: str) -> Dict[str, str]:
    return {"Authorization": f"Bearer {token}", "User-Agent": USER_AGENT}


def _track(user_id: str, task: asyncio.Task) -> None:
    _TASKS.setdefault(user_id, []).append(task)
    task.add_done_callback(
        lambda t: _TASKS.get(user_id, []).remove(t)
        if t in _TASKS.get(user_id, [])
        else None
    )


def _cancel_tasks(user_id: str) -> None:
    for task in list(_TASKS.get(user_id, [])):
        task.cancel()
    _TASKS.pop(user_id, None)


# ------------------------------------------------------------------ the streams


async def _consume_ndjson(response: httpx.Response):
    """Yield parsed objects from a Lichess ndjson stream, skipping keep-alives."""
    async for line in response.aiter_lines():
        line = line.strip()
        if not line:          # Lichess sends blank lines as keep-alives
            continue
        try:
            yield json.loads(line)
        except json.JSONDecodeError:
            logger.warning("live play: unparseable stream line: %r", line[:120])


async def _run_game_stream(db: Any, user_id: str, token: str, game_id: str) -> None:
    """Follow one game to its end, updating our board and the guard."""
    url = f"{LICHESS}/api/board/game/stream/{game_id}"
    try:
        async with httpx.AsyncClient(timeout=None) as client:
            async with client.stream("GET", url, headers=_headers(token)) as response:
                if response.status_code != 200:
                    logger.warning(
                        "live play: game stream %s refused (%s)",
                        game_id,
                        response.status_code,
                    )
                    return
                game = _GAMES.get(user_id)
                if game:
                    game.stream_alive = True
                async for event in _consume_ndjson(response):
                    _apply_game_event(user_id, event)
                    game = _GAMES.get(user_id)
                    if game and game.finished:
                        await _finish(db, user_id)
                        _nudge(user_id, "over")
                        return
                    if game is not None:
                        # The board moved. One word to the browser, which then
                        # asks /live/state for it, exactly as the poll does.
                        _nudge(user_id, "board")
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.warning("live play: game stream %s dropped: %s", game_id, exc)
    finally:
        game = _GAMES.get(user_id)
        if game and not game.color_known:
            # The stream never got as far as telling us our colour -- refused
            # outright (a dead token, a game Lichess will not serve) or
            # dropped before gameFull. Leaving the entry would be worse than
            # the fault this resume fixes: /state would answer `playing: true`
            # with a placeholder colour, and `start_seek` would refuse a new
            # game until the next restart. Before the resume existed, that
            # student could at least look for another opponent.
            _GAMES.pop(user_id, None)
            logger.warning(
                "live play: gave up resuming %s for %s (no colour from Lichess)",
                game_id, user_id,
            )
        elif game:
            game.stream_alive = False


def _apply_game_event(user_id: str, event: Dict[str, Any]) -> None:
    game = _GAMES.get(user_id)
    if not game:
        return
    kind = event.get("type")
    game.last_event_at = datetime.now(timezone.utc).isoformat()

    if kind == "gameFull":
        game.initial_fen = event.get("initialFen") or "startpos"
        game.rated = bool(event.get("rated"))
        game.speed = event.get("speed")
        # Colour is NOT re-derived here when gameStart already told us which
        # side we have. `gameFull` identifies players by Lichess id, and
        # trusting one source beats two that can disagree about which end of
        # the board we are on. The one exception is a game picked back up
        # after a restart: nobody told us, so this is the only source there
        # is, and it is matched against our own id rather than guessed.
        if not game.color_known and game.our_lichess_id:
            white = str(((event.get("white") or {}).get("id") or "")).lower()
            black = str(((event.get("black") or {}).get("id") or "")).lower()
            if game.our_lichess_id == white:
                game.color, game.color_known = "white", True
            elif game.our_lichess_id == black:
                game.color, game.color_known = "black", True
            else:
                # Neither side is us. Say nothing rather than show a board the
                # wrong way round; the game stays unreachable, as before.
                logger.warning(
                    "live play: resumed game %s names neither side as %s",
                    game.game_id, game.our_lichess_id,
                )
                _GAMES.pop(user_id, None)
                return
        # Before the state, so the first reading is already judged against it.
        game.has_clock = bool(event.get("clock"))
        state = event.get("state") or {}
        _apply_state(game, state)
    elif kind == "gameState":
        _apply_state(game, event)
    elif kind == "opponentGone":
        # The one event that says WHY a live board has stopped moving. Lichess
        # sends `gone: false` when they come back, so this clears itself.
        gone = bool(event.get("gone"))
        game.opponent_gone = gone
        if gone:
            seconds = event.get("claimWinInSeconds")
            game.claim_win_seconds = int(seconds) if seconds is not None else None
            game.gone_at = time.monotonic()
        else:
            game.claim_win_seconds = None
            game.gone_at = None
    elif kind == "chatLine":
        # Deliberately ignored. Opponent chat is outside help by any reading,
        # and we are not relaying it into a coaching surface.
        return


def _nudge(user_id: str, kind: str) -> None:
    """Tell any open room that something moved. Never breaks the stream."""
    try:
        from services import live_play_events

        # Timed, because nothing else records it. The live game lives in the
        # in-memory _GAMES dict and `last_event_at` is overwritten on every
        # event, so after a game there is nothing left to read and "how long
        # did the push take" cannot be answered. This line and the one in
        # /live/state are a PAIR, matched on game and ply: nudge at T1, the
        # browser's fetch served at T2. No board content -- a count of plies,
        # never the moves, so the no-coaching-during-a-live-game rule holds.
        game = _GAMES.get(user_id)
        if game is not None:
            logger.info("live play: nudge %s game=%s ply=%d mono=%.3f",
                        kind, game.game_id, len((game.moves or "").split()),
                        time.monotonic())
        live_play_events.publish(user_id, kind)
    except Exception as exc:  # noqa: BLE001 - a browser must never stop a game
        logger.info("live play: could not nudge the room for %s: %s", user_id, exc)


# Lichess's gameState always carries wtime and btime -- the API schema lists
# both as required -- including for a game that has no clock at all. Mohit, 30
# Dec, casual against Stockfish level 6 with no time control: both sides read
# 35791:23, which is 2147483647 ms, the largest signed 32-bit number. That is
# not a time anyone has left; it is the field saying "there is no clock here".
NOT_A_CLOCK_MS = 2147483647


def _clock_reading(game: LiveGame, value: Any) -> Optional[int]:
    """One side's remaining time from a board update, or None when this game
    has no clock to show.

    Two independent ways of knowing, because each covers where the other is
    blind:

    * `gameFull` carried no `clock` object, so the game was created with no
      time control. This is the FACT, read from Lichess's own shape, and it
      holds however the time fields are filled in.
    * the number is 2147483647 ms or more -- 24.8 days. The Lichess API schema
      documents no maximum for these fields and says nothing about a clockless
      game, so this stays as the backstop: it covers a game picked back up
      after a restart, where gameFull has not arrived yet and `has_clock` is
      still None, and it would still hold if the shape above ever changed.

    Zero is a real reading (a flagged clock) and is kept as one.
    """
    if game.has_clock is False or value is None:
        return None
    try:
        ms = int(value)
    except (TypeError, ValueError):
        return None
    return None if ms >= NOT_A_CLOCK_MS else ms


def _apply_state(game: LiveGame, state: Dict[str, Any]) -> None:
    game.moves = state.get("moves", game.moves) or ""
    game.status = state.get("status", game.status) or game.status
    game.winner = state.get("winner", game.winner)
    fresh = False
    for field_name, attr in (("wtime", "white_time_ms"), ("btime", "black_time_ms")):
        if state.get(field_name) is None:
            continue
        reading = _clock_reading(game, state[field_name])
        setattr(game, attr, reading)
        fresh = fresh or reading is not None
    if fresh:
        # Stamped here, where the reading arrives, and not where the payload is
        # built: the gap between the two is exactly the staleness we owe the
        # browser. Lichess's number already includes any increment added after
        # the move, so nothing about the time control needs modelling here.
        # A clockless game stamps nothing: there is no reading to go stale.
        game.clock_at = time.monotonic()
    if state.get("wdraw"):
        game.draw_offer_from = "white"
    elif state.get("bdraw"):
        game.draw_offer_from = "black"
    else:
        game.draw_offer_from = None
    # Read exactly like the draw offer above, including the clearing branch:
    # Lichess omits the field rather than sending false, so "not there" is how
    # a withdrawn proposal arrives.
    if state.get("wtakeback"):
        game.takeback_from = "white"
    elif state.get("btakeback"):
        game.takeback_from = "black"
    else:
        game.takeback_from = None
    # "They must move in N seconds or the game is called off." Omitted once the
    # deadline no longer applies, and cleared here when it is.
    expiration = state.get("expiration") or {}
    to_move = expiration.get("millisToMove")
    if to_move is not None:
        game.move_by_ms = int(to_move)
        game.expiration_at = time.monotonic()
    else:
        game.move_by_ms = None
        game.expiration_at = None


async def _run_event_stream(db: Any, user_id: str, token: str) -> None:
    """Watch for our own game starting, then follow it.

    This is the only reliable way to learn the game id of a pool pairing: the
    seek response itself carries nothing.
    """
    url = f"{LICHESS}/api/stream/event"
    try:
        async with httpx.AsyncClient(timeout=None) as client:
            async with client.stream("GET", url, headers=_headers(token)) as response:
                if response.status_code != 200:
                    logger.warning(
                        "live play: event stream refused for %s (%s)",
                        user_id,
                        response.status_code,
                    )
                    return
                async for event in _consume_ndjson(response):
                    kind = event.get("type")
                    if kind == "gameStart":
                        info = event.get("game") or {}
                        await _begin(db, user_id, token, info)
                        return                  # the game stream takes over
                    if kind == "gameFinish":
                        await _finish(db, user_id)
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.warning("live play: event stream dropped for %s: %s", user_id, exc)


async def _begin(db: Any, user_id: str, token: str, info: Dict[str, Any]) -> None:
    """A real opponent is paired. Guard ON before anything else happens."""
    game_id = info.get("gameId") or info.get("id")
    if not game_id:
        logger.warning("live play: gameStart with no game id for %s", user_id)
        return

    opponent = dict(info.get("opponent") or {})
    game = LiveGame(
        user_id=user_id,
        game_id=game_id,
        color=info.get("color") or "white",
        initial_fen=info.get("fen") or "startpos",
        rated=bool(info.get("rated")),
        speed=info.get("speed"),
        opponent=opponent,
    )
    _GAMES[user_id] = game
    pending = _SEEKS.pop(user_id, None)
    await _record_pairing(db, user_id, game_id, pending, game)

    # Before the board can render anything, the engine is closed for this user.
    await register_live_game(db, user_id, game_id)
    logger.info(
        "live play: %s started lichess game %s as %s vs %s",
        user_id,
        game_id,
        game.color,
        opponent.get("username", "?"),
    )

    _track(user_id, asyncio.create_task(_run_game_stream(db, user_id, token, game_id)))


# Which Lichess rating belongs on this screen. Every time control we offer
# (10+0, 10+5, 15+10) is in Lichess's Rapid band, so the rapid rating is the
# one a game here will move, and the only one it is honest to show. A blitz
# or bullet number on a Rapid screen is a different number about a different
# pool.
RATING_PERF = "rapid"


async def current_rating(token: str) -> Optional[int]:
    """This account's Rapid rating on Lichess, right now, or None.

    Lichess owns this number. We used to capture it once, at the moment the
    account was connected, and then show that snapshot forever -- so a player
    who had moved 150 points since connecting saw a rating that was simply
    not theirs any more.

    Best-effort by design: a failure here means the caller keeps whatever it
    already had, so a slow or unreachable Lichess costs the freshness of one
    number and nothing else. It never raises.
    """
    try:
        async with httpx.AsyncClient(timeout=6) as client:
            response = await client.get(
                f"{LICHESS}/api/account",
                headers={
                    "Authorization": f"Bearer {token}",
                    "User-Agent": USER_AGENT,
                    "Accept": "application/json",
                },
            )
        if response.status_code != 200:
            return None
        perf = (response.json().get("perfs") or {}).get(RATING_PERF) or {}
        rating = perf.get("rating")
        return int(rating) if rating else None
    except Exception as exc:
        logger.info("live play: could not read the current rating: %s", exc)
        return None


async def _fill_result_from_lichess(game: LiveGame) -> None:
    """Ask Lichess what the game was worth. It owns that number, not us.

    The export endpoint gives status, winner and each player's ratingDiff for
    a finished public game, with no auth. A failure here costs the rating line
    on the result card and nothing else, so it never raises.
    """
    url = f"{LICHESS}/game/export/{game.game_id}?moves=false&clocks=false"
    try:
        async with httpx.AsyncClient(timeout=15) as client:
            response = await client.get(
                url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"}
            )
        if response.status_code != 200:
            return
        data = response.json()
        players = data.get("players") or {}
        ours = players.get(game.color) or {}
        theirs = players.get("black" if game.color == "white" else "white") or {}
        game.our_rating = ours.get("rating")
        game.our_rating_diff = ours.get("ratingDiff")
        game.opponent_rating_after = theirs.get("rating")
        if data.get("status"):
            game.status = data["status"]
        if data.get("winner"):
            game.winner = data["winner"]
    except Exception as exc:
        logger.info("live play: could not read the result of %s: %s", game.game_id, exc)


async def _finish(db: Any, user_id: str) -> None:
    """The game is over. Guard OFF, so the review can open."""
    game = _GAMES.get(user_id)
    if game:
        await _fill_result_from_lichess(game)
        # Lichess has just told us what this account is rated AFTER the game
        # it has only now finished. That is the freshest this number ever
        # gets, and it was being shown on the result card and then thrown
        # away, leaving the stored rating at whatever it was when the account
        # was first connected.
        if game.rated and game.our_rating and db is not None:
            try:
                await db.users.update_one(
                    {"user_id": user_id},
                    {"$set": {
                        "lichess_rating": int(game.our_rating),
                        "lichess_rating_perf": RATING_PERF,
                        "lichess_rating_read_at": datetime.now(timezone.utc).isoformat(),
                    }},
                )
            except Exception as exc:
                logger.info("live play: could not store the new rating: %s", exc)
    await release_live_game(db, user_id)
    if game:
        logger.info(
            "live play: %s finished lichess game %s (%s, rating %s%s)",
            user_id,
            game.game_id,
            game.status,
            game.our_rating,
            f" {game.our_rating_diff:+d}" if game.our_rating_diff is not None else "",
        )


# ------------------------------------------------------------------ the actions


PAIRINGS = "live_seek_pairings"


async def _record_pairing(
    db: Any,
    user_id: str,
    game_id: str,
    seek: Optional["SeekState"],
    game: "LiveGame",
) -> None:
    """How long this player waited in the pool, kept as history.

    The seek's created_at used to be discarded here, which left us unable to
    answer the one question a player asks before pressing the button: how
    long will I wait. Lichess publishes no site-wide online count we may use,
    so this is the honest alternative -- a number we measure ourselves.

    Append-only and one row per pairing, deliberately NOT the guard's
    lichess_live_play document: that one upserts on user_id and is overwritten
    every game, so it can never hold a distribution.

    A failed write must never stop a game starting. The player is about to
    move; a metric is not worth an exception on that path.
    """
    if db is None or seek is None:
        return
    try:
        started = datetime.fromisoformat(seek.created_at)
        waited = (datetime.now(timezone.utc) - started).total_seconds()
        await db[PAIRINGS].insert_one(
            {
                "user_id": user_id,
                "lichess_game_id": game_id,
                "time_control": seek.time_control,
                "rated": bool(seek.rated),
                "sought_at": seek.created_at,
                "paired_at": datetime.now(timezone.utc).isoformat(),
                "waited_seconds": round(max(0.0, waited), 2),
                "speed": game.speed,
            }
        )
    except Exception as exc:  # noqa: BLE001 - never block the game
        logger.info("live play: could not record pairing for %s: %s", user_id, exc)


async def start_seek(
    db: Any,
    user_id: str,
    token: str,
    time_control: str,
    rated: bool = DEFAULT_RATED,
) -> SeekState:
    """Join the Lichess pool and wait for a human.

    The seek lives only as long as its HTTP connection: *"Keep the connection
    open to keep the seek active... If the client closes the connection, the
    seek is canceled."* So the connection is held by a background task, and
    cancelling the seek means cancelling that task.
    """
    if time_control not in TIME_CONTROLS:
        raise LichessPlayError(
            f"{time_control} is not offered here. Lichess allows Rapid and slower "
            "for this kind of game, so pick 10+0, 10+5 or 15+10."
        )
    existing = _GAMES.get(user_id)
    if existing and not existing.finished:
        raise LichessPlayError("You already have a game in progress.")

    _cancel_tasks(user_id)
    seek = SeekState(user_id=user_id, time_control=time_control, rated=rated)
    _SEEKS[user_id] = seek

    # Event stream first, then the seek: the pairing can happen instantly, and
    # Lichess's own docs warn that otherwise you miss the gameStart event.
    _track(user_id, asyncio.create_task(_run_event_stream(db, user_id, token)))
    await asyncio.sleep(0)  # let the event stream get as far as connecting
    _track(
        user_id, asyncio.create_task(_hold_seek(user_id, token, time_control, rated))
    )
    logger.info(
        "live play: %s seeking a %s %s game",
        user_id,
        time_control,
        "rated" if rated else "casual",
    )
    return seek


async def _hold_seek(
    user_id: str, token: str, time_control: str, rated: bool = DEFAULT_RATED
) -> None:
    config = TIME_CONTROLS[time_control]
    data = {
        "time": str(config["time"]),
        "increment": str(config["increment"]),
        "rated": "true" if rated else "false",
        "variant": "standard",
    }
    try:
        async with httpx.AsyncClient(timeout=None) as client:
            async with client.stream(
                "POST", f"{LICHESS}/api/board/seek",
                headers=_headers(token), data=data,
            ) as response:
                if response.status_code == 429:
                    logger.warning("live play: seek rate-limited for %s", user_id)
                    _SEEKS.pop(user_id, None)
                    return
                if response.status_code != 200:
                    body = (await response.aread())[:200]
                    logger.warning(
                        "live play: seek refused for %s (%s) %r",
                        user_id, response.status_code, body,
                    )
                    _SEEKS.pop(user_id, None)
                    return
                # The body carries nothing; holding it open IS the seek.
                async for _ in response.aiter_lines():
                    pass
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        logger.info("live play: seek for %s ended: %s", user_id, exc)
    finally:
        seek = _SEEKS.get(user_id)
        if seek and not _GAMES.get(user_id):
            _SEEKS.pop(user_id, None)


async def cancel_seek(user_id: str) -> None:
    seek = _SEEKS.pop(user_id, None)
    if seek:
        seek.cancelled = True
    _cancel_tasks(user_id)
    logger.info("live play: %s cancelled the seek", user_id)


async def _board_post(token: str, path: str) -> Dict[str, Any]:
    url = f"{LICHESS}/api/board/game/{path}"
    async with httpx.AsyncClient(timeout=20) as client:
        response = await client.post(url, headers=_headers(token))
    if response.status_code == 200:
        return {"ok": True}
    detail = ""
    try:
        detail = (response.json() or {}).get("error") or ""
    except Exception:
        detail = (response.text or "")[:160]
    raise LichessPlayError(detail or f"Lichess refused that ({response.status_code}).")


def _acting_game(user_id: str) -> LiveGame:
    """The game an action may act on, or a refusal.

    Every one of these four used to read `_GAMES` itself. That was fine while
    the only way into `_GAMES` was a gameStart event, which tells us
    everything. A game picked back up after a restart does not: until
    `gameFull` arrives we do not know which end of the board we have, and an
    action on it would be sent to Lichess on a guess.

    `current_game` hides such a game from /state. Hiding it there and not here
    is how the release run caught this: the test that said a move is refused
    passed locally for the wrong reason -- the call reached the network and
    failed there -- and failed in the sealed run, which is the honest answer.
    """
    game = _GAMES.get(user_id)
    if not game:
        raise LichessPlayError("There is no game in progress.")
    if not game.color_known:
        raise LichessPlayError(
            "I am still picking your game back up from Lichess. One moment."
        )
    return game


async def play_move(user_id: str, token: str, uci: str) -> Dict[str, Any]:
    game = _acting_game(user_id)
    if game.finished:
        raise LichessPlayError("There is no game in progress.")
    result = await _board_post(token, f"{game.game_id}/move/{uci}")
    # Do not guess the new position: the stream is the source of truth, and it
    # arrives in milliseconds. Guessing is how a board drifts out of sync.
    return result


async def resign(user_id: str, token: str) -> Dict[str, Any]:
    return await _board_post(token, f"{_acting_game(user_id).game_id}/resign")


async def abort(user_id: str, token: str) -> Dict[str, Any]:
    return await _board_post(token, f"{_acting_game(user_id).game_id}/abort")


async def handle_draw(user_id: str, token: str, accept: bool) -> Dict[str, Any]:
    game = _acting_game(user_id)
    return await _board_post(
        token, f"{game.game_id}/draw/{'yes' if accept else 'no'}"
    )


async def handle_takeback(user_id: str, token: str, accept: bool) -> Dict[str, Any]:
    """Answer the opponent's takeback proposal. We never propose one ourselves.

    Asking for a move back is not something a coaching surface should teach, so
    this only ever ANSWERS: the button appears when they have asked.
    """
    game = _acting_game(user_id)
    if game.finished:
        raise LichessPlayError("There is no game in progress.")
    return await _board_post(
        token, f"{game.game_id}/takeback/{'yes' if accept else 'no'}"
    )


async def claim_victory(user_id: str, token: str) -> Dict[str, Any]:
    """Take the win when the opponent has left and Lichess allows it.

    Refused locally when they are still at the board or the wait is not over,
    rather than sent to Lichess to be refused there: the student pressed a
    button, so the answer should be in words they can read.
    """
    game = _acting_game(user_id)
    if game.finished:
        raise LichessPlayError("There is no game in progress.")
    if not game.opponent_gone:
        raise LichessPlayError("Your opponent is still at the board.")
    left = game.claim_win_in_ms()
    if left is None or left > 0:
        raise LichessPlayError("Lichess will not let you claim it yet.")
    return await _board_post(token, f"{game.game_id}/claim-victory")


async def resume_live_games(db: Any) -> int:
    """Pick live games back up after a restart. Returns how many were resumed.

    `_GAMES` and the streams that feed it live only in this process. The guard
    row is durable, so after a deploy the student was still locked out of the
    site AND had no game to play: /move, /resign, /abort and /draw all answer
    "There is no game in progress." (they read `_GAMES` first), and /state
    answers `playing: false`, so the board and the Resign button were not even
    on the screen. Mohit's own account, 21 Dec, had to be fixed by hand.

    What this does NOT do is guess. A row we cannot follow -- no token, no
    stored Lichess username, a stream Lichess refuses -- is left exactly as it
    was for the guard's own stale-row check to end when Lichess says the game
    is over. Showing a board the wrong way round would be worse than the fault
    it replaces.
    """
    if db is None:
        return 0
    try:
        rows = [
            r async for r in db["lichess_live_play"].find(
                {"status": "playing"}, {"_id": 0, "user_id": 1, "lichess_game_id": 1}
            )
        ]
    except Exception as exc:
        logger.warning("live play: could not read the live rows to resume: %s", exc)
        return 0

    resumed = 0
    for row in rows:
        user_id = row.get("user_id")
        game_id = row.get("lichess_game_id")
        if not user_id or not game_id or user_id in _GAMES:
            continue
        try:
            doc = await db.users.find_one(
                {"user_id": user_id},
                {"_id": 0, "lichess_token": 1, "lichess_username": 1},
            )
        except Exception as exc:
            logger.warning("live play: could not read %s to resume: %s", user_id, exc)
            continue
        token = ((doc or {}).get("lichess_token") or "").strip()
        # Lichess ids are the username lowercased; that is what gameFull sends.
        our_id = ((doc or {}).get("lichess_username") or "").strip().lower()
        if not token or not our_id:
            logger.info(
                "live play: cannot resume %s for %s (token %s, username %s)",
                game_id, user_id, "yes" if token else "no", "yes" if our_id else "no",
            )
            continue
        _GAMES[user_id] = LiveGame(
            user_id=user_id,
            game_id=game_id,
            color="white",          # provisional; gameFull decides, see below
            initial_fen="startpos",
            color_known=False,
            our_lichess_id=our_id,
        )
        _track(
            user_id, asyncio.create_task(_run_game_stream(db, user_id, token, game_id))
        )
        resumed += 1
        logger.info("live play: resuming lichess game %s for %s", game_id, user_id)

    # A game that is already over ends itself: the stream's first event carries
    # a finished status, which runs the ordinary `_finish` -- result, rating,
    # guard off, review -- instead of a second ending written just for this.
    if resumed:
        logger.warning("live play: resumed %s live game(s) after a restart", resumed)
    return resumed


async def forget(db: Any, user_id: str) -> None:
    """Drop our copy of a finished game and make sure the guard is off."""
    _cancel_tasks(user_id)
    _SEEKS.pop(user_id, None)
    game = _GAMES.pop(user_id, None)
    await release_live_game(db, user_id)
    if game and not game.finished:
        logger.warning(
            "live play: %s abandoned %s while still playable; it continues on "
            "lichess.org",
            user_id,
            game.game_id,
        )
