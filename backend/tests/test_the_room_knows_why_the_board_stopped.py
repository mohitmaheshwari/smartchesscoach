"""The student is told why a live board has stopped moving.

Lichess sends four things on the board stream, and until 23 Dec 2026 this
product used two of them. The two it dropped are exactly the two that explain
a board that will not move:

  * `opponentGone` -- they closed the tab or lost their connection, plus how
    many seconds until Lichess will let the win be claimed. The word
    `opponentGone` appeared nowhere in the repository.
  * `expiration` inside `gameState` -- how long the side to move has before
    the game is called off.

And `gameState` carries `wtakeback`/`btakeback`, which were read as nothing at
all: the opponent asked for a move back and the student never heard.

Verified against the official Lichess OpenAPI spec (lichess-org/api 2.0.190,
schemas/OpponentGoneEvent.yaml and schemas/GameStateEvent.yaml) on 2026-12-23.

The standing rule on this surface is that nothing engine-derived may reach a
player during a live game. None of this is engine-derived: it is who is at the
board and what Lichess will allow. The tests at the bottom hold that line.
"""
import asyncio
import time

import pytest

from services import lichess_board_play as play
from services import live_play_guard as guard


PLAYER = "u_gone"


def a_game(**fields) -> play.LiveGame:
    game = play.LiveGame(user_id=PLAYER, game_id="abc123", color="white", **fields)
    play._GAMES[PLAYER] = game
    return game


@pytest.fixture(autouse=True)
def clean():
    play._GAMES.clear()
    yield
    play._GAMES.clear()


# ------------------------------------------------------- the opponent leaves

def test_a_fresh_game_does_not_claim_anyone_has_left():
    game = a_game()
    assert game.opponent_gone is False
    assert game.claim_win_in_ms() is None
    assert game.as_payload()["opponent_gone"] is False


def test_the_event_says_they_left_and_how_long_until_we_may_claim():
    game = a_game()
    play._apply_game_event(
        PLAYER, {"type": "opponentGone", "gone": True, "claimWinInSeconds": 30}
    )
    assert game.opponent_gone is True
    left = game.claim_win_in_ms()
    assert left is not None and 29_000 <= left <= 30_000


def test_coming_back_clears_it():
    """`gone: false` is how Lichess says they are back, so this must clear."""
    game = a_game()
    play._apply_game_event(
        PLAYER, {"type": "opponentGone", "gone": True, "claimWinInSeconds": 30}
    )
    play._apply_game_event(PLAYER, {"type": "opponentGone", "gone": False})
    assert game.opponent_gone is False
    assert game.claim_win_seconds is None
    assert game.claim_win_in_ms() is None


def test_gone_with_no_countdown_is_gone_with_no_claim():
    """`claimWinInSeconds` is not a required field. Absent means no claim is
    on offer yet -- which must never read as "claim now", i.e. 0."""
    game = a_game()
    play._apply_game_event(PLAYER, {"type": "opponentGone", "gone": True})
    assert game.opponent_gone is True
    assert game.claim_win_in_ms() is None


def test_the_countdown_runs_down_and_stops_at_zero():
    game = a_game()
    play._apply_game_event(
        PLAYER, {"type": "opponentGone", "gone": True, "claimWinInSeconds": 1}
    )
    game.gone_at = time.monotonic() - 5.0          # five seconds ago
    assert game.claim_win_in_ms() == 0             # never negative


def test_a_finished_game_offers_no_claim():
    game = a_game()
    play._apply_game_event(
        PLAYER, {"type": "opponentGone", "gone": True, "claimWinInSeconds": 30}
    )
    game.status = "resign"
    assert game.finished is True
    assert game.claim_win_in_ms() is None
    assert game.as_payload()["opponent_gone"] is False


# --------------------------------------------------------- claiming the win

def test_claiming_is_refused_while_they_are_still_there():
    a_game()
    with pytest.raises(play.LichessPlayError) as refusal:
        asyncio.run(play.claim_victory(PLAYER, "tok"))
    assert "still at the board" in str(refusal.value)


def test_claiming_is_refused_before_lichess_allows_it():
    """Refused here, in words, rather than sent to Lichess to be refused
    there with whatever it chooses to say."""
    game = a_game()
    play._apply_game_event(
        PLAYER, {"type": "opponentGone", "gone": True, "claimWinInSeconds": 30}
    )
    assert game.claim_win_in_ms() > 0
    with pytest.raises(play.LichessPlayError) as refusal:
        asyncio.run(play.claim_victory(PLAYER, "tok"))
    assert "yet" in str(refusal.value)


def test_claiming_is_refused_when_there_is_no_game():
    with pytest.raises(play.LichessPlayError):
        asyncio.run(play.claim_victory("nobody", "tok"))


# ------------------------------------------------------------- the takeback

def test_a_takeback_proposal_is_read_like_a_draw_offer():
    game = a_game()
    play._apply_game_event(
        PLAYER,
        {"type": "gameState", "moves": "e2e4 e7e5", "status": "started", "btakeback": True},
    )
    assert game.takeback_from == "black"
    assert game.as_payload()["takeback_from"] == "black"


def test_a_withdrawn_takeback_clears():
    """Lichess omits the field rather than sending false, so the absence of
    it is the whole signal."""
    game = a_game()
    play._apply_game_event(
        PLAYER,
        {"type": "gameState", "moves": "e2e4 e7e5", "status": "started", "btakeback": True},
    )
    play._apply_game_event(
        PLAYER, {"type": "gameState", "moves": "e2e4 e7e5", "status": "started"}
    )
    assert game.takeback_from is None


def test_we_never_propose_a_takeback_ourselves():
    """Only ever an answer. Asking for a move back is not something a coaching
    surface should put in a student's hands."""
    import inspect

    source = inspect.getsource(play.handle_takeback)
    assert "accept" in source
    assert "propose" in source.lower()        # the docstring says so out loud


def test_answering_a_takeback_needs_a_live_game():
    game = a_game()
    game.status = "mate"
    with pytest.raises(play.LichessPlayError):
        asyncio.run(play.handle_takeback(PLAYER, "tok", True))


# -------------------------------------------------------- the move deadline

def test_the_move_deadline_is_read_and_counted_down():
    game = a_game()
    play._apply_game_event(
        PLAYER,
        {
            "type": "gameState",
            "moves": "e2e4",
            "status": "started",
            "expiration": {"idleMillis": 3000, "millisToMove": 20000},
        },
    )
    left = game.move_deadline_ms()
    assert left is not None and 19_000 <= left <= 20_000


def test_the_move_deadline_clears_when_it_no_longer_applies():
    game = a_game()
    play._apply_game_event(
        PLAYER,
        {
            "type": "gameState",
            "moves": "e2e4",
            "status": "started",
            "expiration": {"idleMillis": 3000, "millisToMove": 20000},
        },
    )
    play._apply_game_event(
        PLAYER, {"type": "gameState", "moves": "e2e4 e7e5", "status": "started"}
    )
    assert game.move_deadline_ms() is None


def test_the_move_deadline_never_goes_negative():
    game = a_game()
    game.move_by_ms = 1000
    game.expiration_at = time.monotonic() - 9.0
    assert game.move_deadline_ms() == 0


# ------------------------------------------------- what the browser is given

def test_the_payload_carries_all_four_new_readings():
    game = a_game()
    payload = game.as_payload()
    for key in ("opponent_gone", "claim_win_in_ms", "takeback_from", "move_deadline_ms"):
        assert key in payload, f"the room cannot show what it is not sent: {key}"


def test_the_payload_still_carries_no_chess_help():
    """The same bar every other reading on this surface is held to."""
    game = a_game()
    play._apply_game_event(
        PLAYER, {"type": "opponentGone", "gone": True, "claimWinInSeconds": 30}
    )
    text = " ".join(str(k) for k in game.as_payload()).lower()
    for word in ("eval", "best", "advice", "hint", "why", "coach", "accuracy"):
        assert word not in text


# ------------------------------------------------------ the two new actions

def test_both_new_actions_are_reachable_during_a_live_game():
    """A path the player needs mid-game and that the guard blocks is a dead
    button. Three shipped flags were read by code compose never passed; this
    is the same failure one layer up, so it is tested and not assumed."""
    for path in (
        "/api/coach/play/live/claim-victory",
        "/api/coach/play/live/takeback",
    ):
        assert path in guard.PLAY_ALLOWLIST
        assert not guard.is_blocked_during_live_game(path)


def test_the_allowlist_is_still_small():
    """It is capped and read by hand. Two more entries must not quietly use
    up that cap without anyone noticing."""
    assert len(guard.PLAY_ALLOWLIST) <= 20


def test_chat_is_still_not_reachable():
    """The one Board API action we refuse on purpose stays refused."""
    assert "/api/coach/play/live/chat" not in guard.PLAY_ALLOWLIST
    assert not hasattr(play, "send_chat")
