"""The clock on our board must be Lichess's clock, running.

Lichess sends a clock reading with each board update and nothing in between.
Two things therefore have to come out of this module, and neither of them is
the remaining time on its own:

  * **how stale the reading is** (`clock_age_ms`), so the browser can subtract
    the wait instead of drawing a number that was true a poll ago;
  * **whose clock is running** (`ticking`), because the browser cannot know
    that -- it does not know whether our stream to Lichess is still alive.

The failure these guard against is a clock that looks live and is not: frozen
through a long think, or running the wrong player down after the stream drops.
A frozen clock in a 10+0 game is the difference between "I have time" and
flagging.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import services.lichess_board_play as play  # noqa: E402
from services.lichess_board_play import (  # noqa: E402
    NOT_A_CLOCK_MS, LiveGame, _apply_state,
)


def a_full_game_event(game: LiveGame, event: dict) -> None:
    """One `gameFull` through the real handler, which reads the game out of the
    module's own registry rather than taking it as an argument."""
    play._GAMES["u1"] = game
    try:
        play._apply_game_event("u1", event)
    finally:
        play._GAMES.pop("u1", None)


def a_game(**kw) -> LiveGame:
    base = dict(user_id="u1", game_id="g1", color="white", stream_alive=True)
    base.update(kw)
    return LiveGame(**base)


# --------------------------------------------------------------- the age


def test_a_reading_is_stamped_when_it_arrives():
    game = a_game()
    assert game.clock_age_ms() is None, "no reading yet means no age, not zero"

    _apply_state(game, {"moves": "e2e4", "wtime": 600_000, "btime": 600_000})

    age = game.clock_age_ms()
    assert age is not None
    assert age < 200, f"freshly applied reading should be ~0ms old, got {age}"


def test_the_age_grows_while_no_new_reading_arrives(monkeypatch):
    """This is the whole point: a poll three seconds later must say so."""
    import services.lichess_board_play as play

    fake = {"t": 1000.0}
    monkeypatch.setattr(play.time, "monotonic", lambda: fake["t"])

    game = a_game()
    _apply_state(game, {"moves": "e2e4", "wtime": 600_000, "btime": 600_000})
    assert game.clock_age_ms() == 0

    fake["t"] = 1003.5
    assert game.clock_age_ms() == 3500

    # A new reading resets it. Lichess's number is authoritative again.
    _apply_state(game, {"moves": "e2e4 e7e5", "wtime": 600_000, "btime": 596_500})
    assert game.clock_age_ms() == 0
    assert game.black_time_ms == 596_500


def test_a_state_without_a_clock_does_not_restamp(monkeypatch):
    """Lichess omits wtime/btime on some updates; that is not a new reading."""
    import services.lichess_board_play as play

    fake = {"t": 500.0}
    monkeypatch.setattr(play.time, "monotonic", lambda: fake["t"])

    game = a_game()
    _apply_state(game, {"moves": "e2e4", "wtime": 600_000, "btime": 600_000})
    fake["t"] = 502.0
    _apply_state(game, {"moves": "e2e4", "wdraw": True})

    assert game.clock_age_ms() == 2000, "a clockless update must not look fresh"


# ------------------------------------------------------------ who is running


def test_the_side_to_move_is_the_one_running_down():
    one = a_game(moves="e2e4")
    assert one.ticking() == "black"

    two = a_game(moves="e2e4 e7e5")
    assert two.ticking() == "white"


def test_nothing_runs_before_the_first_move():
    # Lichess's own handling of the clock before move one is not something we
    # have verified, and a clock that counts down then jumps back up on the
    # first reading reads as broken. Still, then stepping down, does not.
    assert a_game(moves="").ticking() is None


def test_nothing_runs_once_the_game_is_over():
    for status in ("mate", "resign", "outoftime", "draw", "aborted"):
        game = a_game(moves="e2e4 e7e5", status=status)
        assert game.finished
        assert game.ticking() is None, f"{status} must stop both clocks"


def test_nothing_runs_while_the_stream_is_down():
    """With no stream we do not know the position, so we do not know whose turn
    it is -- and a clock run down against the wrong player is worse than one
    that has visibly stopped."""
    game = a_game(moves="e2e4", stream_alive=False)
    assert game.ticking() is None


# ----------------------------------------------------------------- payload


def test_the_board_payload_carries_both():
    game = a_game()
    _apply_state(game, {"moves": "e2e4", "wtime": 600_000, "btime": 598_200})
    payload = game.as_payload()

    assert payload["white_time_ms"] == 600_000
    assert payload["black_time_ms"] == 598_200
    assert payload["ticking"] == "black"
    assert isinstance(payload["clock_age_ms"], int)
    # Play with Coach 2 reads it to tell a fresh result from yesterday's.
    assert payload["last_event_at"] is game.last_event_at
    # And still nothing an engine produced.
    for forbidden in ("eval", "cp_loss", "best_move", "evaluation", "caption"):
        assert forbidden not in payload


# ------------------------------------------------- a game with no clock

# Mohit, 30 December: a casual game against Stockfish level 6, created with no
# time control, drew 35791:23 and 35791:16 on the two bars. That number is
# 2147483647 ms -- the largest signed 32-bit value -- which is what Lichess puts
# in wtime/btime when there is no clock. The board must say there is no clock,
# not invent 24 days.


def test_the_sentinel_really_is_what_was_on_screen():
    """The number Mohit saw, worked back to the millisecond it came from, so a
    later reader can see this is the same bug and not a lookalike."""
    seconds = NOT_A_CLOCK_MS // 1000
    assert (seconds // 60, seconds % 60) == (35791, 23)


def test_a_clockless_reading_is_not_a_time():
    """Even with nobody having said whether this game has a clock."""
    game = a_game()
    _apply_state(game, {"moves": "e2e4", "wtime": NOT_A_CLOCK_MS, "btime": NOT_A_CLOCK_MS})

    assert game.white_time_ms is None, "35791:23 is not a clock reading"
    assert game.black_time_ms is None
    # None is what the board draws as "--:--" (clockText in LiveGameSurfaces).
    assert game.as_payload()["white_time_ms"] is None
    assert game.as_payload()["black_time_ms"] is None


def test_a_clockless_reading_leaves_no_age_behind():
    """With no reading there is nothing to be stale, and an age with no time
    beside it is how the browser's own guard gets a number to subtract."""
    game = a_game()
    _apply_state(game, {"moves": "e2e4", "wtime": NOT_A_CLOCK_MS, "btime": NOT_A_CLOCK_MS})

    assert game.clock_age_ms() is None


def test_gamefull_without_a_clock_says_so_and_every_later_reading_is_dropped():
    """The fact, read from Lichess's own shape: no `clock` object, no clock.
    This is the guard that holds whatever the time fields carry."""
    game = a_game()
    a_full_game_event(game, {
        "type": "gameFull",
        "rated": False,
        "speed": "correspondence",
        # No "clock" key at all -- a game created with no time control.
        "state": {"type": "gameState", "moves": "", "wtime": NOT_A_CLOCK_MS,
                  "btime": NOT_A_CLOCK_MS, "status": "started"},
    })
    assert game.has_clock is False
    assert game.white_time_ms is None and game.black_time_ms is None

    # Any number at all in a game we have been told has no clock is still not
    # a clock. This is the half of the guard that matters: a sentinel counted
    # down by a few seconds reads as an ordinary number, and only `has_clock`
    # catches it.
    _apply_state(game, {"moves": "e2e4 e7e5", "wtime": 600_000,
                        "btime": NOT_A_CLOCK_MS - 7_000})
    assert game.white_time_ms is None and game.black_time_ms is None


def test_nothing_ticks_in_a_game_with_no_clock():
    game = a_game(moves="e2e4", has_clock=False)
    assert game.ticking() is None
    assert game.as_payload()["ticking"] is None


def test_gamefull_with_a_clock_is_unchanged():
    """The guard must not cost a real game its clock."""
    game = a_game()
    a_full_game_event(game, {
        "type": "gameFull",
        "rated": True,
        "speed": "blitz",
        "clock": {"initial": 300_000, "increment": 3_000},
        "state": {"type": "gameState", "moves": "e2e4", "wtime": 300_000,
                  "btime": 298_400, "status": "started"},
    })
    assert game.has_clock is True
    assert game.white_time_ms == 300_000
    assert game.black_time_ms == 298_400
    assert game.ticking() == "black"
    assert game.clock_age_ms() is not None


def test_a_flagged_clock_is_still_a_reading():
    """Zero is a real number of seconds left. Only the sentinel is not."""
    game = a_game(has_clock=True)
    _apply_state(game, {"moves": "e2e4 e7e5", "wtime": 0, "btime": 1_200})

    assert game.white_time_ms == 0, "0:00 must reach the board, not vanish"
    assert game.black_time_ms == 1_200
    assert game.clock_age_ms() is not None


def test_anything_at_or_past_the_sentinel_is_refused():
    """A bound, not an equality test: 2147483647 is where a 32-bit clock stops
    counting, so at it or past it the number has stopped meaning anything."""
    for value in (NOT_A_CLOCK_MS, NOT_A_CLOCK_MS + 1, 2 ** 40):
        game = a_game()
        _apply_state(game, {"moves": "e2e4", "wtime": value, "btime": value})
        assert game.white_time_ms is None, f"{value} ms is not a clock"
    # And one millisecond below it is still a number we pass through, because
    # inventing an upper bound of our own is how a real long game loses its
    # clock.
    game = a_game()
    _apply_state(game, {"moves": "e2e4", "wtime": NOT_A_CLOCK_MS - 1,
                        "btime": NOT_A_CLOCK_MS - 1})
    assert game.white_time_ms == NOT_A_CLOCK_MS - 1


def test_the_bound_alone_does_not_catch_a_counted_down_sentinel():
    """Written down so nobody later reads the bound as the whole fix.

    If Lichess ever runs the clockless sentinel DOWN rather than resending it,
    the reading that arrives is an ordinary-looking number and this bound lets
    it through. `has_clock`, set from `gameFull`, is what actually holds -- and
    `gameFull` is the first event on the board stream, so it is set before any
    reading arrives in a real game (services/lichess_board_play._run_game_stream
    relies on that same ordering for the player's colour).
    """
    unguarded = a_game()                       # nobody has said: has_clock None
    _apply_state(unguarded, {"moves": "e2e4", "wtime": NOT_A_CLOCK_MS - 7_000,
                             "btime": NOT_A_CLOCK_MS - 7_000})
    assert unguarded.white_time_ms == NOT_A_CLOCK_MS - 7_000, (
        "the bound is a backstop, not the fix -- if this ever starts passing, "
        "the bound was widened and that choice needs its own reason"
    )

    told = a_game(has_clock=False)             # gameFull has been read
    _apply_state(told, {"moves": "e2e4", "wtime": NOT_A_CLOCK_MS - 7_000,
                        "btime": NOT_A_CLOCK_MS - 7_000})
    assert told.white_time_ms is None and told.black_time_ms is None


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
