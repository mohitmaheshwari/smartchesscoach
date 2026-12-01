"""The rating on the Play-a-Human screen must be the player's rating NOW.

Reported live on 2026-12-01: *"my rating on lichess is something else, but
play with human shows 1424"*.

It was written exactly once, by the OAuth callback, from the profile Lichess
returned at the moment the account was connected -- and then nothing ever
wrote it again. A player who had moved since connecting was shown a number
that had been true months ago, under their own Lichess handle, on a screen
about to stake that very rating.

Two things have to be true for that not to happen again:

  * the lobby asks Lichess what the account is rated, rather than trusting a
    stored snapshot;
  * a finished rated game stores the rating Lichess settled on, so the number
    stays recent even when that call cannot be made.

And one thing must stay true: Lichess being slow or unreachable costs the
freshness of one number and nothing else. It must never cost the screen.
"""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from services import lichess_board_play as play  # noqa: E402


class _Response:
    def __init__(self, status_code: int, payload=None):
        self.status_code = status_code
        self._payload = payload if payload is not None else {}

    def json(self):
        return self._payload


class _Client:
    """Stands in for httpx.AsyncClient. Records what was asked of Lichess."""

    calls: list = []
    answer = None
    raises = None

    def __init__(self, *a, **kw):
        pass

    async def __aenter__(self):
        return self

    async def __aexit__(self, *a):
        return False

    async def get(self, url, headers=None):
        type(self).calls.append((url, headers or {}))
        if type(self).raises is not None:
            raise type(self).raises
        return type(self).answer


@pytest.fixture(autouse=True)
def _clean(monkeypatch):
    _Client.calls = []
    _Client.answer = None
    _Client.raises = None
    monkeypatch.setattr(play.httpx, "AsyncClient", _Client)


# ------------------------------------------------- asking Lichess directly


@pytest.mark.asyncio
async def test_the_rapid_rating_is_the_one_read():
    # Every time control this screen offers (10+0, 10+5, 15+10) is Rapid, so
    # Rapid is the pool a game here moves. A blitz or bullet number would be
    # a different rating about a different pool.
    assert set(play.TIME_CONTROLS) == {"10+0", "10+5", "15+10"}
    assert play.RATING_PERF == "rapid"

    _Client.answer = _Response(200, {
        "username": "someone",
        "perfs": {
            "rapid": {"rating": 1587, "games": 420},
            "blitz": {"rating": 1424, "games": 900},
            "bullet": {"rating": 1301, "games": 50},
        },
    })

    assert await play.current_rating("tok") == 1587


@pytest.mark.asyncio
async def test_the_token_goes_in_the_header_and_never_the_url():
    _Client.answer = _Response(200, {"perfs": {"rapid": {"rating": 1500}}})
    await play.current_rating("secret-token")

    url, headers = _Client.calls[0]
    assert url == "https://lichess.org/api/account"
    assert headers["Authorization"] == "Bearer secret-token"
    assert "secret-token" not in url


@pytest.mark.asyncio
async def test_we_identify_ourselves_without_naming_the_player():
    _Client.answer = _Response(200, {"perfs": {"rapid": {"rating": 1500}}})
    await play.current_rating("tok")

    _, headers = _Client.calls[0]
    assert headers["User-Agent"] == play.USER_AGENT
    assert "@" not in headers["User-Agent"], "no email may ride along"


# ------------------------------------------------------ failing quietly


@pytest.mark.asyncio
async def test_an_account_with_no_rapid_games_yields_nothing_not_a_guess():
    # The OAuth callback used to fall through to a literal 1200 here, which
    # then showed on screen as if Lichess had said it.
    _Client.answer = _Response(200, {"perfs": {"blitz": {"rating": 1424}}})
    assert await play.current_rating("tok") is None


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [401, 429, 500, 503])
async def test_a_refusal_is_not_an_error_here(status):
    _Client.answer = _Response(status, {})
    assert await play.current_rating("tok") is None


@pytest.mark.asyncio
async def test_lichess_being_down_never_raises():
    _Client.raises = RuntimeError("connection reset")
    assert await play.current_rating("tok") is None


# --------------------------------------- what a finished game writes back


class _Users:
    def __init__(self):
        self.writes = []

    async def update_one(self, where, update):
        self.writes.append((where, update))


class _Db:
    def __init__(self):
        self.users = _Users()


def _game(**kw) -> play.LiveGame:
    base = dict(user_id="u1", game_id="g1", color="white", status="resign")
    base.update(kw)
    return play.LiveGame(**base)


@pytest.mark.asyncio
async def test_a_finished_rated_game_stores_the_rating_lichess_settled_on(monkeypatch):
    db = _Db()
    game = _game(rated=True)
    game.our_rating = 1591
    play._GAMES["u1"] = game
    monkeypatch.setattr(play, "_fill_result_from_lichess", _noop)
    monkeypatch.setattr(play, "release_live_game", _noop_two)

    await play._finish(db, "u1")

    assert len(db.users.writes) == 1
    where, update = db.users.writes[0]
    assert where == {"user_id": "u1"}
    assert update["$set"]["lichess_rating"] == 1591
    assert update["$set"]["lichess_rating_perf"] == "rapid"
    assert update["$set"]["lichess_rating_read_at"]


@pytest.mark.asyncio
async def test_a_casual_game_writes_no_rating(monkeypatch):
    # Casual games do not move a Lichess rating, so there is nothing to store
    # and whatever the export happened to report must not overwrite it.
    db = _Db()
    game = _game(rated=False)
    game.our_rating = 1591
    play._GAMES["u1"] = game
    monkeypatch.setattr(play, "_fill_result_from_lichess", _noop)
    monkeypatch.setattr(play, "release_live_game", _noop_two)

    await play._finish(db, "u1")
    assert db.users.writes == []


@pytest.mark.asyncio
async def test_a_rated_game_whose_rating_never_arrived_writes_nothing(monkeypatch):
    db = _Db()
    game = _game(rated=True)
    game.our_rating = None
    play._GAMES["u1"] = game
    monkeypatch.setattr(play, "_fill_result_from_lichess", _noop)
    monkeypatch.setattr(play, "release_live_game", _noop_two)

    await play._finish(db, "u1")
    assert db.users.writes == [], "no number is better than a wrong one"


async def _noop(*a, **kw):
    return None


async def _noop_two(*a, **kw):
    return None
