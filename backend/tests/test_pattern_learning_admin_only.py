"""A shared coaching rule changes what every student is told, so only an admin
may put one live. A student's "this is wrong" note used to be able to: it wrote
rules and corrections that were read for everybody, and could approve itself.

The real routers, sign-in check, admin gate and learning service run here; the
database and the language model are stand-ins."""
import asyncio
import copy
import os
import sys

import pytest

pytest.importorskip("fastapi")
from fastapi import FastAPI
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import routes.admin as admin
import routes.auth as auth
import routes.coach_advanced as coach_advanced
import routes.feedback as feedback
import services.pattern_learning.auto_correction_service as auto_correction
from services.pattern_learning.pattern_learner import LearnedRule

OWNER = "owner@example.com"
ACCOUNTS = {
    "student": {"email": "student@example.com", "role": "user"},
    "owner_address_without_the_role": {"email": OWNER, "role": "user"},
    "role_without_the_owner_address": {"email": "other@example.com", "role": "admin"},
    "admin": {"email": OWNER, "role": "admin"},
}
NOT_ADMINS = [who for who in ACCOUNTS if who != "admin"]
BASE = "/api/coach/pattern-learning"
ADMIN_ONLY = [
    ("post", "/approve-rule", {"rule_id": "lr_1"}),
    ("post", "/reject-rule", {"rule_id": "lr_1"}),
    ("post", "/process-pending-feedback", {}),
    ("post", "/pattern-quality/optimize", {}),
    ("get", "/pending-feedback", None),
    ("get", "/pending-rules", None),
    ("post", "/tag-feedback", {"game_id": "g", "current_tag": "missed_fork",
                               "correct_tag": "hung_piece"}),
    ("get", "/tag-feedback/pending", None),
]
NOTE = {
    "position_fen": "r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 0 1",
    "move_played": "f3g5",
    "system_classification": "MISSED_FORK",
    "correct_classification": "HUNG_PIECE",
    "user_explanation": "The knight forks my king and queen",
    "pv_after_played": ["d8g5", "c4f7"],
}
# What every student is served.
SHARED = ["smart_patterns", "concrete_patterns", "tag_correction_patterns"]


def _matches(row, query):
    for key, want in query.items():
        have = row.get(key)
        if isinstance(want, dict):
            if "$nin" in want and have in want["$nin"]:
                return False
            if "$in" in want and have not in want["$in"]:
                return False
        elif have != want:
            return False
    return True


class _Cursor:
    def __init__(self, rows):
        self.rows = rows

    def sort(self, *_args):
        return self

    def limit(self, n):
        self.rows = self.rows[:n]
        return self

    async def to_list(self, length=None):
        return copy.deepcopy(self.rows)


class _Collection:
    def __init__(self):
        self.rows = []

    def find(self, query=None, *_args):
        return _Cursor([r for r in self.rows if _matches(r, query or {})])

    async def find_one(self, query, *_args, **_kwargs):
        rows = await self.find(query).to_list()
        return rows[0] if rows else None

    async def count_documents(self, query):
        return len(self.find(query).rows)

    async def insert_one(self, row):
        self.rows.append(copy.deepcopy(row))
        return type("R", (), {"inserted_id": len(self.rows)})

    async def update_one(self, query, update, upsert=False):
        rows = self.find(query).rows
        if not rows and upsert:
            rows = [dict(query)]
            self.rows += rows
        for row in rows[:1]:
            row.update(update.get("$set", {}))
            for key, n in update.get("$inc", {}).items():
                row[key] = row.get(key, 0) + n


class _Db:
    def __init__(self):
        self._all = {}

    def __getitem__(self, name):
        return self._all.setdefault(name, _Collection())

    __getattr__ = __getitem__


class _SureOfItself:
    """A model that is as confident as it can be about the rule it wrote."""

    async def generate_corrected_explanation(self, feedback):
        return "Your knight was left with no defender."

    async def analyze_feedback(self, feedback):
        return {"analysis": "ok"}

    async def generate_rule(self, feedback, analysis):
        return LearnedRule(
            rule_id="lr_1", pattern="HUNG_PIECE", confidence=1.0,
            detection_signals=["knight captured"],
            explanation_template="The student wrote this.",
            source_feedback_id=feedback["feedback_id"])


@pytest.fixture()
def site(monkeypatch):
    db = _Db()
    for who, account in ACCOUNTS.items():
        db.users.rows.append({"user_id": who, "name": who, **account})
        db.user_sessions.rows.append({"session_token": who, "user_id": who})
    service = auto_correction.AutoCorrectionService()
    service.db._db = db
    service.learner = _SureOfItself()
    monkeypatch.setattr(auto_correction, "_service_instance", service)
    for module in (auth, feedback, coach_advanced):
        monkeypatch.setattr(module, "db", db)
    monkeypatch.setattr(auth, "DEV_MODE", False)
    monkeypatch.setattr(admin, "_ADMIN_EMAILS", {OWNER})
    app = FastAPI()
    app.include_router(feedback.router, prefix="/api")
    app.include_router(coach_advanced.router, prefix="/api")
    return TestClient(app), db, service


def _call(client, method, path, body=None, who=None):
    headers = {"Cookie": f"session_token={who}"} if who else {}
    return client.request(method.upper(), BASE + path, json=body, headers=headers)


def _live_rules(service):
    return asyncio.run(service.db.get_active_rules())


def _correction_shown_to_others(service):
    return asyncio.run(service.get_correction_for_position(
        NOTE["position_fen"], NOTE["move_played"], NOTE["pv_after_played"], "MISSED_FORK"))


@pytest.mark.parametrize("method,path,body", ADMIN_ONLY)
def test_signed_out_is_401(site, method, path, body):
    assert _call(site[0], method, path, body).status_code == 401


@pytest.mark.parametrize("who", NOT_ADMINS)
@pytest.mark.parametrize("method,path,body", ADMIN_ONLY)
def test_anyone_who_is_not_an_admin_is_403_and_writes_nothing(site, method, path, body, who):
    client, db, _ = site
    before = copy.deepcopy({n: c.rows for n, c in db._all.items()})
    assert _call(client, method, path, body, who).status_code == 403
    assert {n: c.rows for n, c in db._all.items() if c.rows or n in before} == before


@pytest.mark.parametrize("method,path,body", ADMIN_ONLY)
def test_an_admin_still_gets_in(site, method, path, body):
    response = _call(site[0], method, path, body, "admin")
    assert response.status_code == 200, response.text


def test_signed_out_feedback_is_401(site):
    assert _call(site[0], "post", "/feedback", NOTE).status_code == 401


@pytest.mark.parametrize("who", ["student", "admin"])
def test_feedback_changes_nothing_for_anyone_else(site, who):
    """Even when the model is certain, and even when an admin sends the note."""
    client, db, service = site
    response = _call(client, "post", "/feedback", NOTE, who)
    assert response.status_code == 200, response.text
    assert response.json()["learning_status"] == "pending_review"
    assert response.json()["corrected_explanation"]

    assert [r["status"] for r in db.pattern_feedback.rows] == ["pending"]
    assert [r["status"] for r in db.learned_rules.rows] == ["pending_review"]
    assert [r["status"] for r in db.verified_corrections.rows] == ["pending_review"]
    assert _live_rules(service) == []
    assert _correction_shown_to_others(service) is None
    for name in SHARED:
        assert db[name].rows == [], name


def test_an_admin_puts_a_rule_live_and_can_take_it_down(site):
    client, db, service = site
    _call(client, "post", "/feedback", NOTE, "student")
    waiting = _call(client, "get", "/pending-rules", who="admin").json()
    assert [r["rule_id"] for r in waiting["rules"]] == ["lr_1"]

    _call(client, "post", "/approve-rule", {"rule_id": "lr_1"}, "admin")
    assert [r["rule_id"] for r in _live_rules(service)] == ["lr_1"]
    _call(client, "post", "/reject-rule", {"rule_id": "lr_1"}, "admin")
    assert _live_rules(service) == []


def test_an_admin_puts_a_correction_live_and_can_take_it_down(site):
    client, db, service = site
    _call(client, "post", "/feedback", NOTE, "student")
    waiting = _call(client, "get", "/pending-rules", who="admin").json()
    correction_id = waiting["corrections"][0]["correction_id"]

    _call(client, "post", "/approve-rule", {"rule_id": correction_id}, "admin")
    assert _correction_shown_to_others(service)["correction_id"] == correction_id
    _call(client, "post", "/reject-rule", {"rule_id": correction_id}, "admin")
    assert _correction_shown_to_others(service) is None


def test_a_correction_saved_before_this_change_is_left_as_it_was(site):
    _, db, service = site
    db.verified_corrections.rows.append({
        "correction_id": "corr_old", "is_sequential": True,
        "attacker_piece": service._extract_attacker_piece(
            NOTE["pv_after_played"], NOTE["position_fen"])})
    assert _correction_shown_to_others(service)["correction_id"] == "corr_old"


def test_the_count_script_tells_admins_from_everyone_else(site):
    from scripts.count_shared_coaching_rules import count_live_rules

    _, db, _ = site
    for who in ("student", "role_without_the_owner_address", "admin"):
        db.pattern_feedback.rows.append({"feedback_id": f"fb_{who}", "user_id": who})
        db.learned_rules.rows.append({"status": "active", "source_feedback_id": f"fb_{who}",
                                      "status_reason": "Approved by auto"})
    db.learned_rules.rows.append({"status": "active", "source_feedback_id": "fb_gone"})
    db.learned_rules.rows.append({"status": "pending_review", "source_feedback_id": "fb_student"})
    assert asyncio.run(count_live_rules(db))["learned_rules"] == {
        "live": 4, "from_admin": 1, "from_non_admin": 2, "author_unknown": 1,
        "approved_by_nobody": 3}
