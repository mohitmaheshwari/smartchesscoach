"""An opening correction is served to every student at once, so only an admin
may save one. It used to accept any signed-in account: one student could have
rewritten a lesson for everybody.

The real router, the real sign-in check and the real admin gate run here; only
the database is a stand-in, so a test can never write to a real one."""
import os
import sys

import pytest

pytest.importorskip("fastapi")
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import routes.admin as admin
import routes.auth as auth
import routes.openings as openings

OWNER = "owner@example.com"
ACCOUNTS = {
    "student": {"email": "student@example.com", "role": "user"},
    "owner_address_without_the_role": {"email": OWNER, "role": "user"},
    "role_without_the_owner_address": {"email": "other@example.com", "role": "admin"},
    "admin": {"email": OWNER, "role": "admin"},
    "super_admin": {"email": OWNER, "role": "super_admin"},
}
BODY = {
    "source_context": "openings_page",
    "opening_key": "italian-game",
    "correction_type": "opening_line_wrong",
    "corrected_san_text": "e4 e5 Nf3",
}


class _Collection:
    def __init__(self):
        self.writes = []

    async def find_one(self, query, *_args, **_kwargs):
        who = query.get("session_token") or query.get("user_id")
        if who not in ACCOUNTS:
            return None
        if "session_token" in query:
            return {"session_token": who, "user_id": who}
        return {"user_id": who, "name": who, **ACCOUNTS[who]}

    async def update_one(self, match, update, upsert=False):
        self.writes.append((match, update))


class _Db:
    def __init__(self):
        self.users = self.user_sessions = _Collection()
        self.opening_corrections = _Collection()


@pytest.fixture()
def site(monkeypatch):
    db = _Db()
    monkeypatch.setattr(auth, "db", db)
    monkeypatch.setattr(auth, "DEV_MODE", False)
    monkeypatch.setattr(openings, "db", db)
    monkeypatch.setattr(admin, "_ADMIN_EMAILS", {OWNER})
    app = FastAPI()
    app.include_router(openings.router, prefix="/api")
    return TestClient(app), db


def _post(client, who=None):
    cookie = {"Cookie": f"session_token={who}"} if who else {}
    return client.post("/api/openings/corrections", json=BODY, headers=cookie)


def test_signed_out_is_401_and_writes_nothing(site):
    client, db = site
    assert _post(client).status_code == 401
    assert _post(client, "no_such_session").status_code == 401
    assert db.opening_corrections.writes == []


@pytest.mark.parametrize("who", [
    "student", "owner_address_without_the_role", "role_without_the_owner_address"])
def test_anyone_who_is_not_an_admin_is_403_and_writes_nothing(site, who):
    client, db = site
    assert _post(client, who).status_code == 403
    assert db.opening_corrections.writes == []


@pytest.mark.parametrize("who", ["admin", "super_admin"])
def test_an_admin_can_still_correct_a_lesson(site, who):
    client, db = site
    response = _post(client, who)
    assert response.status_code == 200, response.text
    assert response.json()["success"] is True
    assert len(db.opening_corrections.writes) == 1


def test_every_route_that_edits_lessons_for_everyone_is_gated():
    """The whole list, so a new one cannot be added open."""
    import routes.admin_openings as admin_openings

    gated = [r for r in openings.router.routes if r.path == "/openings/corrections"]
    assert [d.call for r in gated for d in r.dependant.dependencies] == [admin.require_admin]
    source = open(admin_openings.__file__, encoding="utf8").read()
    assert source.count("@router.") == source.count("    _ensure_authenticated_admin(user)")
