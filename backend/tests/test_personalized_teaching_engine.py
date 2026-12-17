"""Contract tests for the generic personalized lesson path."""

import asyncio
import copy

from services.teaching_engine import (
    PERSONALIZED_LESSON_TYPE,
    continue_home_diagnostic,
    get_personalized_lesson,
    process_lesson_move,
    request_personalized_help,
    start_lesson,
)
from services.destination_safety_detector import (
    FACT_VERSION as DESTINATION_SAFETY_FACT_VERSION,
    QUALITY_ID as DESTINATION_SAFETY_QUALITY_ID,
    build_destination_safety_reason_bundle,
)


def _matches(doc, query):
    for key, expected in query.items():
        if key == "events.idempotency_key":
            values = [event.get("idempotency_key") for event in doc.get("events", [])]
            if "$ne" in expected and expected["$ne"] in values:
                return False
            continue
        actual = doc.get(key)
        if isinstance(expected, dict) and "$in" in expected:
            if actual not in expected["$in"]:
                return False
        elif actual != expected:
            return False
    return True


class _Write:
    def __init__(self, modified_count=1):
        self.modified_count = modified_count


class _Collection:
    def __init__(self):
        self.docs = []
        self.fail_shadow_once = False

    async def find_one(self, query, projection=None, sort=None):
        matches = [doc for doc in self.docs if _matches(doc, query)]
        if sort:
            matches.sort(
                key=lambda doc: doc.get(sort[0][0]),
                reverse=sort[0][1] < 0,
            )
        return copy.deepcopy(matches[0]) if matches else None

    async def insert_one(self, doc):
        stored = copy.deepcopy(doc)
        stored["_id"] = f"session-{len(self.docs) + 1}"
        doc["_id"] = stored["_id"]
        self.docs.append(stored)
        return _Write()

    async def update_one(self, query, update, **kwargs):
        if isinstance(update, list):
            if self.fail_shadow_once:
                self.fail_shadow_once = False
                raise RuntimeError("transient shadow write failure")
            session_id = query["session_id"]
            existing = next(
                (doc for doc in self.docs if doc.get("session_id") == session_id),
                None,
            )
            if existing is None:
                existing = {
                    "_id": f"session-{len(self.docs) + 1}",
                    "session_id": session_id,
                    "events": [],
                }
                self.docs.append(existing)
            additions = (
                update[0]["$set"]["events"]["$concatArrays"][1]["$filter"]["input"]
            )
            keys = {
                event.get("idempotency_key")
                for event in existing.get("events", [])
            }
            existing["events"].extend(
                copy.deepcopy(event)
                for event in additions
                if event.get("idempotency_key") not in keys
            )
            if additions:
                existing["skill_id"] = additions[0].get("skill_id")
                existing["lesson_type"] = "canonical_learning_shadow"
            return _Write(1)
        for doc in self.docs:
            if not _matches(doc, query):
                continue
            doc.update(copy.deepcopy(update.get("$set") or {}))
            for key, value in (update.get("$push") or {}).items():
                doc.setdefault(key, []).append(copy.deepcopy(value))
            return _Write(1)
        return _Write(0)


class _CoachSessions:
    async def find_one(self, query):
        return None


class _Users:
    """The candidate lesson surface is gated per ACCOUNT, not per flag.

    A global env var has no user dimension, so eligibility additionally
    requires the personalized-review validation enrollment. These tests
    exercise the enrolled validator; `enrolled=False` gives an ordinary
    account, which must keep legacy behaviour even with the flag on.
    """

    def __init__(self, enrolled=True):
        self.enrolled = enrolled

    async def find_one(self, query, projection=None):
        return {
            "user_id": query.get("user_id"),
            "feature_flags": {
                "personalized_game_review_coach": {
                    "enabled": True,
                    "validation_compare": bool(self.enrolled),
                }
            },
        }


class _DB:
    def __init__(self, enrolled=True):
        self.learning_sessions = _Collection()
        self.coach_sessions = _CoachSessions()
        self.users = _Users(enrolled)


def _descriptor():
    return {
        "kind": "concept",
        "id": "piece_safety",
        "skill_id": "piece_safety",
        "title": "Undefended pieces",
        "rule": "Check every piece before moving.",
        "intro": "A loose piece gives the opponent a free target.",
        "canonical_source": "backend/data/theory/tactical_patterns.json",
        "content_version": "2.0.0",
        "items": [{
            "item_id": "p1",
            "fen": "8/8/8/8/8/8/4K3/7k w - - 0 1",
            "orientation": "white",
            "prompt": "Which move keeps the piece safe?",
            "reason_prompt": "What did you check?",
            "reason_choices": [
                {"id": "checked_landing_square",
                 "label": "I checked what could capture it once it landed."},
                {"id": "moved_the_attacked_piece",
                 "label": "I moved the piece that was already under attack."},
            ],
            "_expected_reason": "checked_landing_square",
            # The reason options and their corrections are per category and
            # live together in services/lesson_question_spec.py, so the item
            # has to say which category it is or the follow-up falls back to
            # the generic wording.
            "_question_category": "piece_safety",
            "stage": "transfer",
            "source": "verified_practice",
            "source_ref": "p1",
            "board_verified": True,
            "_expected_san": "Kf3",
        }],
    }


def _install(monkeypatch, *, correct=True):
    async def resolve(*args, **kwargs):
        return _descriptor()

    async def profile(*args, **kwargs):
        return {
            "mode": "diagnostic_required",
            "why_now": "Show me what you notice, and I will start there.",
            "delivery": {"preferred_help": None},
        }

    async def grade(*args, **kwargs):
        return {
            "correct": correct,
            "feedback": "Good scan." if correct else "Check the destination.",
            "answer_san": "Kf3",
            "answer_uci": "e2f3",
            "grader_version": "test.v1",
        }

    monkeypatch.setattr(
        "services.personalized_lesson_adapter.resolve_personalized_lesson",
        resolve,
    )
    monkeypatch.setattr(
        "services.personal_teaching_profile.build_personal_teaching_profile",
        profile,
    )
    monkeypatch.setattr(
        "services.personalized_lesson_adapter.grade_personalized_move",
        grade,
    )


def _start(db):
    return asyncio.run(start_lesson(
        db,
        "session-1",
        "u1",
        PERSONALIZED_LESSON_TYPE,
        {"content_kind": "concept", "content_id": "piece_safety"},
    ))


def test_public_session_hides_answer_and_preserves_personal_why(monkeypatch):
    _install(monkeypatch)
    db = _DB()
    started = _start(db)

    assert started["current_item"]["stage"] == "transfer"
    assert "_expected_san" not in started["current_item"]
    assert started["teaching_profile"]["mode"] == "diagnostic_required"
    assert started["stage"] == "diagnose"
    assert started["learner_state"]["real_game_evidence"] == "not_measured"


def test_let_me_try_keeps_independent_credit_and_is_idempotent(monkeypatch):
    _install(monkeypatch)
    db = _DB()
    _start(db)
    asyncio.run(request_personalized_help(
        db,
        "u1",
        "session-1",
        "let_me_try",
        "help-1",
    ))
    first = asyncio.run(process_lesson_move(
        db,
        "session-1",
        "e2f3",
        interaction_id="move-1",
        reason_choice="checked_landing_square",
    ))
    duplicate = asyncio.run(process_lesson_move(
        db,
        "session-1",
        "e2f3",
        interaction_id="move-1",
    ))

    assert first == duplicate
    assert first["earned_state"] == "can_do_alone"
    assert first["complete"] is True


def test_flag_on_personalized_answer_uses_generic_shadow_ledger_once(monkeypatch):
    monkeypatch.setenv("COMPLETE_COACHING_SYSTEM_V1_ENABLED", "true")
    _install(monkeypatch)
    db = _DB()
    _start(db)

    first = asyncio.run(process_lesson_move(
        db,
        "session-1",
        "e2f3",
        interaction_id="stable-move-1",
        reason_choice="checked_landing_square",
    ))
    retry = asyncio.run(process_lesson_move(
        db,
        "session-1",
        "e2f3",
        interaction_id="stable-move-1",
        reason_choice="checked_landing_square",
    ))

    assert first == retry
    operational = next(
        doc for doc in db.learning_sessions.docs
        if doc.get("lesson_type") == PERSONALIZED_LESSON_TYPE
    )
    shadow = next(
        doc for doc in db.learning_sessions.docs
        if doc.get("lesson_type") == "canonical_learning_shadow"
    )
    assert "lesson_result" not in operational["events"][-1]
    assert len(shadow["events"]) == 1
    assert shadow["events"][0]["origin"] == "personalized_lesson"


def test_personalized_retry_repairs_a_transient_shadow_write_failure(monkeypatch):
    monkeypatch.setenv("COMPLETE_COACHING_SYSTEM_V1_ENABLED", "true")
    _install(monkeypatch)
    db = _DB()
    _start(db)
    db.learning_sessions.fail_shadow_once = True

    first = asyncio.run(process_lesson_move(
        db,
        "session-1",
        "e2f3",
        interaction_id="repairable-move-1",
        reason_choice="checked_landing_square",
    ))
    assert first["complete"] is True
    assert not any(
        doc.get("lesson_type") == "canonical_learning_shadow"
        for doc in db.learning_sessions.docs
    )

    retry = asyncio.run(process_lesson_move(
        db,
        "session-1",
        "e2f3",
        interaction_id="repairable-move-1",
        reason_choice="checked_landing_square",
    ))

    shadow = next(
        doc for doc in db.learning_sessions.docs
        if doc.get("lesson_type") == "canonical_learning_shadow"
    )
    assert retry == first
    assert len(shadow["events"]) == 1


def test_board_hint_caps_credit_at_with_help(monkeypatch):
    _install(monkeypatch)
    db = _DB()
    _start(db)
    asyncio.run(request_personalized_help(
        db,
        "u1",
        "session-1",
        "show_on_board",
        "help-2",
    ))
    result = asyncio.run(process_lesson_move(
        db,
        "session-1",
        "e2f3",
        interaction_id="move-2",
        reason_choice="checked_landing_square",
    ))

    assert result["earned_state"] == "can_do_with_help"


def test_server_checked_reason_blocks_lucky_independent_move(monkeypatch):
    _install(monkeypatch)
    db = _DB()
    _start(db)
    result = asyncio.run(
        __import__(
            "services.teaching_engine",
            fromlist=["process_personalized_move"],
        ).process_personalized_move(
            db,
            "session-1",
            "e2f3",
            interaction_id="move-3",
            reason_choice="moved_the_attacked_piece",
        )
    )

    assert result["correct"] is True
    assert result["earned_state"] == "learning"
    assert result["reasoning_consistent"] is False
    assert result["misconception"] == "attacked_is_not_the_same_as_hanging"
    assert "often defended" in result["corrective_action"]


def test_missing_reason_cannot_claim_independent_proof(monkeypatch):
    _install(monkeypatch)
    db = _DB()
    _start(db)
    result = asyncio.run(process_lesson_move(
        db,
        "session-1",
        "e2f3",
        interaction_id="move-without-reason",
    ))

    assert result["correct"] is True
    assert result["earned_state"] == "learning"


def test_wrong_transfer_shows_the_answer_and_a_retry_counts_as_helped(monkeypatch):
    """Mohit, 22 Sep (6c5ed0f6b): "If I make a wrong move, you have to tell the
    right move and with reason. This is my learning and you have to help me
    here, not take my test." So a wrong move on a transfer position shows the
    answer too. What keeps mastery honest is the retry: once the answer was
    shown, a right move on that position is help, never "alone"."""
    _install(monkeypatch, correct=False)
    db = _DB()
    _start(db)
    result = asyncio.run(process_lesson_move(
        db,
        "session-1",
        "e2e3",
        interaction_id="move-4",
    ))

    assert result["correct"] is False
    assert result["answer_san"] == "Kf3" and result["answer_uci"] == "e2f3"
    assert result["misconception"] == "piece_left_unsafe"
    assert result["next_stage"] == "contrast"

    _install(monkeypatch, correct=True)
    retry = asyncio.run(process_lesson_move(
        db,
        "session-1",
        "e2f3",
        interaction_id="move-5",
        reason_choice="checked_landing_square",
    ))
    assert retry["correct"] is True
    assert retry["earned_state"] == "can_do_with_help"

    fresh = _DB()
    _start(fresh)
    alone = asyncio.run(process_lesson_move(
        fresh,
        "session-1",
        "e2f3",
        interaction_id="move-5",
        reason_choice="checked_landing_square",
    ))
    assert alone["earned_state"] == "can_do_alone"


def test_session_reader_enforces_user_ownership(monkeypatch):
    _install(monkeypatch)
    db = _DB()
    _start(db)

    result = asyncio.run(get_personalized_lesson(db, "u2", "session-1"))
    assert result == {"error": "Session not found"}


def test_review_session_uses_answer_hidden_retain_stage(monkeypatch):
    _install(monkeypatch)
    db = _DB()
    started = asyncio.run(start_lesson(
        db,
        "review-1",
        "u1",
        PERSONALIZED_LESSON_TYPE,
        {
            "content_kind": "concept",
            "content_id": "piece_safety",
            "review": True,
        },
    ))

    assert started["stage"] == "retain"
    assert "_expected_san" not in started["current_item"]
    result = asyncio.run(process_lesson_move(
        db,
        "review-1",
        "e2f3",
        interaction_id="review-answer",
        reason_choice="checked_landing_square",
    ))

    assert result["earned_state"] == "can_do_alone"
    assert result["complete"] is True


def _blind_descriptor():
    descriptor = _descriptor()
    first = copy.deepcopy(descriptor["items"][0])
    first.update({"item_id": "diagnostic-position-1", "stage": "diagnose"})
    second = copy.deepcopy(first)
    second.update({"item_id": "diagnostic-position-2", "stage": "transfer"})
    descriptor.update({
        "items": [first, second],
        "delivery_mode": "blind_diagnostic",
        "diagnostic_version": "home_replay_diagnostic.v1",
        "pair_fingerprint": "pair-1",
    })
    return descriptor


def _install_blind(monkeypatch):
    async def resolve(*args, **kwargs):
        return _blind_descriptor()

    async def profile(*args, **kwargs):
        return {"mode": "diagnostic_required", "delivery": {}}

    async def grade(*args, **kwargs):
        return {
            "correct": True,
            "target_result": "pass",
            "soundness": {"status": "sound", "reason": "verified_acceptable"},
            "feedback": "The decision holds up.",
            "answer_san": None,
            "answer_uci": None,
            "grader_version": "home_replay_diagnostic.v1",
        }

    monkeypatch.setattr(
        "services.personalized_lesson_adapter.resolve_personalized_lesson", resolve
    )
    monkeypatch.setattr(
        "services.personal_teaching_profile.build_personal_teaching_profile", profile
    )
    monkeypatch.setattr(
        "services.personalized_lesson_adapter.grade_personalized_move", grade
    )


def _assert_forbidden_keys_absent(value):
    forbidden = {
        "title", "rule", "intro", "canonical_source", "content_version",
        "source_ref", "reason_choices", "answer_san", "answer_uci",
        "pair_fingerprint", "quality_id", "detector_version",
    }
    if isinstance(value, dict):
        assert forbidden.isdisjoint(value.keys())
        for child in value.values():
            _assert_forbidden_keys_absent(child)
    elif isinstance(value, list):
        for child in value:
            _assert_forbidden_keys_absent(child)


def test_blind_diagnostic_move_precedes_reason_and_completes_two_positions(monkeypatch):
    _install_blind(monkeypatch)
    db = _DB()
    started = asyncio.run(start_lesson(
        db,
        "blind-1",
        "u1",
        PERSONALIZED_LESSON_TYPE,
        {"content_kind": "concept", "content_id": "piece_safety", "mode": "blind_diagnostic"},
    ))

    assert started["delivery_mode"] == "blind_diagnostic"
    assert started["awaiting_reason"] is False
    assert "lesson" not in started
    _assert_forbidden_keys_absent(started)

    staged = asyncio.run(process_lesson_move(
        db, "blind-1", "e2f3", interaction_id="stage-1"
    ))
    assert staged["awaiting_reason"] is True
    assert staged["current_item"]["reason_choices"]
    duplicate = asyncio.run(process_lesson_move(
        db, "blind-1", "e2f3", interaction_id="stage-1"
    ))
    assert duplicate == staged

    first = asyncio.run(process_lesson_move(
        db,
        "blind-1",
        "e2f3",
        interaction_id="answer-1",
        reason_choice="checked_landing_square",
    ))
    assert first["current_index"] == 1
    assert first["complete"] is False
    assert first["target_result"] == "pass"

    resumed = asyncio.run(get_personalized_lesson(db, "u1", "blind-1"))
    assert resumed["current_item"]["item_id"] == "diagnostic-position-2"
    assert resumed["awaiting_reason"] is False

    asyncio.run(process_lesson_move(
        db, "blind-1", "e2f3", interaction_id="stage-2"
    ))
    final = asyncio.run(process_lesson_move(
        db,
        "blind-1",
        "e2f3",
        interaction_id="answer-2",
        reason_choice="checked_landing_square",
    ))
    assert final["complete"] is True
    assert final["diagnostic_result"]["conclusion"] == "controlled_transfer"
    assert final["diagnostic_result"]["real_game_evidence"] == "not_measured"


def test_blind_refresh_after_move_reveals_only_reason_options(monkeypatch):
    _install_blind(monkeypatch)
    db = _DB()
    asyncio.run(start_lesson(
        db,
        "blind-refresh",
        "u1",
        PERSONALIZED_LESSON_TYPE,
        {"content_kind": "concept", "content_id": "piece_safety", "mode": "blind_diagnostic"},
    ))
    asyncio.run(process_lesson_move(
        db, "blind-refresh", "e2f3", interaction_id="staged"
    ))

    resumed = asyncio.run(get_personalized_lesson(db, "u1", "blind-refresh"))
    assert resumed["awaiting_reason"] is True
    assert resumed["pending_move_uci"] == "e2f3"
    assert resumed["current_item"]["reason_choices"]
    assert "lesson" not in resumed


def test_blind_unmeasured_soundness_never_awards_learning_credit(monkeypatch):
    _install_blind(monkeypatch)

    async def unmeasured_grade(*args, **kwargs):
        return {
            "correct": True,
            "target_result": "pass",
            "soundness": {"status": "unmeasured", "reason": "engine_unavailable"},
            "feedback": "I cannot verify the whole move fairly yet.",
            "answer_san": None,
            "answer_uci": None,
            "grader_version": "home_replay_diagnostic.v1",
        }

    monkeypatch.setattr(
        "services.personalized_lesson_adapter.grade_personalized_move",
        unmeasured_grade,
    )
    db = _DB()
    asyncio.run(start_lesson(
        db,
        "blind-unmeasured",
        "u1",
        PERSONALIZED_LESSON_TYPE,
        {"content_kind": "concept", "content_id": "piece_safety", "mode": "blind_diagnostic"},
    ))
    asyncio.run(process_lesson_move(
        db, "blind-unmeasured", "e2f3", interaction_id="stage-u1"
    ))
    first = asyncio.run(process_lesson_move(
        db,
        "blind-unmeasured",
        "e2f3",
        interaction_id="answer-u1",
        reason_choice="checked_landing_square",
    ))

    assert first["target_result"] == "pass"
    assert first["soundness"]["status"] == "unmeasured"
    assert first["earned_state"] == "learning"
    assert first["highest_earned_state"] == "learning"


def _blind_descriptor_v2():
    first_fen = "3r1rk1/p2p1ppp/2p1p3/8/N3P3/1P1RPP2/P1q4P/3R2K1 w - - 0 1"
    second_fen = "4k3/8/8/8/8/8/1b6/R3K3 w - - 0 1"
    return {
        "kind": "concept",
        "id": "piece_safety",
        "skill_id": "piece_safety",
        "canonical_source": "test-only/home_teaching_case_v2",
        "content_version": "2.0.0-test",
        "delivery_mode": "blind_diagnostic",
        "diagnostic_version": "home_replay_diagnostic.v2",
        "pair_fingerprint": "pair-v2",
        "items": [
            {
                "item_id": "diagnostic-v2-own-game",
                "fen": first_fen,
                "orientation": "white",
                "stage": "diagnose",
                "source": "own_game",
                "source_ref": "private-game-id",
                "_diagnostic_quality_id": DESTINATION_SAFETY_QUALITY_ID,
            },
            {
                "item_id": "diagnostic-v2-transfer",
                "fen": second_fen,
                "orientation": "white",
                "stage": "transfer",
                "source": "verified_practice",
                "source_ref": "private-puzzle-id",
                "_diagnostic_quality_id": DESTINATION_SAFETY_QUALITY_ID,
            },
        ],
    }


def _position_relative_lesson_descriptor():
    descriptor = _blind_descriptor_v2()
    descriptor["delivery_mode"] = "lesson"
    descriptor["diagnostic_version"] = None
    descriptor["items"] = [copy.deepcopy(descriptor["items"][0])]
    descriptor["items"][0].update({
        "item_id": "normal-position-relative",
        "stage": "transfer",
        "prompt": "Which move keeps every piece safe?",
        "reason_prompt": "Static fallback question",
        "reason_choices": [{"id": "static", "label": "Static answer"}],
        "_detector_version": DESTINATION_SAFETY_FACT_VERSION,
    })
    return descriptor


def test_normal_lesson_asks_exact_questions_only_after_the_move(monkeypatch):
    # Flag ON *and* the account enrolled -- both are required now.
    monkeypatch.setenv("CANDIDATE_LESSON_REASONS_ENABLED", "true")

    async def resolve(*args, **kwargs):
        return _position_relative_lesson_descriptor()

    async def profile(*args, **kwargs):
        return {"mode": "diagnostic_required", "delivery": {}}

    async def grade(descriptor, item, move, **kwargs):
        bundle = build_destination_safety_reason_bundle(item["fen"], move)
        return {
            "correct": bundle.target_result == "pass",
            "target_result": bundle.target_result,
            "soundness": {"status": "sound", "reason": "verified_acceptable"},
            "feedback": "The move and its board relationships were verified.",
            "answer_san": None,
            "answer_uci": None,
            "grader_version": "candidate-lesson.test",
        }

    monkeypatch.setattr(
        "services.personalized_lesson_adapter.resolve_personalized_lesson", resolve
    )
    monkeypatch.setattr(
        "services.personal_teaching_profile.build_personal_teaching_profile", profile
    )
    monkeypatch.setattr(
        "services.personalized_lesson_adapter.grade_personalized_move", grade
    )
    db = _DB()
    started = asyncio.run(start_lesson(
        db,
        "normal-reasoned",
        "u1",
        PERSONALIZED_LESSON_TYPE,
        {"content_kind": "concept", "content_id": "piece_safety"},
    ))
    assert started["current_item"]["position_relative_reasoning"] is True
    assert "reason_prompt" not in started["current_item"]
    assert "reason_choices" not in started["current_item"]

    staged = asyncio.run(process_lesson_move(
        db,
        "normal-reasoned",
        "d3d2",
        interaction_id="normal-stage",
    ))
    assert staged["awaiting_reason"] is True
    first_question = staged["current_item"]["reason_question"]
    assert first_question["prompt"] == (
        "Which of your rooks did the queen on c2 attack?"
    )
    assert "Static answer" not in str(staged)

    bundle = build_destination_safety_reason_bundle(
        _position_relative_lesson_descriptor()["items"][0]["fen"],
        "d3d2",
    )
    payload = staged
    for index, component in enumerate(bundle.components):
        question = payload["current_item"]["reason_question"]
        payload = asyncio.run(process_lesson_move(
            db,
            "normal-reasoned",
            "d3d2",
            interaction_id=f"normal-reason-{index}",
            reason_choice=component.accepted_choice_ids[0],
            reason_component_id=question["question_id"],
        ))
    assert payload["complete"] is True
    assert payload["reasoning_consistent"] is True


def test_normal_lesson_dynamic_questions_fail_closed_for_stale_detector(monkeypatch):
    monkeypatch.setenv("CANDIDATE_LESSON_REASONS_ENABLED", "true")
    descriptor = _position_relative_lesson_descriptor()
    descriptor["items"][0]["_detector_version"] = "stale.v0"

    async def resolve(*args, **kwargs):
        return descriptor

    async def profile(*args, **kwargs):
        return {"mode": "diagnostic_required", "delivery": {}}

    monkeypatch.setattr(
        "services.personalized_lesson_adapter.resolve_personalized_lesson", resolve
    )
    monkeypatch.setattr(
        "services.personal_teaching_profile.build_personal_teaching_profile", profile
    )
    db = _DB()
    started = _start(db)
    assert "position_relative_reasoning" not in started["current_item"]
    assert started["current_item"]["reason_prompt"] == "Static fallback question"


def test_key_squares_asks_why_kc3_prepares_c4_without_static_choices(monkeypatch):
    async def profile(*args, **kwargs):
        return {
            "mode": "diagnostic_required",
            "why_now": "Learn how your King leads the pawn.",
            "delivery": {"preferred_help": None},
        }

    monkeypatch.setattr(
        "services.personal_teaching_profile.build_personal_teaching_profile",
        profile,
    )
    db = _DB()
    started = asyncio.run(start_lesson(
        db,
        "key-squares-session",
        "u1",
        PERSONALIZED_LESSON_TYPE,
        {
            "content_kind": "endgame",
            "content_id": "king_and_pawn/key_squares",
        },
    ))

    item = started["current_item"]
    assert item["server_staged_reasoning"] is True
    assert item["position_idea"].startswith("Your King is aiming for a4")
    assert "reason_prompt" not in item
    assert "reason_choices" not in item

    staged = asyncio.run(process_lesson_move(
        db,
        "key-squares-session",
        "c2c3",
        interaction_id="key-squares-stage",
    ))
    assert staged["awaiting_reason"] is True
    question = staged["current_item"]["reason_question"]
    assert staged["current_item"]["move_san"] == "Kc3"
    assert question["prompt"] == "What is Kc3 preparing?"
    assert "gives check" not in str(question).lower()
    assert "uses the rule" not in str(question).lower()

    result = asyncio.run(process_lesson_move(
        db,
        "key-squares-session",
        "c2c3",
        interaction_id="key-squares-answer",
        reason_choice="reach_c4",
        reason_component_id=question["question_id"],
    ))
    assert result["correct"] is True
    assert result["reasoning_consistent"] is True
    assert result["current_index"] == 1
    assert "Kc3 prepares c4" in result["reason_components"][0]["feedback"]


def test_key_squares_b3_is_graded_without_a_generic_reason_question(monkeypatch):
    async def profile(*args, **kwargs):
        return {"mode": "diagnostic_required", "delivery": {}}

    monkeypatch.setattr(
        "services.personal_teaching_profile.build_personal_teaching_profile",
        profile,
    )
    db = _DB()
    asyncio.run(start_lesson(
        db,
        "key-squares-b3",
        "u1",
        PERSONALIZED_LESSON_TYPE,
        {
            "content_kind": "endgame",
            "content_id": "king_and_pawn/key_squares",
        },
    ))

    result = asyncio.run(process_lesson_move(
        db,
        "key-squares-b3",
        "b2b3",
        interaction_id="key-squares-b3-move",
    ))

    # Since 17 Dec 2026 b3 only draws (Black's King on c7, Syzygy): wrong,
    # with the honest text, and no generic reason question.
    assert result["correct"] is False
    assert "awaiting_reason" not in result
    assert "only draws" in result["feedback"]
    assert result["next_item"]["server_staged_reasoning"] is True


def test_endgame_without_authored_reason_is_server_graded_without_empty_prompt(
    monkeypatch,
):
    async def profile(*args, **kwargs):
        return {"mode": "diagnostic_required", "delivery": {}}

    monkeypatch.setattr(
        "services.personal_teaching_profile.build_personal_teaching_profile",
        profile,
    )
    db = _DB()
    started = asyncio.run(start_lesson(
        db,
        "square-rule-session",
        "u1",
        PERSONALIZED_LESSON_TYPE,
        {
            "content_kind": "endgame",
            "content_id": "king_and_pawn/square_rule",
        },
    ))
    assert started["current_item"]["server_staged_reasoning"] is True
    assert "reason_choices" not in started["current_item"]

    result = asyncio.run(process_lesson_move(
        db,
        "square-rule-session",
        "g6f5",
        interaction_id="square-rule-move",
    ))
    assert result["correct"] is True
    assert "awaiting_reason" not in result
    assert result["current_index"] == 1


def test_reopening_endgame_refreshes_a_stale_active_descriptor(monkeypatch):
    from services.personalized_lesson_adapter import (
        resolve_personalized_lesson as current_resolver,
    )

    async def profile(*args, **kwargs):
        return {"mode": "diagnostic_required", "delivery": {}}

    async def stale_resolver(*args, **kwargs):
        descriptor = await current_resolver(*args, **kwargs)
        descriptor["content_version"] = "stale-endgame-v1"
        for item in descriptor["items"]:
            item.pop("server_staged_reasoning", None)
            item["reason_prompt"] = "Why does this move fit the position?"
            item["reason_choices"] = [
                {"id": "uses_rule", "label": "It uses the rule."},
            ]
        return descriptor

    monkeypatch.setattr(
        "services.personal_teaching_profile.build_personal_teaching_profile",
        profile,
    )
    monkeypatch.setattr(
        "services.personalized_lesson_adapter.resolve_personalized_lesson",
        stale_resolver,
    )
    db = _DB()
    first = asyncio.run(start_lesson(
        db,
        "stale-key-squares",
        "u1",
        PERSONALIZED_LESSON_TYPE,
        {
            "content_kind": "endgame",
            "content_id": "king_and_pawn/key_squares",
        },
    ))
    assert first["current_item"]["reason_choices"]

    monkeypatch.setattr(
        "services.personalized_lesson_adapter.resolve_personalized_lesson",
        current_resolver,
    )
    refreshed = asyncio.run(start_lesson(
        db,
        "unused-new-session-id",
        "u1",
        PERSONALIZED_LESSON_TYPE,
        {
            "content_kind": "endgame",
            "content_id": "king_and_pawn/key_squares",
        },
    ))

    assert refreshed["session_id"] == "stale-key-squares"
    assert refreshed["current_item"]["server_staged_reasoning"] is True
    assert "reason_choices" not in refreshed["current_item"]
    operational = next(
        doc for doc in db.learning_sessions.docs
        if doc.get("session_id") == "stale-key-squares"
    )
    assert any(
        event.get("event_type") == "lesson_content_refreshed"
        for event in operational["events"]
    )


def _install_blind_v2(monkeypatch):
    async def resolve(*args, **kwargs):
        return _blind_descriptor_v2()

    async def profile(*args, **kwargs):
        return {"mode": "diagnostic_required", "delivery": {}}

    async def grade(descriptor, item, move, **kwargs):
        bundle = build_destination_safety_reason_bundle(item["fen"], move)
        return {
            "correct": bundle.target_result == "pass",
            "target_result": bundle.target_result,
            "soundness": {"status": "sound", "reason": "verified_acceptable"},
            "feedback": "The move and its board relationships were verified.",
            "answer_san": None,
            "answer_uci": None,
            "grader_version": "home_replay_diagnostic.v2.test",
        }

    monkeypatch.setattr(
        "services.personalized_lesson_adapter.resolve_personalized_lesson", resolve
    )
    monkeypatch.setattr(
        "services.personal_teaching_profile.build_personal_teaching_profile", profile
    )
    monkeypatch.setattr(
        "services.personalized_lesson_adapter.grade_personalized_move", grade
    )


def _start_blind_v2(db, session_id="blind-v2"):
    return asyncio.run(start_lesson(
        db,
        session_id,
        "u1",
        PERSONALIZED_LESSON_TYPE,
        {
            "content_kind": "concept",
            "content_id": "piece_safety",
            "mode": "blind_diagnostic",
        },
    ))


def _answer_v2_position(db, session_id, move, *, prefix, miss_first=False):
    staged = asyncio.run(process_lesson_move(
        db, session_id, move, interaction_id=f"{prefix}-move"
    ))
    bundle = build_destination_safety_reason_bundle(
        staged["current_item"]["fen"], move
    )
    payload = staged
    answer_index = 0
    while payload.get("awaiting_reason"):
        question = payload["current_item"]["reason_question"]
        component = next(
            part for part in bundle.components
            if part.question_id == question["question_id"]
        )
        choice_id = component.accepted_choice_ids[0]
        if miss_first and answer_index == 0:
            choice_id = next(
                choice.choice_id for choice in component.choices
                if choice.choice_id not in component.accepted_choice_ids
            )
        payload = asyncio.run(process_lesson_move(
            db,
            session_id,
            move,
            interaction_id=f"{prefix}-reason-{answer_index}",
            reason_choice=choice_id,
            reason_component_id=question["question_id"],
        ))
        answer_index += 1
    return staged, payload, answer_index


def _assert_v2_public_payload_is_answer_hidden(value):
    forbidden = {
        "accepted_choice_ids",
        "facts",
        "proof",
        "quality_id",
        "detector_version",
        "verifier_version",
        "source_ref",
        "_diagnostic_quality_id",
    }
    if isinstance(value, dict):
        assert forbidden.isdisjoint(value.keys())
        for child in value.values():
            _assert_v2_public_payload_is_answer_hidden(child)
    elif isinstance(value, (list, tuple)):
        for child in value:
            _assert_v2_public_payload_is_answer_hidden(child)


def test_v2_reason_questions_are_sequential_persisted_and_answer_hidden(monkeypatch):
    _install_blind_v2(monkeypatch)
    db = _DB()
    started = _start_blind_v2(db)
    assert started["diagnostic_version"] == "home_replay_diagnostic.v2"

    staged = asyncio.run(process_lesson_move(
        db, "blind-v2", "d3d2", interaction_id="v2-stage"
    ))
    question = staged["current_item"]["reason_question"]
    assert question["prompt"] == "Which of your rooks did the queen on c2 attack?"
    assert question["progress"] == {"current": 1, "total": 4}
    _assert_v2_public_payload_is_answer_hidden(staged)

    refreshed = asyncio.run(get_personalized_lesson(db, "u1", "blind-v2"))
    assert refreshed["current_item"]["reason_question"] == question
    _assert_v2_public_payload_is_answer_hidden(refreshed)

    bundle = build_destination_safety_reason_bundle(
        staged["current_item"]["fen"], "d3d2"
    )
    first = bundle.components[0]
    next_payload = asyncio.run(process_lesson_move(
        db,
        "blind-v2",
        "d3d2",
        interaction_id="v2-first-reason",
        reason_choice=first.accepted_choice_ids[0],
        reason_component_id=first.question_id,
    ))
    assert next_payload["awaiting_reason"] is True
    assert next_payload["current_item"]["reason_question"]["progress"] == {
        "current": 2,
        "total": 4,
    }
    assert next_payload["current_index"] == 0


def test_v2_holds_connection_summary_before_opening_transfer_board(monkeypatch):
    _install_blind_v2(monkeypatch)
    db = _DB()
    _start_blind_v2(db, "blind-v2-summary")

    _, first, count = _answer_v2_position(
        db, "blind-v2-summary", "d3d2", prefix="first"
    )
    assert count == 4
    assert first["awaiting_continue"] is True
    assert first["current_index"] == 0
    assert first["next_item"] is None
    assert first["position_summary"]["title"] == "You saw the whole connection."
    assert len(first["position_summary"]["demonstrated"]) == 4
    assert first["position_summary"]["missing"] == []

    refreshed = asyncio.run(get_personalized_lesson(
        db, "u1", "blind-v2-summary"
    ))
    assert refreshed["awaiting_continue"] is True
    assert refreshed["current_item"] is None
    assert refreshed["position_summary"] == first["position_summary"]

    continued = asyncio.run(continue_home_diagnostic(
        db,
        "u1",
        "blind-v2-summary",
        interaction_id="continue-transfer",
    ))
    assert continued["awaiting_continue"] is False
    assert continued["current_index"] == 1
    assert continued["current_item"]["item_id"] == "diagnostic-v2-transfer"
    duplicate = asyncio.run(continue_home_diagnostic(
        db,
        "u1",
        "blind-v2-summary",
        interaction_id="continue-transfer",
    ))
    assert duplicate == continued


def test_v2_two_positions_complete_with_component_level_evidence(monkeypatch):
    _install_blind_v2(monkeypatch)
    db = _DB()
    _start_blind_v2(db, "blind-v2-complete")

    _, first, _ = _answer_v2_position(
        db,
        "blind-v2-complete",
        "d3d2",
        prefix="complete-first",
        miss_first=True,
    )
    assert first["awaiting_continue"] is True
    assert len(first["position_summary"]["missing"]) == 1
    asyncio.run(continue_home_diagnostic(
        db,
        "u1",
        "blind-v2-complete",
        interaction_id="complete-continue",
    ))

    _, final, count = _answer_v2_position(
        db, "blind-v2-complete", "a1a8", prefix="complete-second"
    )
    assert count == 2
    assert final["complete"] is True
    assert final["diagnostic_result"]["conclusion"] == "current_learning_need"
    outcomes = final["diagnostic_result"]["component_outcomes"]
    assert outcomes["incoming_threat"]["asked"] == 2
    assert outcomes["incoming_threat"]["demonstrated"] == 1
    assert outcomes["destination_safety"]["asked"] == 2
    assert outcomes["destination_safety"]["demonstrated"] == 2


def test_v2_unsupported_move_is_honestly_unmeasured_and_retryable(monkeypatch):
    _install_blind_v2(monkeypatch)
    db = _DB()
    started = _start_blind_v2(db, "blind-v2-unmeasured")
    # Replace only the test session's first board with a legal pawn move. The
    # runtime reason family deliberately does not claim to explain pawns yet.
    db.learning_sessions.docs[0]["descriptor"]["items"][0]["fen"] = (
        "4k3/8/8/8/8/8/4P3/4K3 w - - 0 1"
    )

    result = asyncio.run(process_lesson_move(
        db,
        "blind-v2-unmeasured",
        "e2e4",
        interaction_id="unsupported-pawn",
    ))
    assert started["current_index"] == 0
    assert result["measurement_status"] == "unmeasured"
    assert result["retry_move"] is True
    assert result["awaiting_reason"] is False
    assert result["current_index"] == 0


def test_a_slow_play_out_never_freezes_the_server(monkeypatch):
    """The play-out ran a blocking engine on the event loop and froze the site.

    A deliberately slow one must leave the loop free, and past the limit the
    answer comes back without a play-out rather than waiting for it.
    """
    import time

    import services.lesson_continuation as lc
    import services.teaching_engine as te

    def slow(*args, **kwargs):
        time.sleep(1.0)
        raise AssertionError("should have been abandoned")

    monkeypatch.setattr(lc, "build_continuation", slow)
    monkeypatch.setattr(te, "CONTINUATION_TIMEOUT_SECONDS", 0.3, raising=False)
    _install(monkeypatch)
    db = _DB()
    _start(db)

    async def answer_while_ticking():
        ticks = 0

        async def tick():
            nonlocal ticks
            while True:
                await asyncio.sleep(0.05)
                ticks += 1

        ticker = asyncio.create_task(tick())
        result = await te.process_personalized_move(db, "session-1", "e2f3",
                                                    reason_choice="checked_landing_square")
        ticker.cancel()
        return result, ticks

    result, ticks = asyncio.run(answer_while_ticking())
    assert ticks >= 3            # the loop kept running while the engine was busy
    assert result.get("continuation") is None
