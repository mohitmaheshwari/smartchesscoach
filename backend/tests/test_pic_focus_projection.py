"""Default-off and evidence-contract tests for the PIC focus projection."""

import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services.focus_bridge import (
    _instruction_fields_eligible,
    _pic_fields_eligible,
    get_pic_focus_projection,
)
from services.destination_safety_detector import FACT_VERSION, LEGACY_FACT_VERSION


class _AsyncRows:
    def __init__(self, rows):
        self.rows = rows

    async def to_list(self, length=None):
        return list(self.rows[:length] if length else self.rows)

    def __aiter__(self):
        self._iterator = iter(self.rows)
        return self

    async def __anext__(self):
        try:
            return next(self._iterator)
        except StopIteration:
            raise StopAsyncIteration


class _ObservationCursor(_AsyncRows):
    def sort(self, *args):
        return self

    def limit(self, length):
        self.rows = self.rows[:length]
        return self


class _Observations:
    def __init__(self, diagnosis_count=2, decisions=6, misses=1):
        self.diagnosis_count = diagnosis_count
        self.decisions = decisions
        self.misses = misses
        self.queries = []

    async def count_documents(self, query):
        self.queries.append(query)
        return self.diagnosis_count

    def find(self, query, projection=None):
        self.queries.append(query)
        return _ObservationCursor([
            {"game_id": "g1", "move_number": 8, "move_san": "Ng5"}
        ])

    def aggregate(self, pipeline):
        self.queries.append(pipeline[0]["$match"])
        return _AsyncRows([
            {"decisions": self.decisions, "misses": self.misses}
        ])


class _Users:
    def __init__(self, role):
        self.role = role

    async def find_one(self, query, projection=None):
        return {"role": self.role}


class _Games:
    def __init__(self, rows=None):
        self.rows = list(rows or [])

    async def distinct(self, field, query):
        return ["g1"]

    def find(self, query, projection=None):
        return _AsyncRows(self.rows)


class _LearningSessions:
    def find(self, query, projection=None):
        return _AsyncRows([])


class _Rows:
    """A collection read by name (db["..."]): find_one matches plain fields."""
    def __init__(self, rows=None):
        self.rows = list(rows or [])

    async def find_one(self, query, projection=None):
        return next((dict(r) for r in self.rows
                     if all(r.get(k) == v for k, v in query.items())), None)


class _DB:
    def __init__(self, role="admin"):
        self.users = _Users(role)
        self.games = _Games()
        self.learning_sessions = _LearningSessions()
        self.move_observations = _Observations()
        self.named = {}

    def __getitem__(self, name):
        # complete_coaching_access reads its target lock and the student's
        # baseline by collection name. Empty unless a test seeds them.
        return self.named.setdefault(name, _Rows())


@pytest.fixture(autouse=True)
def _default_switches(monkeypatch):
    """These tests are about the PIC flag and its default roles. A test
    environment that widens the roles or turns the complete coaching system
    on would change the answer, so pin both to the code's defaults."""
    for name in ("PERSONAL_IMPROVEMENT_CYCLE_ROLES", "COMPLETE_COACHING_SYSTEM_V1_ENABLED",
                 "PERSONALIZED_GAME_REVIEW_COACH_ROLLOUT", "PERSONALIZED_GAME_REVIEW_COACH_ENABLED"):
        monkeypatch.delenv(name, raising=False)


FOCUS = {
    "topic_key": "piece_safety",
    "started_at": "2026-08-01T00:00:00+00:00",
    "instruction_id": "inst-1",
    "instruction_text": "Before moving, ask what changed after their move.",
    "proof_eligibility": "verified",
    "evidence_summary": {
        "baseline": {"decisions": 20, "misses": 4, "handled": 16}
    },
}


@pytest.fixture(autouse=True)
def _clean_pic_env(monkeypatch):
    monkeypatch.delenv("PERSONAL_IMPROVEMENT_CYCLE_ENABLED", raising=False)
    monkeypatch.delenv("PERSONAL_IMPROVEMENT_CYCLE_ROLES", raising=False)
    yield


@pytest.mark.asyncio
async def test_flag_off_returns_none_without_touching_db():
    assert await get_pic_focus_projection(None, "u1", focus=FOCUS) is None


@pytest.mark.asyncio
async def test_flag_on_still_fails_closed_for_real_user(monkeypatch):
    monkeypatch.setenv("PERSONAL_IMPROVEMENT_CYCLE_ENABLED", "true")
    assert await get_pic_focus_projection(_DB(role="user"), "u1", focus=FOCUS) is None


@pytest.mark.asyncio
async def test_admin_projection_uses_only_see_backed_and_exact_fact(monkeypatch):
    monkeypatch.setenv("PERSONAL_IMPROVEMENT_CYCLE_ENABLED", "true")
    db = _DB(role="admin")
    projection = await get_pic_focus_projection(db, "u1", focus=FOCUS)

    assert projection["enabled"] is True
    assert projection["eligible"] is True
    assert projection["evidence"]["verdict"] == "measurement_pending"
    assert projection["evidence"]["baseline"]["misses"] == 4
    assert projection["evidence"]["since_focus"] == {
        "decisions": 6,
        "misses": 1,
        "handled": 5,
    }
    assert projection["learner_state"]["label"] == "Learning"
    assert any(q.get("schema_version") == {"$gte": 16} for q in db.move_observations.queries if isinstance(q, dict))
    assert any(q.get("piece_safety_decision.version") == "piece_safety.d_live.v1" for q in db.move_observations.queries if isinstance(q, dict))


@pytest.mark.asyncio
async def test_exact_plan_focus_uses_v18_fact_and_normalized_game_dates(monkeypatch):
    monkeypatch.setenv("PERSONAL_IMPROVEMENT_CYCLE_ENABLED", "true")
    db = _DB(role="admin")
    db.games = _Games([
        {"game_id": "old", "date_played": "2026.07.31"},
        {"game_id": "new", "date_played": "2026.08.02"},
    ])
    focus = {
        **FOCUS,
        "focus_kind": "piece_safety/destination_safety_exact",
        "detector_quality_id": "gap:piece_safety:destination_safety_exact",
        "proof_detector_id": FACT_VERSION,
    }
    projection = await get_pic_focus_projection(db, "u1", focus=focus)

    assert projection["focus_kind"] == "piece_safety/destination_safety_exact"
    assert projection["diagnosis"]["detector_id"] == FACT_VERSION
    assert projection["evidence"]["proof_detector_id"] == FACT_VERSION
    exact_queries = [
        query for query in db.move_observations.queries
        if isinstance(query, dict)
        and "destination_safety_exact.version" in query
    ]
    assert exact_queries
    assert all(query["schema_version"] == {"$gte": 18} for query in exact_queries)
    assert all(
        query["destination_safety_exact.version"] == FACT_VERSION
        for query in exact_queries
    )
    assert any(query.get("game_id") == {"$in": ["new"]} for query in exact_queries)


@pytest.mark.asyncio
async def test_stale_focus_reads_only_its_pinned_v1_evidence(monkeypatch):
    monkeypatch.setenv("PERSONAL_IMPROVEMENT_CYCLE_ENABLED", "true")
    db = _DB(role="admin")
    focus = {
        **FOCUS,
        "focus_kind": "piece_safety/destination_safety_exact",
        "detector_quality_id": "gap:piece_safety:destination_safety_exact",
        "proof_detector_id": LEGACY_FACT_VERSION,
    }

    projection = await get_pic_focus_projection(db, "u1", focus=focus)

    assert projection["diagnosis"]["detector_id"] == LEGACY_FACT_VERSION
    assert projection["evidence"]["proof_detector_id"] == LEGACY_FACT_VERSION
    exact_queries = [
        query for query in db.move_observations.queries
        if isinstance(query, dict)
        and "destination_safety_exact.version" in query
    ]
    assert exact_queries
    assert all(
        query["destination_safety_exact.version"] == LEGACY_FACT_VERSION
        for query in exact_queries
    )
    assert projection["evidence"]["proof_detector_id"] == LEGACY_FACT_VERSION
    exact_queries = [
        query for query in db.move_observations.queries
        if isinstance(query, dict)
        and "destination_safety_exact.version" in query
    ]
    assert exact_queries
    assert all(
        query["destination_safety_exact.version"] == LEGACY_FACT_VERSION
        for query in exact_queries
    )


@pytest.mark.asyncio
async def test_unpinned_historical_exact_focus_reads_v1_until_migrated(
    monkeypatch,
):
    monkeypatch.setenv("PERSONAL_IMPROVEMENT_CYCLE_ENABLED", "true")
    db = _DB(role="admin")
    focus = {
        **FOCUS,
        "focus_kind": None,
        "detector_quality_id": "gap:piece_safety:destination_safety_exact",
        "proof_detector_id": None,
    }

    projection = await get_pic_focus_projection(db, "u1", focus=focus)

    assert projection["diagnosis"]["detector_id"] == LEGACY_FACT_VERSION


@pytest.mark.asyncio
async def test_transitioning_exact_focus_uses_stored_evidence_not_mixed_rows(
    monkeypatch,
):
    monkeypatch.setenv("PERSONAL_IMPROVEMENT_CYCLE_ENABLED", "true")
    db = _DB(role="admin")
    focus = {
        **FOCUS,
        "focus_kind": "piece_safety/destination_safety_exact",
        "detector_quality_id": "gap:piece_safety:destination_safety_exact",
        "proof_detector_id": LEGACY_FACT_VERSION,
        "picker_evidence_count": 4,
        "evidence_summary": {
            "baseline": {"decisions": 20, "misses": 4, "handled": 16},
            "recent": {"decisions": 3, "misses": 1, "handled": 2},
        },
        "detector_version_transition": {
            "status": "rewriting_observations",
            "to_version": FACT_VERSION,
        },
    }

    projection = await get_pic_focus_projection(db, "u1", focus=focus)

    assert projection["state"] == "evidence_updating"
    assert projection["eligible"] is True
    assert projection["evidence"]["available"] == {
        "decisions": 20,
        "misses": 4,
        "handled": 16,
    }
    assert projection["evidence"]["since_focus"] == {
        "decisions": 3,
        "misses": 1,
        "handled": 2,
    }
    assert projection["diagnosis"]["examples"] == []
    assert db.move_observations.queries == []


def test_pic_flag_can_authorize_same_canonical_instruction(monkeypatch):
    monkeypatch.setenv("PERSONAL_IMPROVEMENT_CYCLE_ENABLED", "true")
    assert _pic_fields_eligible("admin") is True
    assert _instruction_fields_eligible("admin") is True
    assert _pic_fields_eligible("user") is False


def _complete_coaching_on(monkeypatch):
    monkeypatch.setenv("PERSONAL_IMPROVEMENT_CYCLE_ENABLED", "true")
    monkeypatch.setenv("COMPLETE_COACHING_SYSTEM_V1_ENABLED", "true")
    monkeypatch.setenv("PERSONALIZED_GAME_REVIEW_COACH_ENABLED", "true")
    monkeypatch.setenv("PERSONALIZED_GAME_REVIEW_COACH_ROLLOUT", "all")


@pytest.mark.asyncio
async def test_complete_coaching_without_a_locked_target_still_fails_closed(monkeypatch):
    """The complete coaching route needs a locked target and the student's
    baseline (complete_coaching_access). Without them a real user gets no
    projection, even with every switch on."""
    _complete_coaching_on(monkeypatch)
    assert await get_pic_focus_projection(_DB(role="user"), "u1", focus=FOCUS) is None


@pytest.mark.asyncio
async def test_complete_coaching_with_target_and_baseline_opens_it(monkeypatch):
    from services import complete_coaching_access as cca
    _complete_coaching_on(monkeypatch)
    db = _DB(role="user")
    db.named[cca.TARGET_COLLECTION] = _Rows([{"_id": cca.TARGET_LOCK_ID, "status": "locked"}])
    db.named[cca.BASELINE_COLLECTION] = _Rows([{"_id": "b1", "user_id": "u1",
                                                "baseline_version": cca.BASELINE_VERSION,
                                                "target_lock_id": cca.TARGET_LOCK_ID}])
    projection = await get_pic_focus_projection(db, "u1", focus=FOCUS)
    assert projection and projection["enabled"] is True

