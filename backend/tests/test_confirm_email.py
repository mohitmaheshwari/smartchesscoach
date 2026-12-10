"""A coach is given an academy's children only once the email is really theirs.

Password sign-up never checks an email, so a stranger could sign up with a
coach's and be handed the academy when its owner added that email.

Run: python -m pytest backend/tests/test_confirm_email.py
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

from routes import academy, auth  # noqa: E402

COACH, PASSWORD = "priya@example.test", "a-long-password"


def run(coro):
    return asyncio.run(coro)


@pytest.fixture(autouse=True)
def db(monkeypatch):
    database = AsyncMongoMockClient().db
    monkeypatch.setattr(auth, "db", database)
    monkeypatch.setattr(academy, "db", database)
    monkeypatch.setattr(auth, "DEV_MODE", False)
    monkeypatch.setenv("FRONTEND_URL", "http://localhost:3000")   # cookies over plain http
    monkeypatch.setenv("SIGNUPS_OPEN", "true")
    return database


class Mail(list):
    works = True

    @property
    def code(self):
        return self[-1][2].split("confirm_email=")[1].split('"')[0]


@pytest.fixture(autouse=True)
def mail(monkeypatch):
    sent = Mail()

    async def fake(to, subject, html):
        if sent.works:
            sent.append((to, subject, html))
        return sent.works

    import services.digest_email_service as digest
    monkeypatch.setattr(digest, "_send_smtp", fake)
    return sent


@pytest.fixture
def browser():
    app = FastAPI()
    app.include_router(auth.router)
    app.include_router(academy.router)
    return lambda: TestClient(app)


def sign_up(client, email=COACH):
    r = client.post("/auth/register", json={"email": email, "password": PASSWORD, "name": "Priya"})
    assert r.status_code == 200, r.text
    return client


@pytest.fixture
def coach(browser):
    return sign_up(browser())


@pytest.fixture
def add(browser):
    owner = sign_up(browser(), "owner@example.test")
    academy_id = owner.post("/academy", json={"name": "Sunrise Chess"}).json()["academy_id"]
    return lambda email=COACH: owner.post(f"/academy/{academy_id}/coaches", json={"email": email})


def send(client):
    return client.post("/auth/send-confirm-email")


def confirm(client, code):
    return client.post("/auth/confirm-email", json={"code": code})


def confirmed(client):
    return client.get("/auth/me").json()["email_confirmed"]


# ---- the hole ----------------------------------------------------------------
def test_someone_who_only_typed_the_coachs_email_is_not_given_the_children(add, coach, db):
    r = add()
    assert r.status_code == 409 and "confirm their email" in r.json()["detail"]
    assert run(db.academy_staff.count_documents({"role": "coach"})) == 0
    assert coach.get("/academy/me").json()["academies"] == []


def test_the_coach_confirms_and_can_then_be_added(add, coach, mail):
    assert send(coach).json() == {"confirmed": False, "sent": True}
    assert mail[0][0] == COACH
    assert confirm(coach, mail.code).json() == {"confirmed": True}
    assert add().status_code == 200
    assert len(coach.get("/academy/me").json()["academies"]) == 1


def test_a_coach_who_signs_in_with_google_needs_no_link(add, db):
    """No password on the account: Google is the only way in."""
    run(db.users.insert_one({"user_id": "g", "email": COACH, "name": "Priya"}))
    assert add().status_code == 200


def test_a_reset_link_confirms_the_email_too(add, coach, db):
    user = run(db.users.find_one({"email": COACH}))
    run(db.password_resets.insert_one({
        "token_hash": auth._reset_hash("t"), "user_id": user["user_id"], "used_at": None,
        "expires_at": datetime.now(timezone.utc) + timedelta(hours=1)}))
    assert coach.post("/auth/reset-password", json={"token": "t", "password": PASSWORD}).status_code == 200
    assert add().status_code == 200


def test_a_coach_who_was_already_added_stays(add, coach, db):
    user = run(db.users.find_one({"email": COACH}))
    run(db.academy_staff.insert_one({"academy_id": "old", "user_id": user["user_id"], "role": "coach"}))
    run(db.academies.insert_one({"academy_id": "old", "name": "Old"}))
    assert [a["academy_id"] for a in coach.get("/academy/me").json()["academies"]] == ["old"]


# ---- whose link it is ----------------------------------------------------------
def test_the_real_coach_opening_the_link_does_not_confirm_a_strangers_account(add, coach, browser, mail):
    """The stranger asks, the coach gets the email and opens the link."""
    send(coach)
    nobody, somebody_else = browser(), sign_up(browser(), "someone@example.test")
    assert confirm(nobody, mail.code).status_code == 401
    assert confirm(somebody_else, mail.code).status_code == 400
    assert confirmed(coach) is False and confirmed(somebody_else) is False
    assert add().status_code == 409


def test_a_confirm_link_cannot_choose_a_password(coach, mail):
    send(coach)
    assert coach.post("/auth/reset-password", json={"token": mail.code, "password": "x" * 9}).status_code == 400


@pytest.mark.parametrize("code", ["", "made-up"])
def test_a_made_up_link_confirms_nothing(coach, code):
    send(coach)
    assert confirm(coach, code).status_code == 400
    assert confirmed(coach) is False


def test_an_old_link_says_so(coach, mail, db):
    send(coach)
    run(db.email_confirmations.update_one({}, {"$set": {"expires_at": datetime.now(timezone.utc) - timedelta(minutes=1)}}))
    assert confirm(coach, mail.code).status_code == 400


# ---- when the email goes missing -------------------------------------------------
def test_send_again_and_either_link_works(coach, mail):
    send(coach)
    first = mail.code
    assert send(coach).status_code == 200 and mail.code != first
    assert confirm(coach, first).status_code == 200
    assert confirm(coach, first).status_code == 200            # pressed twice


def test_there_is_a_limit_on_sending(coach, mail):
    assert [send(coach).status_code for _ in range(4)] == [200, 200, 200, 429]
    assert len(mail) == 3


def test_when_the_email_cannot_be_sent_we_say_so_and_they_can_try_again(coach, mail, db):
    mail.works = False
    assert [send(coach).status_code for _ in range(5)] == [502] * 5
    assert run(db.email_confirmations.count_documents({})) == 0
    mail.works = True
    assert send(coach).status_code == 200


def test_nobody_is_kept_out_for_not_confirming(coach, browser, mail):
    assert confirmed(coach) is False
    assert browser().post("/auth/login", json={"email": COACH, "password": PASSWORD}).status_code == 200
    assert not mail                                            # nothing is sent unless asked for


# ---- what is kept and shown -------------------------------------------------------
def test_the_link_itself_is_not_stored(coach, mail, db):
    send(coach)
    assert mail.code not in str(run(db.email_confirmations.find_one({})))


def test_a_confirmed_email_is_not_sent_another_link(coach, mail):
    send(coach)
    confirm(coach, mail.code)
    assert send(coach).json() == {"confirmed": True} and len(mail) == 1
    assert confirmed(coach) is True


def test_a_child_has_no_email_to_confirm(coach, db):
    run(db.users.update_one({"email": COACH}, {"$unset": {"email": ""}, "$set": {"role": "student"}}))
    assert confirmed(coach) is None
    assert send(coach).status_code == 409
