"""The first visit is recorded: how the account was made, and what happened
to the username the student typed.

Why (2026-12-09): asked what one real student had done on their way in, prod
could answer with a single row saying they pressed a button. Nothing said the
account was made, how, or that the connect had failed and why.

No network and no Mongo: the database is a fake that records its writes.
"""
import asyncio
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from routes import auth as auth_routes  # noqa: E402
from routes import settings as settings_routes  # noqa: E402
from services import platform_account as pa  # noqa: E402
from services import product_event_log as pel  # noqa: E402


class FakeCollection:
    def __init__(self, count=0):
        self.inserted = []
        self.updates = []
        self._count = count

    async def insert_one(self, doc):
        self.inserted.append(doc)

    async def update_one(self, query, update):
        self.updates.append((query, update))

    async def find_one(self, query, projection=None):
        return {"user_id": "u1"}

    async def count_documents(self, query, limit=None):
        return self._count


class FakeDB:
    def __init__(self):
        self.product_events = FakeCollection()
        self.users = FakeCollection()
        self.games = FakeCollection()

    def __getitem__(self, name):
        return getattr(self, name)


class Req:
    def __init__(self, platform, username):
        self.platform = platform
        self.username = username


class FakeUser:
    user_id = "u1"


def events(db, name=None):
    rows = db.product_events.inserted
    return [r for r in rows if name is None or r["event"] == name]


# --- how the account was made -----------------------------------------------

def test_a_sign_up_is_recorded_with_its_method(monkeypatch):
    db = FakeDB()
    monkeypatch.setattr(auth_routes, "db", db)
    asyncio.run(auth_routes.record_signup("u1", pel.SignupMethod.PASSWORD))
    row, = events(db, pel.OnboardingEvent.SIGNED_UP)
    assert row["user_id"] == "u1"
    assert row["props"]["method"] == "password"
    assert row["source"] == "server"


@pytest.mark.parametrize("method", [
    pel.SignupMethod.GOOGLE_WEB, pel.SignupMethod.GOOGLE_SESSION,
    pel.SignupMethod.GOOGLE_MOBILE, pel.SignupMethod.PASSWORD,
    pel.SignupMethod.DEV, pel.SignupMethod.DEMO,
])
def test_every_method_the_code_can_report_is_a_distinct_word(method, monkeypatch):
    db = FakeDB()
    monkeypatch.setattr(auth_routes, "db", db)
    asyncio.run(auth_routes.record_signup("u1", method))
    assert events(db)[0]["props"]["method"] == method


def test_all_six_places_that_create_a_user_record_it():
    """A seventh `insert_one` exists inside get_current_user, the dependency on
    every request. It is deliberately NOT instrumented: a dev-mode lazy create
    is not a sign-up, and a write there would sit in front of every page."""
    source = Path(auth_routes.__file__).read_text(encoding="utf-8")
    assert source.count("await record_signup(") == 6
    assert source.count("await db.users.insert_one(") == 7


def test_a_broken_recorder_never_costs_a_student_their_account(monkeypatch):
    """The sign-up has already been written when this runs. Raising here would
    turn a complete registration into a 500 the student reads as failure."""
    monkeypatch.setattr(auth_routes, "db", None)
    asyncio.run(auth_routes.record_signup("u1", pel.SignupMethod.PASSWORD))

    async def boom(*args, **kwargs):
        raise RuntimeError("mongo gone")
    monkeypatch.setattr(pel, "record", boom)
    monkeypatch.setattr(auth_routes, "db", FakeDB())
    asyncio.run(auth_routes.record_signup("u1", pel.SignupMethod.PASSWORD))


# --- what happened to the name they typed ------------------------------------

def _patch_connect(monkeypatch, existence, games=None):
    async def fake_exists(username, platform, client=None):
        return existence
    monkeypatch.setattr(pa, "account_exists", fake_exists)

    async def fake_fetch(*args, **kwargs):
        return games or []
    import journey_service
    monkeypatch.setattr(journey_service, "fetch_newest_games", fake_fetch, raising=False)

    async def no_country(*args, **kwargs):
        return None
    import services.player_country as pc
    monkeypatch.setattr(pc, "fetch_chesscom_country", no_country)

    db = FakeDB()
    monkeypatch.setattr(settings_routes, "db", db)
    return db


def test_a_refused_name_is_recorded_as_refused(monkeypatch):
    """The row that was missing. A refusal is the moment a student leaves, so
    the browser is the one witness we cannot rely on."""
    db = _patch_connect(monkeypatch, pa.NOT_FOUND)
    with pytest.raises(HTTPException):
        asyncio.run(settings_routes.settings_link_account(Req("chess.com", "p"), FakeUser()))
    row, = events(db, pel.OnboardingEvent.CONNECT_RESULT)
    assert row["props"]["result"] == "refused_not_found"
    assert row["props"]["platform"] == "chess.com"
    assert row["user_id"] == "u1"


def test_an_outage_is_recorded_as_saved_but_unconfirmed(monkeypatch):
    db = _patch_connect(monkeypatch, pa.UNAVAILABLE)
    asyncio.run(settings_routes.settings_link_account(Req("lichess", "hikaru"), FakeUser()))
    row, = events(db, pel.OnboardingEvent.CONNECT_RESULT)
    assert row["props"]["result"] == "saved_unconfirmed"


def test_a_working_name_is_recorded_as_linked(monkeypatch):
    db = _patch_connect(monkeypatch, pa.EXISTS)
    asyncio.run(settings_routes.settings_link_account(Req("chess.com", "hikaru"), FakeUser()))
    row, = events(db, pel.OnboardingEvent.CONNECT_RESULT)
    assert row["props"]["result"] == "linked"


def test_the_name_itself_is_never_recorded(monkeypatch):
    """The platform and the verdict are what a funnel needs. The username is a
    detail about a person and stays in their own document."""
    db = _patch_connect(monkeypatch, pa.NOT_FOUND)
    with pytest.raises(HTTPException):
        asyncio.run(settings_routes.settings_link_account(Req("chess.com", "secretname"), FakeUser()))
    assert "secretname" not in str(events(db))


def test_a_broken_recorder_never_fails_the_connect(monkeypatch):
    async def boom(*args, **kwargs):
        raise RuntimeError("mongo gone")
    db = _patch_connect(monkeypatch, pa.EXISTS)
    monkeypatch.setattr(pel, "record", boom)
    out = asyncio.run(settings_routes.settings_link_account(Req("chess.com", "hikaru"), FakeUser()))
    assert out["username"] == "hikaru"


# --- last seen is not an event ----------------------------------------------

def test_last_seen_is_derived_and_not_written_per_request():
    """Deliberate: "last seen" is the newest row a student has, and a page view
    gives one on every visit. A stamp written on each authenticated request
    would put a database write in front of every page for a number already
    derivable."""
    assert not hasattr(pel.OnboardingEvent, "LAST_SEEN")
    source = Path(pel.__file__).read_text(encoding="utf-8")
    assert "LAST SEEN IS DELIBERATELY NOT AN EVENT" in source


def test_a_page_view_is_marked_as_only_the_browser_can_witness_it():
    assert pel.OnboardingEvent.PAGE_OPENED in pel.CLIENT_WITNESSED_ONLY
    assert pel.OnboardingEvent.SIGNED_UP not in pel.CLIENT_WITNESSED_ONLY
    assert pel.OnboardingEvent.CONNECT_RESULT not in pel.CLIENT_WITNESSED_ONLY
