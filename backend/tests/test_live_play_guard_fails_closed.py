"""If the startup load of live players fails, the guard must fail CLOSED.

`load_live_players_from_db` rebuilds the in-process set after a restart. If it
throws (Mongo not ready yet during a deploy), the set stays empty, and an empty
set is the middleware's fast path: every request passes with no check. A player
who was mid-game across that restart would then be served engine output, which
gets *their* Lichess account marked as an engine user.

So a failed load must put the guard in an "unknown" state: every engine path
asks the durable row per request, and any doubt (no database, a failed read)
refuses. Bystanders still get through when the database answers. A later load
that succeeds clears the unknown state and the fast path comes back.
"""

from __future__ import annotations

import asyncio
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from services import live_play_guard as guard  # noqa: E402
from tests.test_live_play_guard_behaviour import (  # noqa: E402
    BLOCKED_PATH,
    BYSTANDER,
    PLAYER,
    FakeCursor,
    FakeDb,
    call,
)


class LoadThrowsDb(FakeDb):
    """The durable rows exist, but the startup scan throws."""

    def __init__(self, tokens, playing, *, find_one_throws=False):
        super().__init__(tokens, playing)
        live = self._live
        real_find_one = live.find_one

        def boom_find(query, _projection=None):
            class Boom(FakeCursor):
                def __aiter__(self):
                    raise RuntimeError("mongo not ready")

            return Boom([])

        async def maybe_boom_find_one(query, _projection=None):
            if self.find_one_throws:
                raise RuntimeError("mongo blip")
            return await real_find_one(query, _projection)

        self.find_one_throws = find_one_throws
        live.find = boom_find
        live.find_one = maybe_boom_find_one


TOKENS = {"tok-player": PLAYER, "tok-bystander": BYSTANDER}


@pytest.fixture(autouse=True)
def clean_guard_state():
    guard._LIVE_PLAYERS.clear()
    guard.set_db_provider(None)
    guard._mark_state_known()
    yield
    guard._LIVE_PLAYERS.clear()
    guard.set_db_provider(None)
    guard._mark_state_known()


def _restart_with_failed_load(db):
    guard._LIVE_PLAYERS.clear()          # as if the process just started
    guard.set_db_provider(lambda: db)
    asyncio.run(guard.load_live_players_from_db(db))


def test_a_failed_startup_load_still_refuses_the_mid_game_player():
    db = LoadThrowsDb(TOKENS, [PLAYER])
    _restart_with_failed_load(db)
    assert guard.state_unknown(), "a failed load must leave the guard in the unknown state"

    spy, status, _ = call(BLOCKED_PATH, token="tok-player")
    assert not spy.called, "coaching reached a mid-game player after a failed startup load"
    assert status == 403


def test_a_failed_startup_load_does_not_block_a_bystander():
    db = LoadThrowsDb(TOKENS, [PLAYER])
    _restart_with_failed_load(db)

    spy, status, _ = call(BLOCKED_PATH, token="tok-bystander")
    assert spy.called and status == 200


def test_unknown_state_and_a_failed_row_read_refuses():
    db = LoadThrowsDb(TOKENS, [PLAYER], find_one_throws=True)
    _restart_with_failed_load(db)

    spy, status, _ = call(BLOCKED_PATH, token="tok-bystander")
    assert not spy.called and status == 403, "a failed read in the unknown state must refuse"


def test_unknown_state_and_no_database_refuses_a_signed_in_caller():
    db = LoadThrowsDb(TOKENS, [PLAYER])
    _restart_with_failed_load(db)
    guard.set_db_provider(lambda: None)

    spy, status, _ = call(BLOCKED_PATH, token="tok-player")
    assert not spy.called and status == 403


def test_unknown_state_still_lets_the_player_play():
    db = LoadThrowsDb(TOKENS, [PLAYER])
    _restart_with_failed_load(db)
    for path in sorted(guard.PLAY_ALLOWLIST):
        spy, status, _ = call(path, token="tok-player")
        assert spy.called and status == 200, path


def test_a_later_good_load_clears_the_unknown_state():
    bad = LoadThrowsDb(TOKENS, [PLAYER])
    _restart_with_failed_load(bad)
    assert guard.state_unknown()

    good = FakeDb(TOKENS, [PLAYER])
    guard.set_db_provider(lambda: good)
    assert asyncio.run(guard.load_live_players_from_db(good)) == 1
    assert not guard.state_unknown()

    spy, status, _ = call(BLOCKED_PATH, token="tok-player")
    assert not spy.called and status == 403


def test_the_retry_loop_keeps_trying_until_the_load_works():
    tries = {"n": 0}
    good = FakeDb(TOKENS, [PLAYER])
    bad = LoadThrowsDb(TOKENS, [PLAYER])

    def provider():
        tries["n"] += 1
        return bad if tries["n"] < 3 else good

    guard._mark_state_unknown("test")
    asyncio.run(guard.keep_loading_until_known(provider, interval_seconds=0))
    assert not guard.state_unknown()
    assert PLAYER in guard._LIVE_PLAYERS
    assert tries["n"] == 3


def test_server_startup_starts_the_retry_when_the_load_fails():
    """Structural: server.py must start the retry loop, not just log."""
    src = (BACKEND / "server.py").read_text(encoding="utf8")
    start = src.index("load_live_players_from_db")
    block = src[start:start + 1500]
    assert "keep_loading_until_known" in block
    assert "_mark_state_unknown" in block


class SessionLookupThrowsDb(LoadThrowsDb):
    """The startup scan throws, and so does every session lookup."""

    def __init__(self, tokens, playing):
        super().__init__(tokens, playing)

        class Boom:
            async def find_one(self, query, _projection=None):
                raise RuntimeError("session store down")

        self.user_sessions = Boom()


def test_unknown_state_and_a_failed_session_lookup_still_reach_sign_in():
    """R156: the unknown state refuses a caller it cannot identify -- but not on the way to
    signing in, out, or resetting a password. Those carry nothing from the engine."""
    db = SessionLookupThrowsDb(TOKENS, [PLAYER])
    _restart_with_failed_load(db)
    assert guard.state_unknown()
    for path in ("/api/auth/login", "/api/auth/logout", "/api/auth/forgot-password",
                 "/api/auth/reset-password"):
        spy, status, _ = call(path, token="tok-player", method="POST")
        assert spy.called and status == 200, path

    # The control: the same caller, the same broken lookup, an engine path -- still refused.
    spy, status, _ = call(BLOCKED_PATH, token="tok-player")
    assert not spy.called and status == 403
