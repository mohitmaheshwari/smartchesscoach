"""A nudge to the browser when a live Lichess game changes.

Why this exists: the live room learned that the opponent had moved from a
1.5 second poll, so the board a student is playing on could sit more than a
second behind the real game -- clocks included. That is bad on its own, and it
makes a premove worthless: a premove that fires 1.5s after their move is not
a premove.

What it carries: NOTHING about the game. The event is one word -- the board
changed, or the game is over -- and the browser then asks /live/state for the
position exactly as it does today. That is deliberate. The one hard rule on
this surface is that no engine or coaching content may reach a player during a
live Lichess game, and a channel that carries no game content at all cannot
break it, whatever anyone later writes into it.

Built on the same shape as the coach-game stream in routes/coach_play.py:1589
-- a queue per subscriber, a heartbeat so intermediaries do not close it, and
a poll still running behind it as a safety net.
"""
from __future__ import annotations

import asyncio
import logging
from typing import Dict, Set

logger = logging.getLogger(__name__)

# The only two things we ever say. Anything else would be game content.
BOARD_CHANGED = "board"
GAME_OVER = "over"

# user_id -> the queues of everyone watching that user's game. A set, because
# the same student can have the room open in two tabs, and a move has to reach
# both: a single queue would deliver it to whichever tab read first.
_watchers: Dict[str, Set["asyncio.Queue[str]"]] = {}

# A queue that is full is a browser that has stopped reading. Dropping its
# nudge is correct and costs nothing: the 1.5s poll behind it still catches up,
# which is the whole reason the poll stays.
QUEUE_DEPTH = 8


def subscribe(user_id: str) -> "asyncio.Queue[str]":
    queue: "asyncio.Queue[str]" = asyncio.Queue(maxsize=QUEUE_DEPTH)
    _watchers.setdefault(user_id, set()).add(queue)
    return queue


def unsubscribe(user_id: str, queue: "asyncio.Queue[str]") -> None:
    watching = _watchers.get(user_id)
    if not watching:
        return
    watching.discard(queue)
    if not watching:
        _watchers.pop(user_id, None)


def publish(user_id: str, kind: str) -> None:
    """Tell every open room for this user that something moved.

    Raises ValueError on any word but the two above -- that is the point of
    this function, and it is deliberately the one thing here that CAN raise:
    a caller trying to push game content down this channel is a bug to stop
    at the keyboard, not to deliver.

    Past that check it never raises and never waits. This is called from
    inside the Lichess game stream, and a browser that has gone away must not
    be able to slow down, or stop, the loop that keeps the board true.
    """
    if kind not in (BOARD_CHANGED, GAME_OVER):
        raise ValueError(f"live play events carry no game content: {kind!r}")
    for queue in list(_watchers.get(user_id) or ()):
        try:
            queue.put_nowait(kind)
        except asyncio.QueueFull:
            logger.debug("live play events: a watcher of %s is not reading", user_id)
        except Exception as exc:  # noqa: BLE001 - never break the game stream
            logger.info("live play events: could not nudge %s: %s", user_id, exc)


def watcher_count(user_id: str) -> int:
    """How many rooms are open for this user. For tests and logging."""
    return len(_watchers.get(user_id) or ())
