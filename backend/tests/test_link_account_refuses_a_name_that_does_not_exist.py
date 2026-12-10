"""POST /settings/link-account and POST /journey/link-account, end to end.

The handlers are called directly with a fake database; nothing reaches the
network or Mongo. `/settings/link-account` is the one the website calls
(frontend/src/lib/firstLesson.js), and before this it validated nothing at all:
its comment read "Validate and fetch games" above a fetch whose result was
thrown away.
"""
import asyncio
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from routes import journey as journey_routes  # noqa: E402
from routes import settings as settings_routes  # noqa: E402
from services import platform_account as pa  # noqa: E402


class FakeUsers:
    def __init__(self, doc=None):
        self._doc = doc if doc is not None else {"user_id": "u1"}
        self.updates = []

    async def find_one(self, query, projection=None):
        return dict(self._doc)

    async def update_one(self, query, update):
        self.updates.append((query, update))


class FakeDB:
    def __init__(self, doc=None):
        self.users = FakeUsers(doc)


class Req:
    def __init__(self, platform, username):
        self.platform = platform
        self.username = username


class FakeUser:
    user_id = "u1"


def _patch(monkeypatch, module, existence, games=None, fetch_calls=None):
    async def fake_exists(username, platform, client=None):
        return existence
    monkeypatch.setattr(pa, "account_exists", fake_exists)

    async def fake_fetch(*args, **kwargs):
        if fetch_calls is not None:
            fetch_calls.append(args)
        return games or []

    # settings imports fetch_newest_games inside the handler, so the patch has
    # to land on the module it comes from.
    import journey_service
    monkeypatch.setattr(journey_service, "fetch_newest_games", fake_fetch, raising=False)

    async def no_country(*args, **kwargs):
        return None
    import services.player_country as pc
    monkeypatch.setattr(pc, "fetch_chesscom_country", no_country)

    db = FakeDB()
    monkeypatch.setattr(module, "db", db)
    return db


# --- the refusal -------------------------------------------------------------

@pytest.mark.parametrize("platform,label", [("chess.com", "Chess.com"), ("lichess", "Lichess")])
def test_settings_refuses_a_name_the_platform_does_not_have(monkeypatch, platform, label):
    db = _patch(monkeypatch, settings_routes, pa.NOT_FOUND)
    with pytest.raises(HTTPException) as caught:
        asyncio.run(settings_routes.settings_link_account(Req(platform, "p"), FakeUser()))
    assert caught.value.status_code == 404
    assert label in caught.value.detail
    assert "check the spelling" in caught.value.detail.lower()


def test_a_refused_name_is_never_written_to_the_database(monkeypatch):
    """The point of the fix. A name that cannot exist must not reach the user
    document, because the sync then retries it every five minutes."""
    db = _patch(monkeypatch, settings_routes, pa.NOT_FOUND)
    with pytest.raises(HTTPException):
        asyncio.run(settings_routes.settings_link_account(Req("chess.com", "p"), FakeUser()))
    assert db.users.updates == []


def test_a_refused_name_is_not_even_fetched(monkeypatch):
    fetch_calls = []
    _patch(monkeypatch, settings_routes, pa.NOT_FOUND, fetch_calls=fetch_calls)
    with pytest.raises(HTTPException):
        asyncio.run(settings_routes.settings_link_account(Req("lichess", "u"), FakeUser()))
    assert fetch_calls == []


def test_journey_route_refuses_it_too(monkeypatch):
    """Its old guard -- `if not games and games != []` -- could never fire, and
    the lichess result was not tested at all."""
    db = _patch(monkeypatch, journey_routes, pa.NOT_FOUND)
    with pytest.raises(HTTPException) as caught:
        asyncio.run(journey_routes.link_chess_account(Req("lichess", "u"), FakeUser()))
    assert caught.value.status_code == 404
    assert db.users.updates == []


# --- the outage --------------------------------------------------------------

def test_an_outage_keeps_the_students_name_and_says_so(monkeypatch):
    db = _patch(monkeypatch, settings_routes, pa.UNAVAILABLE)
    out = asyncio.run(settings_routes.settings_link_account(Req("chess.com", "hikaru"), FakeUser()))
    assert out["platform_unavailable"] is True
    assert "isn't answering" in out["message"]
    written = db.users.updates[0][1]["$set"]
    assert written["chess_com_username"] == "hikaru"


def test_an_outage_does_not_make_the_student_wait_out_two_timeouts(monkeypatch):
    """Nothing to fetch and no country to look up while the platform is down."""
    fetch_calls = []
    _patch(monkeypatch, settings_routes, pa.UNAVAILABLE, fetch_calls=fetch_calls)
    asyncio.run(settings_routes.settings_link_account(Req("chess.com", "hikaru"), FakeUser()))
    assert fetch_calls == []


def test_journey_route_keeps_the_name_on_an_outage(monkeypatch):
    db = _patch(monkeypatch, journey_routes, pa.UNAVAILABLE)
    out = asyncio.run(journey_routes.link_chess_account(Req("lichess", "hikaru"), FakeUser()))
    assert out["platform_unavailable"] is True
    assert db.users.updates[0][1]["$set"]["lichess_username"] == "hikaru"


# --- the ordinary case -------------------------------------------------------

def test_a_real_name_is_saved_and_its_rating_read(monkeypatch):
    games = [{"time_control": "600", "white": {"rating": 1200, "username": "hikaru"},
              "black": {"rating": 1180, "username": "other"}}]
    db = _patch(monkeypatch, settings_routes, pa.EXISTS, games=games)
    out = asyncio.run(settings_routes.settings_link_account(Req("chess.com", "hikaru"), FakeUser()))
    assert "platform_unavailable" not in out
    assert out["message"] == "Account linked successfully"
    assert out["username"] == "hikaru"
    assert out["assessed_rating"] == 1200
    assert db.users.updates[0][1]["$set"]["chess_com_username"] == "hikaru"


def test_a_real_newcomer_with_no_games_yet_is_still_accepted(monkeypatch):
    """Refusing them would be worse than the bug this fixes."""
    db = _patch(monkeypatch, settings_routes, pa.EXISTS, games=[])
    out = asyncio.run(settings_routes.settings_link_account(Req("lichess", "newcomer"), FakeUser()))
    assert out["assessed_rating"] is None
    assert db.users.updates[0][1]["$set"]["lichess_username"] == "newcomer"


def test_linking_clears_an_earlier_does_not_exist_marker(monkeypatch):
    """Covers re-linking the SAME name after the platform recovers; a changed
    name is unblocked by the marker being name-scoped."""
    db = _patch(monkeypatch, settings_routes, pa.EXISTS, games=[])
    asyncio.run(settings_routes.settings_link_account(Req("chess.com", "hikaru"), FakeUser()))
    assert db.users.updates[0][1]["$set"]["chesscom_link_state"] is None


def test_an_empty_name_and_a_bad_platform_are_still_rejected_first(monkeypatch):
    _patch(monkeypatch, settings_routes, pa.EXISTS)
    with pytest.raises(HTTPException) as caught:
        asyncio.run(settings_routes.settings_link_account(Req("chess.com", "   "), FakeUser()))
    assert caught.value.status_code == 400
    with pytest.raises(HTTPException) as caught:
        asyncio.run(settings_routes.settings_link_account(Req("playchess", "x"), FakeUser()))
    assert caught.value.status_code == 400
