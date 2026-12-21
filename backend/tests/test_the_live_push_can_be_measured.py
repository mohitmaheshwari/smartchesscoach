"""The live push leaves a trace, so its latency can be read after the game.

Asked for by the coordinator, 21 Dec, after the 110-answer run work: the live
Lichess game lives in the in-memory `_GAMES` dict, `last_event_at` is
overwritten on every event and nothing is written to Mongo, so once a game is
over there is nothing left to answer "how long did the push take". Two log
lines, a pair matched on (game, ply):

  live play: nudge board game=OEYmt1cv ply=24 mono=1234.567   <- Lichess told us
  live play: served      game=OEYmt1cv ply=24 mono=1234.602   <- browser got it

Subtracting the two `mono=` stamps is the latency. Both carry a COUNT of
plies and never the moves, because no board content may reach a player's
surface during a live game.
"""

import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from routes import live_play  # noqa: E402
from services import lichess_board_play as play  # noqa: E402


class _Game:
    def __init__(self, moves="e2e4 e7e5 g1f3", finished=False):
        self.game_id = "OEYmt1cv"
        self.moves = moves
        self.finished = finished


def test_a_new_ply_is_logged_once_and_a_repeat_poll_is_not(caplog):
    live_play._SERVED_PLY.pop("u1", None)
    with caplog.at_level(logging.INFO, logger=live_play.logger.name):
        live_play._log_a_new_ply("u1", _Game())
        live_play._log_a_new_ply("u1", _Game())          # the 1.5s backstop poll
    served = [r for r in caplog.records if "served" in r.getMessage()]
    assert len(served) == 1, [r.getMessage() for r in served]
    assert "ply=3" in served[0].getMessage()
    assert "game=OEYmt1cv" in served[0].getMessage()


def test_the_next_ply_is_logged_again(caplog):
    live_play._SERVED_PLY.pop("u2", None)
    with caplog.at_level(logging.INFO, logger=live_play.logger.name):
        live_play._log_a_new_ply("u2", _Game())
        live_play._log_a_new_ply("u2", _Game(moves="e2e4 e7e5 g1f3 b8c6"))
    served = [r.getMessage() for r in caplog.records if "served" in r.getMessage()]
    assert len(served) == 2, served
    assert "ply=3" in served[0] and "ply=4" in served[1]


def test_neither_line_carries_a_move(caplog):
    live_play._SERVED_PLY.pop("u3", None)
    with caplog.at_level(logging.INFO, logger=live_play.logger.name):
        live_play._log_a_new_ply("u3", _Game())
    for record in caplog.records:
        said = record.getMessage()
        for move in ("e2e4", "e7e5", "g1f3"):
            assert move not in said, said


def test_a_finished_game_stops_being_tracked(caplog):
    live_play._SERVED_PLY.pop("u4", None)
    with caplog.at_level(logging.INFO, logger=live_play.logger.name):
        live_play._log_a_new_ply("u4", _Game(finished=True))
    assert "u4" not in live_play._SERVED_PLY


def test_a_broken_game_object_never_breaks_the_board():
    # Logging is not allowed to be the thing that stops a live game.
    live_play._log_a_new_ply("u5", object())


def test_the_nudge_logs_the_pair_and_still_publishes(caplog, monkeypatch):
    published = []
    import services.live_play_events as events
    monkeypatch.setattr(events, "publish",
                        lambda user_id, kind: published.append((user_id, kind)))
    monkeypatch.setitem(play._GAMES, "u6", _Game())
    with caplog.at_level(logging.INFO, logger=play.logger.name):
        play._nudge("u6", "board")
    said = [r.getMessage() for r in caplog.records if "nudge" in r.getMessage()]
    assert len(said) == 1, said
    assert "game=OEYmt1cv" in said[0] and "ply=3" in said[0] and "mono=" in said[0]
    assert "e2e4" not in said[0]
    assert published == [("u6", "board")], published


def test_the_nudge_still_publishes_with_no_game_in_memory(caplog, monkeypatch):
    published = []
    import services.live_play_events as events
    monkeypatch.setattr(events, "publish",
                        lambda user_id, kind: published.append((user_id, kind)))
    play._GAMES.pop("u7", None)
    play._nudge("u7", "over")
    assert published == [("u7", "over")], published
