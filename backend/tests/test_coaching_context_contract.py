"""Contract tests for the default-off canonical coaching context."""

import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services.focus_bridge import (
    _build_review_surface_context,
    build_coaching_context,
    coaching_context_visible_in_mode,
    coaching_session_payload_for_mode,
    validate_coaching_context,
)


class _Collection:
    def __init__(self, doc=None):
        self.doc = doc

    async def find_one(self, query, projection=None):
        return dict(self.doc) if self.doc else None


class _Cursor:
    def __init__(self, rows):
        self.rows = list(rows)

    async def to_list(self, length=None):
        return list(self.rows if length is None else self.rows[:length])


class _Observations:
    def __init__(self, rows=None):
        self.rows = list(rows or [])
        self.queries = []

    def find(self, query, projection=None):
        self.queries.append((query, projection))
        return _Cursor(self.rows)


class _DB:
    def __init__(self, focus=None, role="admin", observations=None):
        self.user_active_focus = _Collection(focus)
        self.users = _Collection({"role": role})
        self.move_observations = _Observations(observations)

    def __getitem__(self, name):
        return getattr(self, name)


PRIMARY = {
    "_id": "focus-1",
    "user_id": "u1",
    "type": "weakness",
    "status": "active",
    "topic_key": "piece_safety",
    "coaching_label": "Keeping your pieces safe",
    "coaching_narrative": "Your loose pieces are costing you games.",
    "detector_quality_id": "gap:piece_safety:simple_hang",
    "instruction_id": "instruction-1",
    "instruction_text": "Before every move, ask: can this piece be taken?",
    "instruction_version": 1,
    "runners_up": [],
}


@pytest.fixture(autouse=True)
def _flags(monkeypatch):
    monkeypatch.delenv("COACHING_CONTEXT_V1_ENABLED", raising=False)
    monkeypatch.delenv("PERSONAL_IMPROVEMENT_CYCLE_ENABLED", raising=False)
    monkeypatch.setenv("PWC_SURVIVING_INSTRUCTION_ENABLED", "true")
    # These tests exercise the cross-surface contract after a detector has
    # been promoted. Production simple_hang is deliberately Shadow now, so
    # grant only this synthetic fixture Plan authority inside this test file.
    import services.detector_quality as quality
    real_is_authorized = quality.is_authorized
    real_can_influence = quality.can_influence
    test_quality_id = "gap:piece_safety:simple_hang"
    monkeypatch.setattr(
        quality,
        "is_authorized",
        lambda quality_id, surface: (
            True if quality_id == test_quality_id
            else real_is_authorized(quality_id, surface)
        ),
    )
    monkeypatch.setattr(
        quality,
        "can_influence",
        lambda quality_id, surface: (
            True if quality_id == test_quality_id
            else real_can_influence(quality_id, surface)
        ),
    )


def _run(awaitable):
    return asyncio.run(awaitable)


def test_flag_off_is_none_and_does_not_touch_db():
    assert _run(build_coaching_context(None, "u1", surface="home")) is None


def test_no_focus_is_explicit_and_never_uses_a_rival_fallback(monkeypatch):
    monkeypatch.setenv("COACHING_CONTEXT_V1_ENABLED", "true")
    context = _run(build_coaching_context(_DB(), "u1", surface="home"))

    assert validate_coaching_context(context) == context
    assert context["schema_version"] == "coaching_context.v1"
    assert context["state"] == "no_focus"
    assert context["primary_focus"] is None
    assert context["supporting_focuses"] == []
    assert context["evidence"]["verdict"] == "insufficient_evidence"
    assert context["rollout"] == {"eligible": True, "reason": "enabled"}


def test_missing_role_is_an_ordinary_user_in_the_context_cohort(monkeypatch):
    monkeypatch.setenv("COACHING_CONTEXT_V1_ENABLED", "true")
    monkeypatch.setenv("COACHING_CONTEXT_V1_ROLES", "user")

    context = _run(
        build_coaching_context(_DB(PRIMARY, role=None), "u1", surface="coach_play")
    )

    assert context["state"] == "primary_only"
    assert context["primary_focus"]["instruction_id"] == "instruction-1"
    assert context["primary_focus"]["instruction_text"] == PRIMARY["instruction_text"]


def test_context_flag_alone_can_read_the_stored_instruction(monkeypatch):
    monkeypatch.setenv("COACHING_CONTEXT_V1_ENABLED", "true")
    monkeypatch.delenv("PWC_SURVIVING_INSTRUCTION_ENABLED", raising=False)
    monkeypatch.delenv("PERSONAL_IMPROVEMENT_CYCLE_ENABLED", raising=False)

    context = _run(
        build_coaching_context(_DB(PRIMARY), "u1", surface="home")
    )

    assert context["state"] == "primary_only"
    assert context["primary_focus"]["instruction_id"] == "instruction-1"
    assert context["primary_focus"]["instruction_text"] == PRIMARY["instruction_text"]


def test_flag_on_still_preserves_legacy_path_for_ineligible_role(monkeypatch):
    monkeypatch.setenv("COACHING_CONTEXT_V1_ENABLED", "true")
    monkeypatch.setenv(
        "COACHING_CONTEXT_V1_ROLES",
        "admin,super_admin",
    )

    context = _run(
        build_coaching_context(_DB(PRIMARY, role="user"), "u1", surface="home")
    )

    assert context is None


def test_authorized_primary_is_identical_on_all_core_surfaces(monkeypatch):
    monkeypatch.setenv("COACHING_CONTEXT_V1_ENABLED", "true")
    db = _DB(PRIMARY)

    contexts = [
        _run(build_coaching_context(db, "u1", surface=surface))
        for surface in ("home", "review", "training", "coach_play")
    ]

    identities = {
        (
            item["primary_focus"]["focus_id"],
            item["primary_focus"]["instruction_id"],
            item["primary_focus"]["instruction_text"],
        )
        for item in contexts
    }
    assert identities == {
        (
            "focus-1",
            "instruction-1",
            "Before every move, ask: can this piece be taken?",
        )
    }
    assert {item["surface"] for item in contexts} == {
        "home", "review", "training", "coach_play"
    }


def test_real_exact_focus_projects_one_instruction_to_all_core_surfaces(monkeypatch):
    monkeypatch.setenv("COACHING_CONTEXT_V1_ENABLED", "true")
    focus = dict(
        PRIMARY,
        focus_kind="piece_safety/destination_safety_exact",
        detector_quality_id="gap:piece_safety:destination_safety_exact",
        instruction_text=(
            "After choosing your move, ask: can they take the piece I just moved?"
        ),
        instruction_version=2,
    )
    contexts = [
        _run(build_coaching_context(_DB(focus), "u1", surface=surface))
        for surface in ("home", "review", "training", "coach_play")
    ]
    assert {context["state"] for context in contexts} == {"primary_only"}
    assert {
        context["primary_focus"]["detector_quality_id"]
        for context in contexts
    } == {"gap:piece_safety:destination_safety_exact"}
    assert {
        context["primary_focus"]["instruction_text"]
        for context in contexts
    } == {focus["instruction_text"]}


def test_home_context_preserves_transition_and_never_reads_mixed_rows(
    monkeypatch,
):
    monkeypatch.setenv("COACHING_CONTEXT_V1_ENABLED", "true")
    monkeypatch.setenv("PERSONAL_IMPROVEMENT_CYCLE_ENABLED", "true")
    focus = dict(
        PRIMARY,
        focus_kind="piece_safety/destination_safety_exact",
        detector_quality_id="gap:piece_safety:destination_safety_exact",
        proof_detector_id="piece_safety.destination_safety_exact.v1",
        picker_evidence_count=8,
        evidence_summary={
            "baseline": {"decisions": 20, "misses": 8, "handled": 12},
            "recent": {"decisions": 3, "misses": 1, "handled": 2},
        },
        detector_version_transition={
            "status": "rewriting_observations",
            "to_version": "piece_safety.destination_safety_exact.v2",
            "run_id": "internal-only",
        },
    )
    db = _DB(focus)

    async def mastery(*_args, **_kwargs):
        return {"state": "learning", "label": "Learning"}

    monkeypatch.setattr(
        "services.concept_mastery_service.get_pic_mastery_projection",
        mastery,
    )
    context = _run(build_coaching_context(db, "u1", surface="home"))

    assert context["evidence"]["verdict"] == "measurement_pending"
    assert context["evidence"]["message"].startswith(
        "I’m checking your past games again."
    )
    assert db.move_observations.queries == []


def test_support_is_strictly_authorized_and_capped_at_one(monkeypatch):
    monkeypatch.setenv("COACHING_CONTEXT_V1_ENABLED", "true")
    focus = dict(PRIMARY)
    focus["runners_up"] = [
        {
            "topic": "king_safety",
            "coaching_label": "King safety",
            "detector_quality_id": "gap:king_safety:king_in_center",
            "evidence_count": 9,
        },
        {
            "topic": "time_management",
            "coaching_label": "Using your clock",
            "detector_quality_id": "gap:time_management:impulsive_critical",
            "evidence_count": 8,
        },
    ]

    import services.detector_quality as quality
    real_is_authorized = quality.is_authorized
    monkeypatch.setattr(
        quality,
        "is_authorized",
        lambda quality_id, surface: (
            quality_id == "gap:king_safety:king_in_center"
            or real_is_authorized(quality_id, surface)
        ),
    )

    context = _run(build_coaching_context(_DB(focus), "u1", surface="review"))

    assert context["state"] == "primary_with_support"
    assert context["supporting_focuses"] == [
        {
            "topic_key": "king_safety",
            "label": "King safety",
            "detector_quality_id": "gap:king_safety:king_in_center",
            "evidence_count": 9,
        }
    ]


def test_unknown_primary_fails_closed_even_when_global_quality_gate_is_off(monkeypatch):
    monkeypatch.setenv("COACHING_CONTEXT_V1_ENABLED", "true")
    focus = dict(PRIMARY, detector_quality_id="gap:piece_safety:unreviewed")

    context = _run(build_coaching_context(_DB(focus), "u1", surface="home"))

    assert context["state"] == "no_focus"
    assert context["primary_focus"] is None
    # The lower-level focus reader already removes unauthorized documents, so
    # this layer sees the same safe shape as a user with no active focus.
    assert context["rollout"]["reason"] == "enabled"


def test_missing_instruction_is_evidence_pending_not_invented(monkeypatch):
    monkeypatch.setenv("COACHING_CONTEXT_V1_ENABLED", "true")
    focus = dict(PRIMARY)
    focus.pop("instruction_id")
    focus.pop("instruction_text")

    context = _run(build_coaching_context(_DB(focus), "u1", surface="training"))

    # The anti-fabrication properties, unchanged and still the point of this
    # test: no verified instruction is claimed and no improvement is asserted.
    assert context["state"] == "evidence_pending"
    assert context["primary_focus"]["instruction_id"] is None
    assert context["evidence"]["eligibility"] == "verified_focus_missing_instruction"
    # Our note about that is ours. Until 2026-12-10 it was printed to the
    # student (tests/test_no_staff_notes_reach_a_student.py).
    assert context["evidence"]["message"] is None

    # Changed 2026-12-09. `next_action["type"]` used to be asserted as
    # "review", sending the student to /lab. That was not an anti-fabrication
    # property -- it was a dead end. `CanonicalFocusRail` renders
    # `primary_focus.instruction_text` as the one sentence telling a student
    # what to do, and measurement against production showed only 2 of the 61
    # students with an authorized focus carry one, so 59 saw a topic label,
    # "no teaching claim has been invented", and a link to /lab. Home is
    # supposed to answer what to do next.
    #
    # So the shared objective reader now supplies that sentence when the focus
    # has none of its own, and the action points at practice for it. Giving a
    # student the objective the coach teaches and practice serves invents no
    # teaching claim: the words are either the topic's own generic thinking
    # goal or the student's measured habit rule, and neither says anything has
    # improved.
    assert context["next_action"]["type"] == "practice"
    assert context["next_action"]["href"].startswith("/training/pattern/")

    # And the new guard, which is the one that matters: a stand-in sentence
    # must never be passed off as the verified instruction.
    assert context["primary_focus"]["instruction_text"]
    assert context["primary_focus"]["instruction_is_verified"] is False
    assert context["primary_focus"]["instruction_source"]


def test_review_adapter_includes_only_exact_plan_authorized_focus_moves(monkeypatch):
    monkeypatch.setenv("COACHING_CONTEXT_V1_ENABLED", "true")
    observations = [
        {
            "game_id": "g1",
            "move_number": 12,
            "move_san": "Qd5",
            "missed_pattern": "piece_safety",
            "subtype": "simple_hang",
            "severity": "blunder",
        },
        {
            "game_id": "g1",
            "move_number": 19,
            "move_san": "Ra2",
            "missed_pattern": "piece_safety",
            "subtype": "generic_oversight",
            "severity": "mistake",
        },
    ]

    db = _DB(PRIMARY, observations=observations)
    context = _run(
        build_coaching_context(
            db,
            "u1",
            surface="review",
            game_id="g1",
        )
    )

    review = context["surface_context"]
    assert review["game_id"] == "g1"
    assert review["focus_evidence_state"] == "observed"
    assert review["primary_matches"] == [
        {
            "move_number": 12,
            "move_san": "Qd5",
            "severity": "blunder",
            "topic_key": "piece_safety",
            "subtype": "simple_hang",
            "detector_quality_id": "gap:piece_safety:simple_hang",
        }
    ]
    assert review["supporting_matches"] == []
    query, _ = db.move_observations.queries[0]
    assert query == {"user_id": "u1", "game_id": "g1"}
    assert "fixed" not in review["message"].lower()


def test_review_with_no_proof_either_way_says_nothing_about_the_game(monkeypatch):
    """"What you're working on didn't come up" was said of every game with no
    recorded miss, including one won by the checkmate it was about."""
    monkeypatch.setenv("COACHING_CONTEXT_V1_ENABLED", "true")

    context = _run(
        build_coaching_context(
            _DB(PRIMARY, observations=[]),
            "u1",
            surface="review",
            game_id="g2",
        )
    )

    review = context["surface_context"]
    assert review["focus_evidence_state"] == "not_observed"
    assert review["primary_matches"] == []
    assert review["handled_matches"] == []
    assert review["message"] is None


def _review(focus, rows, **primary):
    return _run(_build_review_surface_context(
        _DB(observations=rows), "u1", "g1",
        {"detector_quality_id": focus, **primary}, [],
    ))


MATE = "gap:missed_tactic:missed_mate"
SAFE = "gap:piece_safety:destination_safety_exact"


def _mate_row(number, san, *, fires, missed=False):
    return {
        "move_number": number, "move_san": san,
        "missed_pattern": "missed_tactic" if missed else None,
        "subtype": "missed_mate" if missed else None,
        "tactic_opportunity": {"mate_in_one": {
            "eligible": True, "fires": fires,
            "quality_id": "tactic_opportunity:mate_in_one"}},
    }


def _safe_row(number, loss, *, status="ok", eligible=True):
    return {"move_number": number, "move_san": "Nd5",
            "destination_safety_exact": {
                "derivation_status": status, "eligible": eligible,
                "net_material_loss_cp": loss}}


def test_a_checkmate_the_student_played_counts():
    review = _review(MATE, [_mate_row(13, "Qf2#", fires=False)])
    assert review["focus_evidence_state"] == "handled"
    assert review["message"] == (
        "You found checkmate with Qf2#. That is what you are working on.")
    assert review["handled_matches"][0]["move_number"] == 13
    assert review["primary_matches"] == []


def test_a_missed_mate_then_a_found_one_says_both():
    review = _review(MATE, [_mate_row(20, "Qd1", fires=True, missed=True),
                            _mate_row(24, "Qh7#", fires=False)])
    assert review["focus_evidence_state"] == "observed"
    assert review["message"].startswith("You found checkmate with Qh7#.")
    assert [m["move_number"] for m in review["primary_matches"]] == [20]


def test_a_mate_walked_past_but_not_called_a_mistake_is_not_denied():
    review = _review(MATE, [_mate_row(20, "Qd1", fires=True)])
    assert review["focus_evidence_state"] == "not_observed"
    assert review["message"] is None


@pytest.mark.parametrize("rows, said", [
    ([_safe_row(7, 0), _safe_row(9, -300), _safe_row(11, None, eligible=False)], True),
    # One square was not fully safe, one could not be read, none was tested.
    ([_safe_row(7, 0), _safe_row(9, 100)], False),
    ([_safe_row(7, 0), _safe_row(9, None, status="unavailable")], False),
    ([_safe_row(7, 0), {"move_number": 9, "move_san": "Nd5"}], False),
    ([_safe_row(7, None, eligible=False)], False),
    ([], False),
])
def test_safe_squares_are_praised_only_when_every_one_is_proved(rows, said):
    review = _review(SAFE, rows)
    assert (review["focus_evidence_state"] == "handled") is said
    assert bool(review["message"]) is said


@pytest.mark.parametrize("focus", [
    "gap:time_management:time_pressure_blunder", "knowledge:development",
    "gap:missed_tactic:missed_fork", "gap:king_safety:ignored_king_attack",
])
def test_a_focus_with_no_proof_of_doing_it_right_is_left_unsaid(focus):
    review = _review(focus, [_mate_row(13, "Qf2#", fires=False), _safe_row(7, 0)])
    assert review["message"] is None


def test_a_habit_shown_in_place_of_the_focus_is_not_compared():
    review = _review(MATE, [_mate_row(13, "Qf2#", fires=False)],
                     instruction_source="game_read")
    assert review["focus_evidence_state"] == "not_compared"
    assert review["message"] is None


def test_training_adapter_carries_one_exact_assignment(monkeypatch):
    monkeypatch.setenv("COACHING_CONTEXT_V1_ENABLED", "true")

    context = _run(
        build_coaching_context(_DB(PRIMARY), "u1", surface="training")
    )

    assignment = context["surface_context"]["assignment"]
    assert assignment == {
        "type": "focus_practice",
        "focus_id": "focus-1",
        "instruction_id": "instruction-1",
        "instruction_text": "Before every move, ask: can this piece be taken?",
        "href": "/training/pattern/piece_safety",
        "label": "Practise this check",
    }


def test_validator_rejects_more_than_one_support():
    invalid = {
        "schema_version": "coaching_context.v1",
        "context_id": "ccv1:f:i:1",
        "surface": "home",
        "state": "primary_with_support",
        "primary_focus": {"focus_id": "f"},
        "supporting_focuses": [{"topic_key": "a"}, {"topic_key": "b"}],
        "elective": None,
        "evidence": {"eligibility": "verified", "verdict": "measurement_pending"},
        "learner_projection": None,
        "next_action": {"type": "practice", "href": "/training", "label": "Practise"},
        "rollout": {"eligible": True, "reason": "enabled"},
        "surface_context": None,
    }

    with pytest.raises(ValueError, match="at most one"):
        validate_coaching_context(invalid)


def test_coach_mode_shows_context_but_play_mode_keeps_live_play_clean():
    context = {"schema_version": "coaching_context.v1", "context_id": "ctx-1"}

    assert coaching_context_visible_in_mode(context, "coach") is context
    assert coaching_context_visible_in_mode(context, "play") is None


def test_play_mode_browser_session_hides_snapshots_but_keeps_stored_input_unchanged():
    stored = {
        "session_id": "s1",
        "coaching_context": {"context_id": "ctx-1"},
        "mission_scoreboard": {"instruction_id": "instruction-1"},
        "session_focus": {"topic_key": "piece_safety"},
        "session_goal": {"text": "check the piece"},
        "session_greeting": {"text": "same focus"},
    }

    visible = coaching_session_payload_for_mode(stored, "play")

    assert visible["session_id"] == "s1"
    assert all(
        visible[field] is None
        for field in (
            "coaching_context",
            "mission_scoreboard",
            "session_focus",
            "session_goal",
            "session_greeting",
        )
    )
    assert stored["coaching_context"] == {"context_id": "ctx-1"}
