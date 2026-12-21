"""The board hears about the opponent's move instead of waiting for a poll.

The live room learned that the opponent had moved from a 1.5 second poll, so
the board a student plays on could sit more than a second behind the real
game, clocks included. It is also why a premove would be worthless: a premove
that fires 1.5s after their move is not a premove.

The rule this must not break: nothing engine-derived may reach a player during
a live Lichess game. So the push carries NO game content at all -- one word,
"it moved" or "it is over" -- and the browser asks /live/state for the
position exactly as the poll does.
"""
import asyncio

import pytest

from services import live_play_events as events
from services import lichess_board_play as play
from services import live_play_guard as guard


PLAYER = "u_push"


@pytest.fixture(autouse=True)
def clean():
    events._watchers.clear()
    play._GAMES.clear()
    yield
    events._watchers.clear()
    play._GAMES.clear()


# --------------------------------------------------------- what it carries

def test_it_can_only_ever_say_two_things():
    """The guarantee is in the publisher, not in the good intentions of
    whoever edits the caller next."""
    with pytest.raises(ValueError):
        events.publish(PLAYER, "e2e4")
    with pytest.raises(ValueError):
        events.publish(PLAYER, '{"fen": "rnbq..."}')
    with pytest.raises(ValueError):
        events.publish(PLAYER, "white is winning")


def test_the_two_things_it_says_contain_no_chess():
    for word in (events.BOARD_CHANGED, events.GAME_OVER):
        assert word.isalpha() and len(word) <= 8
        # No square, no piece, no number can hide in these.
        assert not any(ch.isdigit() for ch in word)


# ------------------------------------------------------------ the delivery

def test_a_watching_room_is_told_the_board_moved():
    queue = events.subscribe(PLAYER)
    events.publish(PLAYER, events.BOARD_CHANGED)
    assert queue.get_nowait() == events.BOARD_CHANGED


def test_two_tabs_both_hear_it():
    """One queue would deliver a move to whichever tab read first."""
    one, two = events.subscribe(PLAYER), events.subscribe(PLAYER)
    events.publish(PLAYER, events.BOARD_CHANGED)
    assert one.get_nowait() == events.BOARD_CHANGED
    assert two.get_nowait() == events.BOARD_CHANGED


def test_nobody_elses_room_hears_it():
    mine = events.subscribe(PLAYER)
    theirs = events.subscribe("someone_else")
    events.publish(PLAYER, events.BOARD_CHANGED)
    assert mine.get_nowait() == events.BOARD_CHANGED
    assert theirs.empty(), "a student's game must not reach another student"


def test_a_room_that_closed_is_forgotten():
    queue = events.subscribe(PLAYER)
    events.unsubscribe(PLAYER, queue)
    assert events.watcher_count(PLAYER) == 0
    events.publish(PLAYER, events.BOARD_CHANGED)  # must not raise


def test_a_browser_that_stopped_reading_cannot_stall_the_game():
    """The nudge is sent from inside the Lichess stream. A full queue must
    never block it -- the poll behind it catches that browser up anyway."""
    queue = events.subscribe(PLAYER)
    for _ in range(events.QUEUE_DEPTH + 5):
        events.publish(PLAYER, events.BOARD_CHANGED)
    assert queue.qsize() == events.QUEUE_DEPTH


def test_publishing_with_nobody_watching_is_fine():
    events.publish(PLAYER, events.BOARD_CHANGED)
    assert events.watcher_count(PLAYER) == 0


# ------------------------------------------------- wired to the real stream

@pytest.mark.asyncio
async def test_the_game_stream_nudges_the_room(monkeypatch):
    """What the student actually feels: their opponent moves, and the room is
    told at once rather than up to 1.5s later."""
    play._GAMES[PLAYER] = play.LiveGame(
        user_id=PLAYER, game_id="g1", color="white", initial_fen="startpos",
    )
    queue = events.subscribe(PLAYER)

    sent = []

    class _Response:
        status_code = 200

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return False

        async def aiter_lines(self):
            for line in sent:
                yield line

    class _Client:
        def __init__(self, *_a, **_k):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_a):
            return False

        def stream(self, *_a, **_k):
            return _Response()

    import httpx
    monkeypatch.setattr(httpx, "AsyncClient", _Client)
    sent.append('{"type":"gameState","moves":"e2e4 e7e5","status":"started"}')

    await play._run_game_stream(None, PLAYER, "tok", "g1")

    assert queue.get_nowait() == events.BOARD_CHANGED
    assert play._GAMES[PLAYER].moves == "e2e4 e7e5"


# ------------------------------------------------------------- the guard

def test_the_push_is_reachable_during_a_live_game():
    """If the guard blocked this, it would be dead exactly when it is needed."""
    assert not guard.is_blocked_during_live_game("/api/coach/play/live/events")


def test_it_is_listed_with_the_paths_that_are_counted():
    """It belongs in the capped, hand-read list -- it is a path a player
    reaches mid-game -- not in the no-chess list, which cannot raise that cap.
    """
    assert "/api/coach/play/live/events" in guard.PLAY_ALLOWLIST
    assert "/api/coach/play/live/events" not in guard.NO_CHESS_ALLOWLIST


def test_a_coaching_path_is_still_refused():
    """The control: the guard still does its job with the new entry in."""
    assert guard.is_blocked_during_live_game("/api/coach/play/move-feedback/x")
    assert guard.is_blocked_during_live_game("/api/lab-coach-pick")
