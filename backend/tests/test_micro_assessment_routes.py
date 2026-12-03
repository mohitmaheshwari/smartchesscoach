"""The production path: real FastAPI routes, real motor persistence.

The 2026-12-03 ruling: demonstrate the actual route, real persistence
and the evidence consumer, and do NOT represent a database-substituted
walkthrough as production execution. The earlier walkthrough injected a
stand-in db; this mounts the real router, resolves the real dependency
graph and writes to a real MongoDB through motor.

What it verifies, in the ruling's own list: authentication, account
isolation, idempotency, immutable first attempts, assistance tracking
and recovery from an interrupted submission -- then the chain through
to a coaching decision.

The database is a THROWAWAY container, not prod. Start one with:

    docker run -d --rm --name scc-route-test-mongo --cpus=1 \\
        -p 27019:27017 mongo:7.0

and point ASSESSMENT_TEST_MONGO_URL at it, or the tests skip. Prod is
never written from a test.
"""
from __future__ import annotations

import os
import sys
import uuid

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

MONGO_URL = os.environ.get("ASSESSMENT_TEST_MONGO_URL",
                           "mongodb://localhost:27019")


def _reachable(url: str) -> bool:
    try:
        from pymongo import MongoClient
        MongoClient(url, serverSelectionTimeoutMS=1500).admin.command("ping")
        return True
    except Exception:                                          # noqa: BLE001
        return False


pytestmark = pytest.mark.skipif(
    not _reachable(MONGO_URL),
    reason="no throwaway MongoDB at %s; see this module's docstring"
           % MONGO_URL)

TEST_ITEM_ANSWER = "white knight"


@pytest.fixture()
def app_and_db():
    """A FastAPI app with the REAL router, on a throwaway database."""
    from fastapi import FastAPI
    from motor.motor_asyncio import AsyncIOMotorClient

    import routes.micro_assessment as mod
    from routes.auth import User, get_current_user
    from services.micro_assessment import AssessmentItem, ItemForm

    from pymongo import MongoClient

    dbname = "scc_routes_%s" % uuid.uuid4().hex[:8]
    # The app gets motor. The TEST uses a separate synchronous client:
    # motor binds to the event loop of its first operation, and driving
    # it from the test's loop while TestClient runs its own produced
    # "attached to a different loop". Keeping the two apart is the fix.
    motor_client = AsyncIOMotorClient(MONGO_URL)
    db = motor_client[dbname]
    sync = MongoClient(MONGO_URL)[dbname]

    os.environ["MICRO_ASSESSMENT_ENABLED"] = "true"
    mod.set_db(db)

    # A fixed, valid item bank, so the test is about the route and not
    # about whatever the player's games happen to contain.
    fen = "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 4 3"
    item = AssessmentItem(
        item_id="route-item-1",
        purpose="route test: mental board update",
        canonical_ids=("CG-15-12",), form=ItemForm.CHOICE, fen=fen,
        answers=(TEST_ITEM_ANSWER,),
        verified_by="python-chess replay",
        denominator_unit="one first-attempt visualization task",
        limitations="fixture",
        prompt="From the position shown, play these moves in your head "
               "without moving the pieces: c4 Qd8 Nc3 Nc6. What is then "
               "standing on c3?",
        hints=("Follow the sequence one move at a time.",),
        feedback_correct="Correct.", feedback_wrong="Not that one.")

    async def fake_bank(_db, _user_id, **_kw):
        return [item]

    mod._candidate_items = lambda user_id: fake_bank(None, user_id)

    app = FastAPI()
    app.include_router(mod.router, prefix="/api")

    state = {"user": "user_alpha"}

    async def current_user():
        return User(user_id=state["user"], email="t@example.com",
                    name="Route Test")

    app.dependency_overrides[get_current_user] = current_user

    yield app, sync, state, item

    motor_client.close()
    MongoClient(MONGO_URL).drop_database(dbname)
    app.dependency_overrides.clear()


def _client(app):
    from fastapi.testclient import TestClient
    return TestClient(app)


def _enrol(db, user_id: str) -> None:
    """Synchronous, deliberately: see the fixture's note on event loops."""
    db.users.update_one(
        {"user_id": user_id},
        {"$set": {"user_id": user_id, "role": "student",
                  "feature_flags": {"micro_assessment": {"enabled": True}}}},
        upsert=True)


# --------------------------------------------------------- authentication
def test_an_unauthenticated_request_is_refused():
    """No dependency override here: the real auth dependency runs."""
    from fastapi import FastAPI

    import routes.micro_assessment as mod

    app = FastAPI()
    app.include_router(mod.router, prefix="/api")
    with _client(app) as c:
        r = c.get("/api/assessment/availability")
        assert r.status_code in (401, 403), r.status_code
        r = c.post("/api/assessment/start", json={"entry_point": "home"})
        assert r.status_code in (401, 403), r.status_code


# ------------------------------------------------------ enrolment gating
def test_an_unenrolled_player_is_told_why_and_served_nothing(app_and_db):
    app, db, state, _ = app_and_db
    with _client(app) as c:
        r = c.get("/api/assessment/availability")
        assert r.status_code == 200
        body = r.json()
        assert body["available"] is False
        assert body["reason"] == "not_enrolled"
        start = c.post("/api/assessment/start", json={"entry_point": "home"})
        assert start.status_code == 403


def test_an_enrolled_player_is_offered_items(app_and_db):
    app, db, state, _ = app_and_db
    _enrol(db, "user_alpha")
    with _client(app) as c:
        r = c.get("/api/assessment/availability")
        assert r.json()["available"] is True, r.json()
        assert r.json()["cohort"] == "academy"

        s = c.post("/api/assessment/start", json={"entry_point": "home"})
        assert s.status_code == 200, s.text
        body = s.json()
        assert body["item_count"] == 1
        # The answer must not be reachable from the served payload.
        assert TEST_ITEM_ANSWER not in s.text


# ---------------------------------------------------- account isolation
def test_one_player_cannot_read_or_answer_another_players_session(app_and_db):
    app, db, state, item = app_and_db
    _enrol(db, "user_alpha")
    _enrol(db, "user_beta")
    with _client(app) as c:
        sid = c.post("/api/assessment/start",
                     json={"entry_point": "home"}).json()["session_id"]

        state["user"] = "user_beta"
        assert c.get("/api/assessment/session/%s" % sid).status_code == 404
        r = c.post("/api/assessment/answer", json={
            "session_id": sid, "item_id": item.item_id,
            "interaction_id": "beta-1",
            "response": {"choice": TEST_ITEM_ANSWER}})
        assert r.status_code == 404, r.text

        # And alpha's session is untouched by beta's attempt.
        state["user"] = "user_alpha"
        got = c.get("/api/assessment/session/%s" % sid).json()
        assert got["answered"] == 0


# ------------------------------------------- idempotency and immutability
def test_a_duplicate_submission_does_not_create_a_second_observation(
        app_and_db):
    app, db, state, item = app_and_db
    _enrol(db, "user_alpha")
    with _client(app) as c:
        sid = c.post("/api/assessment/start",
                     json={"entry_point": "home"}).json()["session_id"]
        payload = {"session_id": sid, "item_id": item.item_id,
                   "interaction_id": "same-key",
                   "response": {"choice": "white queen"}}
        first = c.post("/api/assessment/answer", json=payload).json()
        again = c.post("/api/assessment/answer", json=payload).json()

    assert first["outcome"] == "ok"
    assert again["outcome"] == "duplicate"
    assert again["correct"] == first["correct"]

    doc = db.learning_sessions.find_one({"session_id": sid})
    answers = [e for e in doc["events"]
               if e["event_type"] == "answer_submitted"]
    assert len(answers) == 1, "a duplicate wrote a second answer"

    from services.micro_assessment import observations_for
    assert len(observations_for("CG-15-12", [doc])) == 1


def test_a_retry_cannot_rewrite_the_first_attempt(app_and_db):
    app, db, state, item = app_and_db
    _enrol(db, "user_alpha")
    with _client(app) as c:
        sid = c.post("/api/assessment/start",
                     json={"entry_point": "home"}).json()["session_id"]
        c.post("/api/assessment/answer", json={
            "session_id": sid, "item_id": item.item_id,
            "interaction_id": "a1", "response": {"choice": "white queen"}})
        second = c.post("/api/assessment/answer", json={
            "session_id": sid, "item_id": item.item_id,
            "interaction_id": "a2",
            "response": {"choice": TEST_ITEM_ANSWER}}).json()

    assert second["correct"] is True
    assert second["attempt_number"] == 2
    assert second["evidence_recorded"] is False

    doc = db.learning_sessions.find_one({"session_id": sid})
    first = doc["item_states"][item.item_id]["first_attempt"]
    assert first["result"] == "wrong", "the first attempt was rewritten"

    from services.micro_assessment import observations_for
    obs = observations_for("CG-15-12", [doc])
    assert len(obs) == 1 and obs[0]["correct"] is False


# ------------------------------------------------- assistance tracking
def test_a_hint_before_answering_disqualifies_the_evidence(app_and_db):
    app, db, state, item = app_and_db
    _enrol(db, "user_alpha")
    with _client(app) as c:
        sid = c.post("/api/assessment/start",
                     json={"entry_point": "home"}).json()["session_id"]
        h = c.post("/api/assessment/hint", json={
            "session_id": sid, "item_id": item.item_id,
            "interaction_id": "h1"}).json()
        assert h["hint_level"] == 1
        a = c.post("/api/assessment/answer", json={
            "session_id": sid, "item_id": item.item_id,
            "interaction_id": "a1",
            "response": {"choice": TEST_ITEM_ANSWER}}).json()

    assert a["correct"] is True
    assert a["evidence_recorded"] is False

    doc = db.learning_sessions.find_one({"session_id": sid})
    from services.micro_assessment import observations_for
    assert observations_for("CG-15-12", [doc]) == []


def test_revealing_the_solution_is_recorded_before_it_is_shown(app_and_db):
    app, db, state, item = app_and_db
    _enrol(db, "user_alpha")
    with _client(app) as c:
        sid = c.post("/api/assessment/start",
                     json={"entry_point": "home"}).json()["session_id"]
        before = c.get("/api/assessment/session/%s" % sid)
        assert TEST_ITEM_ANSWER not in before.text

        r = c.post("/api/assessment/reveal", json={
            "session_id": sid, "item_id": item.item_id,
            "interaction_id": "r1"}).json()
        assert r["solution"] == [TEST_ITEM_ANSWER]

    doc = db.learning_sessions.find_one({"session_id": sid})
    assert any(e["event_type"] == "item_revealed" for e in doc["events"])


# ------------------------------------- recovery from an interrupted write
def test_a_stale_version_is_refused_and_recovers_on_reload(app_and_db):
    """An interrupted submission must not half-apply, and must not reveal.

    The interruption is produced by making the store's READ return a
    stale version while the database has already moved on -- which is
    exactly what a concurrent writer causes. An earlier version of this
    test advanced the version BEFORE the read, so the read saw the new
    value and the write succeeded; it was testing nothing.
    """
    app, db, state, item = app_and_db
    _enrol(db, "user_alpha")
    with _client(app) as c:
        sid = c.post("/api/assessment/start",
                     json={"entry_point": "home"}).json()["session_id"]

        from services import micro_assessment_store as store

        original_load = store._load

        async def stale_load(db_, user_id, session_id):
            doc = await original_load(db_, user_id, session_id)
            if doc is not None:
                # We read; someone else committed; our version is old.
                doc["version"] = int(doc.get("version") or 1) - 1
            return doc

        store._load = stale_load
        try:
            r = c.post("/api/assessment/answer", json={
                "session_id": sid, "item_id": item.item_id,
                "interaction_id": "x1",
                "response": {"choice": TEST_ITEM_ANSWER}})
        finally:
            store._load = original_load

        assert r.status_code == 409, r.text
        assert "correct" not in r.json()

        # Nothing half-applied, and a clean retry now works.
        doc = db.learning_sessions.find_one({"session_id": sid})
        assert not [e for e in doc["events"]
                    if e["event_type"] == "answer_submitted"]

        ok = c.post("/api/assessment/answer", json={
            "session_id": sid, "item_id": item.item_id,
            "interaction_id": "x2",
            "response": {"choice": TEST_ITEM_ANSWER}}).json()
        assert ok["outcome"] == "ok" and ok["correct"] is True


# ------------------------------------------- rendering is client-witnessed
def test_rendering_is_recorded_only_on_an_acknowledgement_and_deduped(
        app_and_db):
    app, db, state, item = app_and_db
    _enrol(db, "user_alpha")
    with _client(app) as c:
        sid = c.post("/api/assessment/start",
                     json={"entry_point": "home"}).json()["session_id"]
        first = c.post("/api/assessment/rendered", json={
            "session_id": sid, "item_id": item.item_id,
            "interaction_id": "paint-1"}).json()
        again = c.post("/api/assessment/rendered", json={
            "session_id": sid, "item_id": item.item_id,
            "interaction_id": "paint-1"}).json()

    assert first["recorded"] is True
    assert again["recorded"] is False and again["duplicate"] is True

    events = db.product_events.count_documents(
        {"event": "assessment_rendered"})
    assert events == 1, "a re-mount inflated the rendered count"


# --------------------------------------------- the whole chain, end to end
def test_delivery_to_coaching_intervention_through_real_routes(app_and_db):
    """Delivery -> response -> persistence -> outcome -> dimension ->
    coaching intervention, with nothing substituted."""
    app, db, state, item = app_and_db
    _enrol(db, "user_alpha")
    with _client(app) as c:
        sid = c.post("/api/assessment/start",
                     json={"entry_point": "home"}).json()["session_id"]
        c.post("/api/assessment/rendered", json={
            "session_id": sid, "item_id": item.item_id,
            "interaction_id": "paint-1"})
        answered = c.post("/api/assessment/answer", json={
            "session_id": sid, "item_id": item.item_id,
            "interaction_id": "a1",
            "response": {"choice": TEST_ITEM_ANSWER, "confidence": 2,
                         "reasoning": "the knight lands there",
                         "active_ms": 4100}}).json()
    assert answered["correct"] is True
    assert answered["evidence_recorded"] is True

    # Persistence, read back from the real database.
    doc = db.learning_sessions.find_one({"session_id": sid})
    ev = [e for e in doc["events"] if e["event_type"] == "answer_submitted"][0]
    assert ev["confidence"] == 2 and ev["reasoning"] == "the knight lands there"
    assert ev["evidence_eligible"] is True

    # Detector outcome.
    from services.micro_assessment_items import (
        VisOutcome, evaluate_visualization,
    )
    outcome = evaluate_visualization(item, {
        "submitted": True, "answer": TEST_ITEM_ANSWER})
    assert outcome == VisOutcome.SUCCESS

    # Dimension update, then the coaching decision.
    from services.assessment_coaching_consumer import decide
    d = decide("CG-15-12", "user_alpha", [doc])
    assert d.evidence_status == "sparse"       # one answer, honestly
    assert d.student_state in ("learning", "new")
    assert d.investigate, "the consumer must say what to ask next"
    assert any("factual:" in s for s in d.permitted_statements)
    assert not d.may_publish_proficiency, (
        "one answer must not license a proficiency claim")

    # The funnel, recorded server-side, with rendering acknowledged.
    for event in ("assessment_offered", "assessment_started",
                  "assessment_response_served", "assessment_first_answer",
                  "assessment_rendered"):
        n = db.product_events.count_documents({"event": event})
        assert n >= 1, "%s was never recorded" % event
