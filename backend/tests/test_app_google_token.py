"""The phone app may sign in only with a Google token that was given to us.

Any site with "Sign in with Google" holds a token for each person who uses it.
Handed to us, such a token used to open that person's ChessGuru account.

Run: python -m pytest backend/tests/test_app_google_token.py
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mongomock_motor import AsyncMongoMockClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from routes import auth  # noqa: E402

REPO = Path(__file__).resolve().parents[2]
OWNER, WEBSITE = "asha@example.test", "website-id.apps.googleusercontent.com"
IOS = auth.OUR_GOOGLE_CLIENTS[1] if hasattr(auth, "OUR_GOOGLE_CLIENTS") else "ios"


def app_client_ids():
    """The ids our own app signs in with, read from its own files."""
    services = json.loads((REPO / "Chesss-Guru" / "google-services.json").read_text(encoding="utf-8"))
    ids = [c["client_id"] for client in services["client"] for c in client["oauth_client"]]
    source = (REPO / "Chesss-Guru" / "src" / "context" / "GoogleAuthContext.js").read_text(encoding="utf-8")
    return ids + [w.strip("',") for w in source.split() if ".apps.googleusercontent.com" in w]


class Reply:
    text = ""

    def __init__(self, body, status_code=200):
        self.json, self.status_code = (lambda: body), status_code


class Google:
    given_to, knows_token, calls = "", True, []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def post(self, url, data=None, **_):
        Google.calls.append((url, data))
        return Reply({"aud": Google.given_to}) if Google.knows_token else Reply({"error": "invalid_token"}, 400)

    async def get(self, url, **_):
        Google.calls.append((url, None))
        return Reply({"email": OWNER, "name": "Asha", "picture": "p", "verified_email": True})


@pytest.fixture(autouse=True)
def db(monkeypatch):
    database = AsyncMongoMockClient().db
    monkeypatch.setattr(auth, "db", database)
    monkeypatch.setattr(auth, "DEV_MODE", False)
    monkeypatch.setattr(auth.httpx, "AsyncClient", Google)
    monkeypatch.setenv("SIGNUPS_OPEN", "true")
    monkeypatch.setenv("GOOGLE_CLIENT_ID", WEBSITE)
    monkeypatch.delenv("GOOGLE_APP_CLIENT_IDS", raising=False)
    Google.given_to, Google.knows_token, Google.calls = IOS, True, []
    asyncio.run(database.users.insert_one({
        "user_id": "u1", "email": OWNER, "name": "Asha", "email_proven_at": "2026-12-01",
        "password_hash": "the-hash"}))
    return database


@pytest.fixture
def sign_in():
    app = FastAPI()
    app.include_router(auth.router)
    return lambda given_to: (setattr(Google, "given_to", given_to),
                             TestClient(app).post("/auth/google/mobile", json={"access_token": "secret-token"}))[1]


def sessions(db):
    return asyncio.run(db.user_sessions.count_documents({}))


@pytest.mark.parametrize("client_id", [
    "123456789012-abc.apps.googleusercontent.com",          # another site's
    "", None,                                               # Google does not say
    "889695197064",                                         # looks like ours, isn't
    "x889695197064-abc.apps.googleusercontent.com",
    IOS + "x", IOS.replace("krp7", "krp8"),
    WEBSITE + ".evil.test",
])
def test_a_token_given_to_another_app_is_refused(sign_in, db, client_id):
    assert sign_in(client_id).status_code == 401
    assert sessions(db) == 0
    assert not [u for u, _ in Google.calls if "userinfo" in u]   # not even asked who it is


@pytest.mark.parametrize("client_id", app_client_ids() + [WEBSITE])
def test_every_id_our_own_app_and_site_use_gets_in(sign_in, db, client_id):
    r = sign_in(client_id)
    assert r.status_code == 200 and r.json()["user"]["user_id"] == "u1"
    assert sessions(db) == 1


def test_another_build_of_our_android_app_gets_in(sign_in):
    """A new signing key means a new client in the same Google project."""
    assert sign_in("889695197064-someotherkey.apps.googleusercontent.com").status_code == 200


def test_one_more_can_be_allowed_without_a_release(sign_in, monkeypatch):
    assert sign_in("555-new.apps.googleusercontent.com").status_code == 401
    monkeypatch.setenv("GOOGLE_APP_CLIENT_IDS", " 555-new.apps.googleusercontent.com , ")
    assert sign_in("555-new.apps.googleusercontent.com").status_code == 200
    assert sign_in("").status_code == 401


def test_an_expired_or_made_up_token_is_refused(sign_in, db):
    Google.knows_token = False
    assert sign_in(IOS).status_code == 401
    assert sessions(db) == 0


def test_the_token_is_never_in_an_address_or_our_log(sign_in, caplog):
    with caplog.at_level(logging.DEBUG):
        sign_in("somebody-else.apps.googleusercontent.com")
    assert "secret-token" not in caplog.text
    assert "somebody-else" in caplog.text            # but the log says whose it was
    assert all("secret-token" not in url for url, _ in Google.calls)


def test_the_phone_is_never_given_the_password_hash(sign_in):
    assert "password_hash" not in sign_in(IOS).json()["user"]
