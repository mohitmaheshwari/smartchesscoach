"""A phone and a laptop can both be signed in. Signing out ends one of them;
signing out of all devices, a new password or a deleted account ends them all.

Run: python -m pytest backend/tests/test_sessions_per_device.py
"""
from __future__ import annotations

import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mongomock_motor import AsyncMongoMockClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from routes import auth  # noqa: E402

EMAIL, PASSWORD = "asha@example.com", "old-password"


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def db(monkeypatch):
    database = AsyncMongoMockClient().db
    monkeypatch.setattr(auth, "db", database)
    monkeypatch.setattr(auth, "DEV_MODE", False)
    monkeypatch.setenv("FRONTEND_URL", "http://localhost:3000")   # cookies over plain http

    async def put():
        for uid, email in (("u1", EMAIL), ("u2", "ravi@example.com")):
            await database.users.insert_one({"user_id": uid, "email": email, "name": uid,
                                             "password_hash": auth.pwd_context.hash(PASSWORD)})
    run(put())
    return database


@pytest.fixture
def app(db):
    application = FastAPI()
    application.include_router(auth.router)
    return application


class Device:
    """One browser: its own cookies, the real routes."""

    def __init__(self, app, email=EMAIL):
        self.http = TestClient(app)
        self.email = email

    def post(self, path, **body):
        return self.http.post(f"/auth{path}", json=body)

    def sign_in(self, password=PASSWORD):
        r = self.post("/login", email=self.email, password=password)
        assert r.status_code == 200, r.text
        return self

    @property
    def signed_in(self):
        return self.http.get("/auth/me").status_code == 200


@pytest.fixture
def phone(app):
    return Device(app).sign_in()


@pytest.fixture
def laptop(app, phone):
    return Device(app).sign_in()


def test_signing_in_on_a_laptop_leaves_the_phone_alone(phone, laptop):
    assert phone.signed_in and laptop.signed_in


def test_signing_out_ends_that_device_only(phone, laptop):
    old = dict(laptop.http.cookies)
    laptop.post("/logout")
    assert phone.signed_in
    assert not laptop.signed_in
    laptop.http.cookies.update(old)          # a kept copy of the cookie is no use
    assert not laptop.signed_in


def test_signing_out_of_all_devices_ends_this_one_too(app, phone, laptop):
    stranger = Device(app, "ravi@example.com").sign_in()
    old = dict(laptop.http.cookies)
    assert laptop.post("/logout-all").status_code == 200
    assert not laptop.http.cookies.get("session_token")
    laptop.http.cookies.update(old)
    assert not laptop.signed_in and not phone.signed_in
    assert stranger.signed_in
    assert phone.sign_in().signed_in         # and they can come straight back


def test_signing_out_of_all_devices_needs_to_be_signed_in(app, phone):
    assert Device(app).post("/logout-all").status_code == 401
    assert phone.signed_in


def test_a_changed_password_keeps_the_device_that_changed_it(app, phone, laptop):
    stranger = Device(app, "ravi@example.com").sign_in()
    before = dict(laptop.http.cookies)
    r = laptop.post("/change-password", current_password=PASSWORD, new_password="new-password")
    assert r.status_code == 200
    assert laptop.signed_in and not phone.signed_in
    copied = Device(app)
    copied.http.cookies.update(before)       # somebody who had copied the old cookie
    assert not copied.signed_in
    assert stranger.signed_in


def test_a_reset_password_ends_every_session(app, db, phone, laptop, monkeypatch):
    stranger = Device(app, "ravi@example.com").sign_in()
    now = datetime.now(timezone.utc)
    run(db.password_resets.insert_one({
        "token_hash": auth._reset_hash("code"), "user_id": "u1", "created_at": now,
        "expires_at": now + timedelta(hours=1), "used_at": None}))
    assert Device(app).post("/reset-password", token="code", password="new-password").status_code == 200
    assert not phone.signed_in and not laptop.signed_in
    assert stranger.signed_in


def test_a_deleted_account_ends_every_session(app, db, phone, laptop):
    stranger = Device(app, "ravi@example.com").sign_in()
    r = phone.post("/delete-account", confirm_email=EMAIL, password=PASSWORD)
    assert r.status_code == 200, r.text
    assert run(db.user_sessions.count_documents({"user_id": "u1"})) == 0
    assert not phone.signed_in and not laptop.signed_in
    assert stranger.signed_in


def test_dead_sessions_are_cleared_at_sign_in_and_live_ones_are_not(app, db, phone):
    past = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
    run(db.user_sessions.insert_many([
        {"user_id": "u1", "session_token": "dead", "expires_at": past},
        {"user_id": "u2", "session_token": "theirs", "expires_at": past}]))
    Device(app).sign_in()
    left = run(db.user_sessions.distinct("session_token"))
    assert "dead" not in left and "theirs" in left
    assert phone.signed_in


def test_no_way_of_signing_in_ends_other_sessions():
    """Password, Google on the web, Google on the app: none may clear the rest.
    Only these do: the owner arriving to a password nobody proved
    (test_signup_owner.py), a reset, a changed password and signing out of all
    devices. Deletion does it elsewhere."""
    with open(auth.__file__, encoding="utf-8") as fh:
        source = fh.read()
    wiped = [line.strip() for line in source.splitlines() if "user_sessions.delete_many({\"user_id\"" in line]
    assert wiped == ['await db.user_sessions.delete_many({"user_id": user_id})',
                     'await db.user_sessions.delete_many({"user_id": row["user_id"]})',
                     'await db.user_sessions.delete_many({"user_id": user.user_id})',
                     'await db.user_sessions.delete_many({"user_id": user.user_id})']
