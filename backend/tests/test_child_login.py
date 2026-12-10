"""An academy child signs in and reaches their classes.

A child's account has no email, on purpose. Until 2026-12-10 signing in worked
and every page after it failed: the account reader insisted on an email, and
the page that finds their classes shared its address with the coaches' one.
The older tests called the functions directly, so they saw neither. These go
through the real routes.

Run: python -m pytest backend/tests/test_child_login.py
"""
from __future__ import annotations

import asyncio
import os
import sys
from collections import Counter

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mongomock_motor import AsyncMongoMockClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from routes import academy, admin, auth, settings  # noqa: E402

TOKEN = "class-token-long-enough"


def run(coro):
    return asyncio.run(coro)


@pytest.fixture
def db(monkeypatch):
    database = AsyncMongoMockClient().db
    for module in (academy, admin, auth, settings):
        monkeypatch.setattr(module, "db", database)
    monkeypatch.setattr(auth, "DEV_MODE", False)
    monkeypatch.setenv("FRONTEND_URL", "http://localhost:3000")   # cookies over plain http

    async def put():
        # The account exactly as routes/academy.add_student and
        # set_student_login leave it.
        await database.users.insert_one({
            "user_id": "kid", "name": "Rohan", "role": "student", "academy_id": "a1", "managed_by_academy": True,
            "email_opt_out": True, "email_notifications": False, "created_at": "2026-12-01T00:00:00+00:00",
            "username": "rohan_7", "password_hash": auth.pwd_context.hash("secret1")})
        await database.academy_students.insert_one({
            "student_id": "s1", "academy_id": "a1", "batch_id": "b1", "display_name": "Rohan",
            "child_user_id": "kid", "class_token": TOKEN, "consent": {"status": "given"}, "deleted_at": None})
        await database.users.insert_one({
            "user_id": "coach", "email": "coach@example.test", "name": "Coach",
            "password_hash": auth.pwd_context.hash("secret1")})
    run(put())
    return database


@pytest.fixture
def app(db):
    application = FastAPI()
    for module in (auth, settings, admin, academy):
        application.include_router(module.router)
    return application


def sign_in(app, who):
    http = TestClient(app)
    assert http.post("/auth/login", json={"email": who, "password": "secret1"}).status_code == 200
    return http


@pytest.fixture
def child(app):
    return sign_in(app, "Rohan_7")


def test_a_signed_in_child_is_known(child):
    me = child.get("/auth/me")
    assert me.status_code == 200
    assert me.json()["role"] == "student" and me.json()["email"] is None


def test_a_signed_in_child_gets_their_own_class(child):
    r = child.get("/academy/my-class")
    assert r.status_code == 200 and r.json() == {"class_url": f"/class/{TOKEN}", "name": "Rohan"}
    assert child.get(f"/academy/class/{TOKEN}").status_code == 200


def test_the_coachs_page_is_still_the_coachs(app):
    coach = sign_in(app, "coach@example.test")
    assert coach.get("/academy/me").json() == {"academies": []}
    assert coach.get("/academy/my-class").status_code == 404


def test_no_two_academy_pages_share_an_address():
    """The second one is never reached. That is how the child's was lost."""
    seen = Counter((m, r.path) for r in academy.router.routes for m in r.methods)
    assert [k for k, n in seen.items() if n > 1] == []


def test_a_child_is_never_sent_to_the_adult_onboarding(child):
    assert child.get("/onboarding/status").json() == {"needs_onboarding": False}


def test_a_child_has_no_admin_or_reviewer_rights(child):
    for path in ("/admin/users", "/admin/overview"):
        assert child.get(path).status_code == 403


def test_a_child_cannot_delete_the_account(child, db):
    """No email to type, so a blank one would have matched."""
    r = child.post("/auth/delete-account", json={"confirm_email": "", "password": "secret1"})
    assert r.status_code == 409
    assert run(db.users.count_documents({"user_id": "kid"})) == 1


def test_a_child_can_ask_for_nothing_by_email(child):
    assert child.post("/settings/test-email").status_code == 400
    assert child.post("/auth/forgot-password", json={"email": "rohan_7"}).json() == {"ok": True}


def test_an_admin_can_look_at_a_childs_page(app, db):
    """The 'view as' screen reads the account the same way."""
    assert auth.User(**run(db.users.find_one({"user_id": "kid"}, {"_id": 0}))).email is None
