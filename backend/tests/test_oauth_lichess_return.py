"""Connecting Lichess brings the student back to the page they connected from.

Play with Coach 2 sends a student with no Lichess account to Lichess. They used
to land on Settings and had to find their own way back to the game.
"""
import asyncio
from urllib.parse import parse_qs, urlparse

import httpx
import pytest
from fastapi import BackgroundTasks

from routes import oauth

SITE = "https://site.test"


class States:
    def __init__(self):
        self.row = None

    async def update_one(self, _query, update, upsert=False):
        self.row = dict(update["$set"], user_id="u1")

    async def find_one(self, query, *_):
        return self.row if self.row and query.get("state") == self.row["state"] else None

    async def delete_one(self, _query):
        self.row = None


class Users:
    async def update_one(self, *_args, **_kwargs):
        return None


class Db:
    def __init__(self):
        self.oauth_states = States()
        self.users = Users()


class User:
    user_id = "u1"


@pytest.fixture
def db(monkeypatch):
    fake = Db()
    monkeypatch.setattr(oauth, "db", fake)
    monkeypatch.setattr(oauth, "LICHESS_REDIRECT_URI", SITE + "/api/oauth/lichess/callback")
    monkeypatch.setenv("FRONTEND_URL", SITE)
    return fake


def lichess(monkeypatch, token_status=200, down=False):
    def answer(request):
        if down:
            raise httpx.ConnectError("down")
        if request.url.path == "/api/token":
            return httpx.Response(token_status, json={"access_token": "t"})
        return httpx.Response(200, json={"username": "Someone", "perfs": {}})

    real = httpx.AsyncClient
    monkeypatch.setattr(httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(answer)))


def connect(db, name):
    asyncio.run(oauth.lichess_connect(request=None, next=name, user=User()))
    return db.oauth_states.row["state"]


def back(**kwargs):
    response = asyncio.run(oauth.lichess_callback(BackgroundTasks(), **kwargs))
    url = urlparse(response.headers["location"])
    assert f"{url.scheme}://{url.netloc}" == SITE
    return url.path, {k: v[0] for k, v in parse_qs(url.query).items()}


def test_the_student_comes_back_to_play_with_coach_2(db, monkeypatch):
    lichess(monkeypatch)
    path, query = back(code="c", state=connect(db, "play_2"))
    assert path == "/play-with-coach-2"
    assert query["play"] == "lichess"
    assert query["lichess_connected"] == "true"


@pytest.mark.parametrize("name", [
    None, "", "play_9", "PLAY_2", "/play-with-coach-2",
    "https://evil.test", "//evil.test", "play_2@evil.test",
])
def test_an_unknown_name_goes_to_settings_as_before(db, monkeypatch, name):
    lichess(monkeypatch)
    path, query = back(code="c", state=connect(db, name))
    assert path == "/settings"
    assert query == {"lichess_connected": "true", "username": "Someone"}


def test_a_later_connect_without_a_name_forgets_the_earlier_one(db, monkeypatch):
    lichess(monkeypatch)
    connect(db, "play_2")
    path, _ = back(code="c", state=connect(db, None))
    assert path == "/settings"


@pytest.mark.parametrize("name, page", [("play_2", "/play-with-coach-2"), (None, "/settings")])
def test_saying_no_on_lichess_also_comes_back(db, name, page):
    path, query = back(error="access_denied", state=connect(db, name))
    assert path == page
    assert query["lichess_error"] == "access_denied"


def test_saying_no_with_no_state_still_lands_somewhere(db):
    path, query = back(error="access_denied")
    assert (path, query) == ("/settings", {"lichess_error": "access_denied"})


@pytest.mark.parametrize("kwargs, why", [
    ({"token_status": 400}, "token_exchange_failed"),
    ({"down": True}, "connection_failed"),
])
def test_a_failure_at_lichess_comes_back_too(db, monkeypatch, kwargs, why):
    lichess(monkeypatch, **kwargs)
    path, query = back(code="c", state=connect(db, "play_2"))
    assert path == "/play-with-coach-2"
    assert query["lichess_error"] == why
