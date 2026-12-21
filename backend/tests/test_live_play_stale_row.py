"""A live-game mark that outlived its game must come off by itself.

Mohit, 21 Dec: his own account was refused every page, sign-in included,
with "Your game is live, so the coach is quiet". The Lichess game had been
aborted. After a restart the guard reloaded the durable "playing" row, but the
game stream lives only in the old process, so nothing was left to finish it,
and resign/abort answered "There is no game in progress". The row was closed
by hand at 09:51 UTC; his pages were still refused at 09:55, because the
in-process set still held him.

Two fixes, both fail closed:
1. A player in the set is freed when the durable row is already closed.
2. A "playing" row this process does not follow is closed once Lichess says
   the game is over; any doubt (network error, still playable) keeps it on.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from services import lichess_board_play as play  # noqa: E402
from services import live_play_guard as guard  # noqa: E402
from tests.test_live_play_guard_behaviour import (  # noqa: E402
    BLOCKED_PATH,
    PLAYER,
    FakeCursor,
    FakeSessions,
    call,
)


class HonestLivePlay:
    """db.lichess_live_play, matching every key in the query like Mongo does."""

    def __init__(self, rows):
        self.rows = {r["user_id"]: dict(r) for r in rows}
        self.find_one_throws = False

    @staticmethod
    def _match(row, query):
        return all(row.get(k) == v for k, v in query.items())

    async def find_one(self, query, _projection=None):
        if self.find_one_throws:
            raise RuntimeError("mongo blip")
        return next((r for r in self.rows.values() if self._match(r, query)), None)

    def find(self, query, _projection=None):
        return FakeCursor([r for r in self.rows.values() if self._match(r, query)])

    async def update_one(self, query, update, upsert=False):
        uid = query.get("user_id")
        row = self.rows.setdefault(uid, {"user_id": uid})
        row.update(update.get("$set", {}))


class Db:
    def __init__(self, rows):
        self.user_sessions = FakeSessions({"tok-player": PLAYER})
        self.live = HonestLivePlay(rows)

    def __getitem__(self, name):
        assert name == guard.COLLECTION
        return self.live


@pytest.fixture(autouse=True)
def clean_state():
    guard._LIVE_PLAYERS.clear()
    guard.set_db_provider(None)
    guard._mark_state_known()
    play._GAMES.clear()
    yield
    guard._LIVE_PLAYERS.clear()
    guard.set_db_provider(None)
    guard._mark_state_known()
    play._GAMES.clear()


def _arm(rows):
    db = Db(rows)
    guard.set_db_provider(lambda: db)
    guard._LIVE_PLAYERS.add(PLAYER)
    return db


# ------------------------------------------------ 1. the row is the truth

def test_a_row_closed_elsewhere_frees_the_player_on_the_next_request():
    _arm([{"user_id": PLAYER, "status": "finished"}])
    spy, status, _ = call(BLOCKED_PATH, token="tok-player")
    assert spy.called and status == 200, "a closed row still locked the player out"
    assert PLAYER not in guard._LIVE_PLAYERS


def test_a_playing_row_still_refuses():
    _arm([{"user_id": PLAYER, "status": "playing"}])
    spy, status, _ = call(BLOCKED_PATH, token="tok-player")
    assert not spy.called and status == 403


def test_no_row_yet_keeps_the_guard_on():
    """register_live_game adds to the set before it writes the row."""
    _arm([])
    spy, status, _ = call(BLOCKED_PATH, token="tok-player")
    assert not spy.called and status == 403


def test_a_db_blip_keeps_the_guard_on():
    db = _arm([{"user_id": PLAYER, "status": "finished"}])
    db.live.find_one_throws = True
    assert asyncio.run(guard.user_has_live_lichess_game(db, PLAYER)) is True


# ------------------------------------- 2. a row no stream will ever finish

def _status(word):
    async def fake(game_id):
        fake.asked.append(game_id)
        return word
    fake.asked = []
    return fake


def test_an_aborted_game_with_no_stream_is_closed(monkeypatch):
    db = _arm([{"user_id": PLAYER, "status": "playing", "lichess_game_id": "DgxkOvcS"}])
    monkeypatch.setattr(play, "lichess_game_status", _status("aborted"))
    assert asyncio.run(play.reap_stale_live_rows(db)) == 1
    row = db.live.rows[PLAYER]
    assert row["status"] == "finished"
    assert row["finished_by"] == "stale row, lichess says aborted"
    assert PLAYER not in guard._LIVE_PLAYERS
    spy, status, _ = call(BLOCKED_PATH, token="tok-player")
    assert spy.called and status == 200


@pytest.mark.parametrize("word", ["started", "created", None])
def test_a_game_still_on_or_unknown_is_kept(monkeypatch, word):
    db = _arm([{"user_id": PLAYER, "status": "playing", "lichess_game_id": "abc12345"}])
    monkeypatch.setattr(play, "lichess_game_status", _status(word))
    assert asyncio.run(play.reap_stale_live_rows(db)) == 0
    assert db.live.rows[PLAYER]["status"] == "playing"
    assert PLAYER in guard._LIVE_PLAYERS


def test_a_game_this_process_follows_is_left_to_its_stream(monkeypatch):
    db = _arm([{"user_id": PLAYER, "status": "playing", "lichess_game_id": "abc12345"}])
    play._GAMES[PLAYER] = object()
    fake = _status("aborted")
    monkeypatch.setattr(play, "lichess_game_status", fake)
    assert asyncio.run(play.reap_stale_live_rows(db)) == 0
    assert fake.asked == [], "asked Lichess about a game the live stream owns"
    assert db.live.rows[PLAYER]["status"] == "playing"
