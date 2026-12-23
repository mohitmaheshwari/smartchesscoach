"""Play vs Human: a real Lichess opponent, on our board.

Mohit, 2026-11-25: *"a separate section inside play with coach, play vs human,
something and then shows lichess board"*. This is the backend for that section.

Every path here is in `services/live_play_guard.PLAY_ALLOWLIST`, which is the
only reason they keep working while the game is live -- the guard refuses every
other `/api` path for that user until the game ends. So these handlers carry a
special obligation: **nothing they return may be engine-derived.** No
evaluation, no best move, no "are you sure?", no opening name, no coaching
sentence. The board, the clocks, the opponent, the controls. That is the whole
contract, and breaking it would get the player's own Lichess account marked as
an engine user.

If you add a field to any response here, ask whether a player could use it to
choose a move. If yes, it does not belong in this file.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from typing import Dict, Optional

from fastapi import APIRouter, Body, Depends, HTTPException
from fastapi.responses import StreamingResponse

from routes.auth import User, get_current_user
from services import game_end_first_words
from services import lichess_board_play as play
from services import live_play_events
from services.lichess_board_play import LichessPlayError

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/coach/play/live", tags=["Play vs Human"])

db = None

# Playing requires a token that carries this scope. Tokens issued before
# 2026-11-25 only have "preference:read email:read", so those users must
# reconnect once -- see routes/oauth.py.
REQUIRED_SCOPE = "board:play"


def set_db(database):
    global db
    db = database


async def _user_doc(user: User) -> dict:
    if db is None:
        raise HTTPException(status_code=503, detail="Database not ready")
    doc = await db.users.find_one({"user_id": user.user_id}, {"_id": 0})
    if not doc:
        raise HTTPException(status_code=404, detail="User not found")
    return doc


def play_blocker(doc: dict) -> Optional[Dict[str, str]]:
    """What stands between this account and a game, or None.

    Two different people hit this and they need different words. Somebody who
    connected Lichess months ago has an account and owes us one permission.
    Somebody who signed up here ten minutes ago may never have heard of
    Lichess, and telling them to "reconnect" names a thing they have never
    done. Until 2026-11-26 both got the reconnect wording, and both got it
    only after choosing a time control -- the screen let them set everything
    up and then refused.

    Returned rather than raised so the lobby can say it up front; the seek
    still raises, because by then it is an error.
    """
    token = (doc.get("lichess_token") or "").strip()
    if not token:
        return {
            "reason": "lichess_not_connected",
            "message": (
                "Games against people are played on Lichess, so you need a "
                "free Lichess account. It takes a minute, and the games come "
                "straight back here for your review."
            ),
        }
    scopes = (doc.get("lichess_scopes") or "").split()
    if REQUIRED_SCOPE not in scopes:
        return {
            "reason": "needs_board_play_scope",
            "message": (
                "Reconnect your Lichess account once to let ChessGuru make "
                "your moves. Nothing else changes."
            ),
        }
    return None


def _token_or_reconnect(doc: dict) -> str:
    """The Lichess token, or a 409 saying what is missing.

    A 409 rather than a 401: the user IS authenticated with us, they simply
    have not granted Lichess the permission to move pieces on their behalf.
    """
    blocker = play_blocker(doc)
    if blocker:
        raise HTTPException(status_code=409, detail=blocker)
    return (doc.get("lichess_token") or "").strip()


@router.get("/state")
async def live_state(user: User = Depends(get_current_user)):
    """The board, as it stands. Polled by the client while playing.

    Returns `playing: false` with no game rather than a 404, because "no game"
    is the normal resting state of this surface, not an error.
    """
    game = play.current_game(user.user_id)
    seek = play.current_seek(user.user_id)

    if game is None:
        return {
            "playing": False,
            "seeking": seek is not None,
            "seek": {
                "time_control": seek.time_control,
                "rated": seek.rated,
                "created_at": seek.created_at,
            }
            if seek
            else None,
        }

    payload = game.as_payload()
    # The stream dies with the process. The game does not: it is still live on
    # Lichess, so say so honestly instead of pretending the board is current.
    payload["reconnecting"] = (not payload["stream_alive"]) and not payload["finished"]
    _log_a_new_ply(user.user_id, game)
    return {"playing": True, "seeking": False, "game": payload}


# The last ply this user was actually served, so the line below is written when
# the board moves and not on every poll. One short int per player in a live
# game, dropped when the game ends.
_SERVED_PLY: Dict[str, int] = {}


def _log_a_new_ply(user_id: str, game) -> None:
    """The other half of the pair logged in lichess_board_play._nudge.

    Subtracting the two `mono=` stamps for one (game, ply) gives the time from
    "Lichess told us" to "the browser was handed it" -- the only thing on this
    surface that can be called push latency. Written only when the ply changes,
    so a 1.5s backstop poll does not fill the log.
    """
    try:
        ply = len((getattr(game, "moves", "") or "").split())
        if _SERVED_PLY.get(user_id) == ply:
            return
        _SERVED_PLY[user_id] = ply
        logger.info("live play: served game=%s ply=%d mono=%.3f",
                    getattr(game, "game_id", "?"), ply, time.monotonic())
        if getattr(game, "finished", False):
            _SERVED_PLY.pop(user_id, None)
    except Exception:  # noqa: BLE001 - logging must never break the board
        return


@router.get("/events")
async def live_events(user: User = Depends(get_current_user)):
    """A nudge when this user's live game changes. Carries no game content.

    The room polled /state every 1.5s, so the board could sit more than a
    second behind the real game. This says "it moved"; the browser then asks
    /state for the position, exactly as the poll does. The poll stays behind
    it as a safety net, so a browser or proxy that cannot hold an open
    connection loses speed and nothing else.

    One word, never a board, a move, a clock or a name. The rule on this
    surface is that no engine or coaching content reaches a player during a
    live game, and a channel with no game content in it cannot break that
    rule later by accident.

    Nginx must not buffer this route, same as the coach-game stream.
    """

    async def words():
        queue = live_play_events.subscribe(user.user_id)
        try:
            yield "event: open\ndata: ready\n\n"
            while True:
                try:
                    # A heartbeat every 15s, or intermediaries close this.
                    kind = await asyncio.wait_for(queue.get(), timeout=15.0)
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
                    continue
                yield f"data: {kind}\n\n"
                if kind == live_play_events.GAME_OVER:
                    return
        except asyncio.CancelledError:
            return
        finally:
            live_play_events.unsubscribe(user.user_id, queue)

    return StreamingResponse(
        words(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/time-controls")
async def time_controls(user: User = Depends(get_current_user)):
    """What we offer, plus who the player is, for the lobby and search screen.

    Not in the guard's allowlist on purpose: it is only needed before a game
    starts, so it must not be reachable during one.

    `me` is here rather than in /state because /state is polled every 1.5s and
    does no database work at all; this is read once when the screen mounts.
    """
    me = {}
    doc = None
    if db is not None:
        doc = await db.users.find_one(
            {"user_id": user.user_id},
            {"_id": 0, "lichess_username": 1, "lichess_rating": 1,
             "lichess_token": 1, "lichess_scopes": 1},
        )
        if doc:
            rating = doc.get("lichess_rating")
            # Ask Lichess what this account is rated NOW, rather than showing
            # the snapshot taken when the account was first connected.
            #
            # Reported live on 2026-12-01: the lobby showed a rating that was
            # not the player's Lichess rating. It was written once, by the
            # OAuth callback, and nothing ever wrote it again -- so it was
            # however many months out of date the connection was.
            #
            # Safe to do here and nowhere else: this handler runs once, when
            # the screen mounts, before any game exists. /state is polled
            # every 1.5s and must stay free of network calls.
            token = doc.get("lichess_token")
            if token:
                fresh = await play.current_rating(token)
                if fresh and fresh != rating:
                    rating = fresh
                    try:
                        await db.users.update_one(
                            {"user_id": user.user_id},
                            {"$set": {
                                "lichess_rating": fresh,
                                "lichess_rating_perf": play.RATING_PERF,
                            }},
                        )
                    except Exception as exc:
                        logger.info("live lobby: could not store the rating: %s", exc)
            me = {
                "username": doc.get("lichess_username"),
                "rating": rating,
                # Which rating this is. Lichess gives a player a separate
                # number per pool, so a bare figure on its own invites "that
                # is not my rating" even when it is the right one for the
                # games this screen offers.
                "perf": play.RATING_PERF,
            }
    blocker = play_blocker(doc) if doc else {
        "reason": "lichess_not_connected",
        "message": (
            "Games against people are played on Lichess, so you need a free "
            "Lichess account. It takes a minute, and the games come straight "
            "back here for your review."
        ),
    }
    return {
        "options": list(play.TIME_CONTROLS.keys()),
        "default": play.DEFAULT_TIME_CONTROL,
        "default_rated": play.DEFAULT_RATED,
        "me": me,
        "can_play": blocker is None,
        "blocker": blocker,
        "note": (
            "Lichess allows Rapid and slower for games played through other "
            "apps, so these are the three we offer."
        ),
    }


@router.post("/seek")
async def live_seek(
    time_control: str = Body(play.DEFAULT_TIME_CONTROL, embed=True),
    rated: bool = Body(play.DEFAULT_RATED, embed=True),
    user: User = Depends(get_current_user),
):
    """Join the Lichess pool and wait for a human opponent."""
    doc = await _user_doc(user)
    token = _token_or_reconnect(doc)
    try:
        seek = await play.start_seek(db, user.user_id, token, time_control, rated)
    except LichessPlayError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {
        "seeking": True,
        "time_control": seek.time_control,
        "rated": seek.rated,
        "message": "Looking for an opponent on Lichess…",
    }


@router.post("/start")
async def live_start(
    time_control: str = Body(play.DEFAULT_TIME_CONTROL, embed=True),
    rated: bool = Body(play.DEFAULT_RATED, embed=True),
    user: User = Depends(get_current_user),
):
    """Alias for /seek, kept because the allowlist names both.

    The client calls whichever reads better in its own flow; starting a game
    and seeking one are the same act in a pool pairing.
    """
    return await live_seek(time_control=time_control, rated=rated, user=user)


@router.post("/seek/cancel")
async def live_seek_cancel(user: User = Depends(get_current_user)):
    await play.cancel_seek(user.user_id)
    return {"seeking": False}


@router.post("/move")
async def live_move(
    uci: str = Body(..., embed=True),
    user: User = Depends(get_current_user),
):
    """Relay our player's own move to Lichess. Nothing is suggested here."""
    doc = await _user_doc(user)
    token = _token_or_reconnect(doc)
    uci = (uci or "").strip()
    if not (4 <= len(uci) <= 5) or not uci.isalnum():
        raise HTTPException(status_code=400, detail="That is not a move.")
    try:
        await play.play_move(user.user_id, token, uci)
    except LichessPlayError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    game = play.current_game(user.user_id)
    return {"ok": True, "game": game.as_payload() if game else None}


@router.post("/resign")
async def live_resign(user: User = Depends(get_current_user)):
    doc = await _user_doc(user)
    token = _token_or_reconnect(doc)
    try:
        await play.resign(user.user_id, token)
    except LichessPlayError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True}


@router.post("/abort")
async def live_abort(user: User = Depends(get_current_user)):
    """Only legal in the first moves; Lichess decides, and we relay its answer."""
    doc = await _user_doc(user)
    token = _token_or_reconnect(doc)
    try:
        await play.abort(user.user_id, token)
    except LichessPlayError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True}


@router.post("/draw")
async def live_draw(
    accept: bool = Body(True, embed=True),
    user: User = Depends(get_current_user),
):
    """Offer or accept a draw (accept=false declines a pending offer)."""
    doc = await _user_doc(user)
    token = _token_or_reconnect(doc)
    try:
        await play.handle_draw(user.user_id, token, accept)
    except LichessPlayError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True}


@router.post("/takeback")
async def live_takeback(
    accept: bool = Body(True, embed=True),
    user: User = Depends(get_current_user),
):
    """Answer the opponent's takeback proposal. We never propose one."""
    doc = await _user_doc(user)
    token = _token_or_reconnect(doc)
    try:
        await play.handle_takeback(user.user_id, token, accept)
    except LichessPlayError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True}


@router.post("/claim-victory")
async def live_claim_victory(user: User = Depends(get_current_user)):
    """The opponent left and the wait is over. Lichess has the final say."""
    doc = await _user_doc(user)
    token = _token_or_reconnect(doc)
    try:
        await play.claim_victory(user.user_id, token)
    except LichessPlayError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    return {"ok": True}


def _first_words(user_id: str, lichess_game_id: str):
    """What the coach says the instant the game ends, or None.

    Served from HERE and not from /live/state on purpose. /live/state is on
    the guard's allowlist, so it is reachable while a game is live; this route
    is deliberately not, so a sentence about the game cannot reach a player
    mid-game even if someone later wires it wrongly. That is the same
    structural rule the review itself lives under.

    The finished game is still in memory, so this needs no database and no
    network and is ready on the first ask. After a restart, or once the
    student has pressed New game, it is gone and we simply say nothing: the
    card has its result either way.
    """
    try:
        game = play.current_game(user_id)
        if game is None or game.game_id != lichess_game_id or not game.finished:
            return None
        return game_end_first_words.first_words(
            status=game.status,
            winner=game.winner,
            our_color=game.color,
            initial_fen=game.initial_fen,
            moves=game.moves,
        )
    except Exception:  # noqa: BLE001 - words are never worth an error here
        logger.exception("live play: could not put first words together")
        return None


@router.get("/review/{lichess_game_id}")
async def live_review(
    lichess_game_id: str,
    user: User = Depends(get_current_user),
):
    """Where did the game we just played end up in our own library?

    This is what makes the sealed panel real. It is deliberately **not** in the
    guard's allowlist, so it cannot be reached while the game is live -- the
    panel stays sealed by the same structural rule as everything else, not by
    the frontend choosing to be polite. After `/finish` the guard is off and
    this answers.

    Returns the id only. The review itself is rendered by the existing
    `/game/:gameId` page, which is the one place that knows how.
    """
    if db is None:
        raise HTTPException(status_code=503, detail="Database not ready")
    fields = {"_id": 0, "game_id": 1, "is_analyzed": 1}
    # A copy that is READ comes before a copy that is merely ours.
    #
    # Measured on one real game, 2026-12-23. It ended at 07:53:53, and four
    # copies of it existed -- one per ChessGuru account sharing that player's
    # Lichess handle:
    #   account A  imported 07:53:55  analysed 07:54:45
    #   account B  imported 07:56:26  analysed 07:57:04   <- the caller
    #   account C  imported 07:56:49  analysed 07:57:51
    #   account D  imported 08:23:50  analysed 08:24:34
    # Taking the caller's own copy first meant that at 07:56:26 this route
    # could answer "not read yet" using a copy that had just arrived, while a
    # fully read copy of the same game had been sitting there since 07:54:45 --
    # i.e. the answer could go from ready BACK to not-ready, which on screen is
    # a review button that appears and then vanishes.
    #
    # The sibling branch below also used an unsorted find_one over four
    # candidates, so which copy it returned was whatever the scan reached
    # first: an unread one was as likely as a read one.
    game = await db.games.find_one(
        {"user_id": user.user_id, "platform_game_id": lichess_game_id,
         "is_analyzed": True},
        fields,
    )
    if not game:
        game = await db.games.find_one(
            {"user_id": user.user_id, "platform_game_id": lichess_game_id}, fields
        )
    if not game or not game.get("is_analyzed"):
        # One Lichess account can be connected to more than one ChessGuru
        # account, and the instant-review watcher syncs only the first user row
        # it finds for a handle.
        #
        # Measured on the first real game, 2026-11-25 (HAoRXstt): the watcher
        # fired 6s after the game ended and filed an analysed copy under a
        # SECOND account at 17:01:06, while the player's own account did not
        # get its copy until the routine sync at 17:05:24. Both accounts are
        # linked to the same Lichess handle.
        #
        # So this is not "the review never appears" -- the caller own copy does
        # arrive and is preferred above. It is five minutes of "picking your
        # game up..." while an analysed copy of the very same game already
        # exists. Matching on the connected Lichess handle closes that gap, and
        # it cannot reach anyone else games: it is the same human on the same
        # Lichess account, which is exactly who played this game.
        me = await db.users.find_one(
            {"user_id": user.user_id}, {"_id": 0, "lichess_username": 1}
        )
        handle = ((me or {}).get("lichess_username") or "").strip()
        if handle:
            siblings = await db.users.distinct(
                "user_id",
                {"lichess_username": {"$regex": f"^{re.escape(handle)}$", "$options": "i"}},
            )
            if siblings:
                # A read copy first, whoever holds it. Only if there is none
                # do we fall back to any copy at all -- and even then we keep
                # a copy we already had rather than trading it for another
                # unread one, so the answer can only ever move forwards.
                sibling = await db.games.find_one(
                    {"user_id": {"$in": siblings},
                     "platform_game_id": lichess_game_id,
                     "is_analyzed": True},
                    fields,
                )
                if sibling is None and game is None:
                    sibling = await db.games.find_one(
                        {"user_id": {"$in": siblings},
                         "platform_game_id": lichess_game_id},
                        fields,
                    )
                if sibling is not None:
                    game = sibling
    said = _first_words(user.user_id, lichess_game_id)
    if not game:
        # The watcher imports a finished Lichess game within seconds, but
        # "not yet" is a normal answer here, not an error.
        return {"ready": False, "imported": False, "first_words": said}
    return {
        "first_words": said,
        "ready": bool(game.get("is_analyzed")),
        "imported": True,
        "game_id": game.get("game_id"),
        "review_url": f"/game/{game.get('game_id')}",
    }


@router.post("/finish")
async def live_finish(user: User = Depends(get_current_user)):
    """Leave the finished game and hand the player back to the rest of the app.

    This is what releases the guard from the client's side. It refuses while the
    game is still playable, because that is the one request that would let
    somebody open an evaluation mid-game: resign or finish first.
    """
    game = play.current_game(user.user_id)
    if game and not game.finished:
        raise HTTPException(
            status_code=409,
            detail=(
                "Your game is still live on Lichess. Finish or resign it first — "
                "your review opens the moment it ends."
            ),
        )
    game_id: Optional[str] = game.game_id if game else None
    await play.forget(db, user.user_id)
    return {"ok": True, "finished_game_id": game_id}
