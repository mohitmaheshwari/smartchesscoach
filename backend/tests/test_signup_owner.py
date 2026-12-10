"""Nobody can claim an account by signing up with someone else's email first.

Password sign-up never checks the email. Google does. So when the owner arrives
with Google, a password nobody proved is turned off and its sessions end.

Run: python -m pytest backend/tests/test_signup_owner.py
"""
from __future__ import annotations

import asyncio
import os
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from mongomock_motor import AsyncMongoMockClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from routes import auth  # noqa: E402

OWNER = "asha@example.test"
STRANGERS, OWNERS = "strangers-password", "owners-password"
CONFIG = ("client-id", "client-secret", "http://localhost:3000/api/auth/google/callback", "http://localhost:3000")


def run(coro):
    return asyncio.run(coro)


class Reply:
    status_code, text = 200, ""

    def __init__(self, body):
        self.json = lambda: body


class Google:
    """What Google says about whoever is signing in."""
    says = {}

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def post(self, *_, **__):
        return Reply({"access_token": "t", "aud": auth.OUR_GOOGLE_CLIENTS[1]})

    async def get(self, *_, **__):
        return Reply(dict(Google.says))


@pytest.fixture(autouse=True)
def mail(monkeypatch):
    sent = []

    async def fake(to, subject, html):
        sent.append((to, subject, html))
        return True

    import services.digest_email_service as digest
    monkeypatch.setattr(digest, "_send_smtp", fake)
    return sent


@pytest.fixture(autouse=True)
def db(monkeypatch):
    database = AsyncMongoMockClient().db
    monkeypatch.setattr(auth, "db", database)
    monkeypatch.setattr(auth, "DEV_MODE", False)
    monkeypatch.setattr(auth, "_get_google_config", lambda: CONFIG)
    monkeypatch.setattr(auth.httpx, "AsyncClient", Google)
    monkeypatch.setenv("FRONTEND_URL", "http://localhost:3000")   # cookies over plain http
    monkeypatch.setenv("SIGNUPS_OPEN", "true")
    Google.says = {"email": OWNER, "name": "Asha", "picture": "p", "verified_email": True}
    return database


@pytest.fixture
def app():
    application = FastAPI()
    application.include_router(auth.router)
    return application


class Device:
    """One browser: its own cookies, the real routes."""

    def __init__(self, app):
        self.http = TestClient(app, follow_redirects=False)

    def post(self, path, **body):
        return self.http.post(f"/auth{path}", json=body)

    def sign_up(self, password=STRANGERS):
        assert self.post("/register", email=OWNER, password=password).status_code == 200
        return self

    def password(self, password, email=OWNER):
        return self.post("/login", email=email, password=password).status_code

    def google(self):
        state = auth._encode_oauth_state(platform="web", redirect_to="/home", nonce="n", secret=CONFIG[1])
        self.http.cookies.set(auth.OAUTH_STATE_COOKIE, "n")
        return self.http.get("/auth/google/callback", params={"code": "c", "state": state})

    def google_app(self):
        return self.post("/google/mobile", access_token="t")

    @property
    def me(self):
        r = self.http.get("/auth/me")
        return r.json() if r.status_code == 200 else None


def account(db, email=OWNER):
    return run(db.users.find_one({"email": email}))


def choose_password(device, mail, password):
    """Forgot password, then the link in the inbox."""
    device.post("/forgot-password", email=OWNER)
    code = mail[-1][2].split("code=")[1].split('"')[0]
    return device.post("/reset-password", token=code, password=password).status_code


# ---- the attack -----------------------------------------------------------

@pytest.mark.parametrize("way_in", ["google", "google_app"])
def test_the_strangers_password_and_session_stop_when_the_owner_arrives(app, db, way_in):
    stranger = Device(app).sign_up()
    kept = dict(stranger.http.cookies)
    assert stranger.me

    owner = Device(app)
    assert getattr(owner, way_in)().status_code in (200, 307)

    assert stranger.me is None                       # the old session
    again = Device(app)
    again.http.cookies.update(kept)
    assert again.me is None                          # a kept copy of it
    assert Device(app).password(STRANGERS) == 401    # the old password
    assert run(db.users.count_documents({})) == 1    # still the one account
    if way_in == "google":
        assert owner.me["email"] == OWNER and owner.me["has_password"] is False


def test_the_stranger_cannot_sign_up_again_or_change_the_password_back(app):
    stranger = Device(app).sign_up()
    Device(app).google()
    assert stranger.post("/register", email=OWNER, password=STRANGERS).status_code == 409
    assert stranger.post("/change-password", current_password=STRANGERS, new_password="another-one").status_code == 401
    assert Device(app).password(STRANGERS) == 401


def test_a_changed_password_is_still_not_proved(app):
    stranger = Device(app).sign_up()
    assert stranger.post("/change-password", current_password=STRANGERS, new_password="another-one").status_code == 200
    Device(app).google()
    assert stranger.me is None and Device(app).password("another-one") == 401


def test_asking_for_a_reset_link_proves_nothing_until_it_is_used(app):
    stranger = Device(app).sign_up()
    stranger.post("/forgot-password", email=OWNER)   # the link goes to the owner's inbox
    Device(app).google()
    assert Device(app).password(STRANGERS) == 401


def test_the_stranger_cannot_slip_in_while_the_owner_arrives(app, db, monkeypatch):
    """The owner arrives after the password is checked, before the session is made."""
    Device(app).sign_up()
    real = auth._create_session

    async def slow(user_id):
        await auth._owner_came_in_with_google(await db.users.find_one({"user_id": user_id}))
        return await real(user_id)

    monkeypatch.setattr(auth, "_create_session", slow)
    assert Device(app).password(STRANGERS) == 401
    assert run(db.user_sessions.count_documents({})) == 0


def test_nor_set_a_new_password_while_the_owner_arrives(app, db, monkeypatch):
    stranger = Device(app).sign_up()
    real = auth.pwd_context.hash

    def slow(password):
        owner = asyncio.run(db.users.find_one({"email": OWNER}))
        asyncio.run(auth._owner_came_in_with_google(owner))
        return real(password)

    def in_a_thread(password):                       # the request already holds this one's loop
        with ThreadPoolExecutor(1) as pool:
            return pool.submit(slow, password).result()

    monkeypatch.setattr(auth.pwd_context, "hash", in_a_thread, raising=False)
    r = stranger.post("/change-password", current_password=STRANGERS, new_password="another-one")
    assert r.status_code == 400
    assert "password_hash" not in account(db)


def test_google_has_to_have_checked_the_email_itself(app, db):
    """Otherwise an unchecked Google account would be the way in."""
    Device(app).sign_up(OWNERS)
    Google.says["verified_email"] = False
    for way_in in (Device(app).google, Device(app).google_app):
        assert way_in().status_code == 403
    assert Device(app).password(OWNERS) == 200


# ---- a genuine student with both -------------------------------------------

def test_a_student_with_both_gets_in_with_google_and_can_choose_a_password(app, mail):
    student = Device(app).sign_up(OWNERS)
    assert student.google().status_code == 307
    assert student.me["email"] == OWNER
    assert [m for m in mail if m[0] == OWNER and "turned that password off" in m[2]]

    assert choose_password(student, mail, "a-new-password") == 200
    assert student.password("a-new-password") == 200


def test_it_happens_once_and_never_to_a_password_chosen_by_email(app, mail):
    student = Device(app).sign_up(OWNERS)
    student.google()
    choose_password(student, mail, "a-new-password")
    laptop = Device(app)
    assert laptop.password("a-new-password") == 200
    before = len(mail)
    for _ in range(2):
        assert student.google().status_code == 307
    assert laptop.me and Device(app).password("a-new-password") == 200
    assert len(mail) == before


def test_google_signing_in_twice_leaves_the_other_devices_alone(app):
    phone, laptop = Device(app), Device(app)
    phone.google()
    laptop.google()
    assert phone.me and laptop.me


def test_a_password_reset_before_this_existed_is_kept(app, db):
    """Their reset link already proved the email."""
    student = Device(app).sign_up(OWNERS)
    run(db.password_resets.insert_one({"user_id": account(db)["user_id"], "used_at": "2026-11-20"}))
    student.google()
    assert Device(app).password(OWNERS) == 200


def test_an_account_joined_before_this_existed_is_cleaned_at_the_next_google_sign_in(app, db):
    """A password, and the marks Google used to leave, with nothing proved."""
    stranger = Device(app).sign_up()
    run(db.users.update_one({"email": OWNER}, {"$set": {"last_login": "2026-11-20", "picture": "p"}}))
    assert Device(app).password(STRANGERS) == 200    # until then it still works
    Device(app).google()
    assert stranger.me is None and Device(app).password(STRANGERS) == 401


# ---- everything else keeps working ------------------------------------------

def test_a_password_only_student_is_not_touched(app):
    student = Device(app).sign_up(OWNERS)
    assert student.me and Device(app).password(OWNERS) == 200


def test_somebody_elses_google_touches_only_their_own_account(app):
    student = Device(app).sign_up(OWNERS)
    Google.says["email"] = "ravi@example.test"
    Device(app).google()
    assert student.me and Device(app).password(OWNERS) == 200


def test_a_google_only_student_is_still_pointed_to_google(app, mail):
    Device(app).google()
    Device(app).post("/forgot-password", email=OWNER)
    assert "code=" not in mail[-1][2] and "Google" in mail[-1][2]


def test_an_academy_child_still_signs_in(app, db):
    run(db.users.insert_one({"user_id": "kid", "name": "Rohan", "role": "student", "managed_by_academy": True,
                             "username": "rohan_7", "password_hash": auth.pwd_context.hash("secret1")}))
    child = Device(app)
    assert child.password("secret1", email="Rohan_7") == 200
    Device(app).google()
    assert child.password("secret1", email="rohan_7") == 200


def test_an_invited_person_still_gets_in_and_a_stranger_does_not(app, db, monkeypatch):
    monkeypatch.setenv("SIGNUPS_OPEN", "false")
    assert "not_invited" in Device(app).google().headers["location"]
    run(db.waitlist.insert_one({"email": OWNER, "status": "invited"}))
    invited = Device(app)
    assert invited.google().status_code == 307 and invited.me


def test_the_attack_fails_for_an_invited_email_too(app, db, monkeypatch):
    monkeypatch.setenv("SIGNUPS_OPEN", "false")
    run(db.waitlist.insert_one({"email": OWNER, "status": "invited"}))
    stranger = Device(app).sign_up()
    Device(app).google()
    assert stranger.me is None and Device(app).password(STRANGERS) == 401
