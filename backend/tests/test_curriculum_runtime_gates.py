import asyncio
from copy import deepcopy

import chess

from services.curriculum_content_validator import (
    get_defense_ready_trap_ids,
    get_publishable_content_ids,
    validate_all_content,
)
from services.endgame_theory_service import (
    build_endgame_reason_bundle,
    check_move,
    get_all_categories,
    get_lesson,
    get_verified_lesson_data,
)
from services.opening_curriculum_engine import get_available_openings
from services.opening_library_service import (
    OPENING_DATABASE,
    get_opening_for_position,
    match_opening_to_library,
)
from services.opening_theory_json_service import get_lesson_move_steps
from services.teaching_engine import (
    get_lesson_catalog,
    process_endgame_move,
    start_endgame_lesson,
    start_lesson,
    start_trap_lesson,
)
from trick_library_service import get_all_opening_ideas, get_all_traps


class FakeCollection:
    def __init__(self, document):
        self.document = deepcopy(document)

    async def find_one(self, query):
        if self.document.get("session_id") == query.get("session_id"):
            return deepcopy(self.document)
        return None

    async def update_one(self, query, update):
        assert self.document.get("session_id") == query.get("session_id")
        for key, value in update.get("$set", {}).items():
            self.document[key] = deepcopy(value)
        for key, value in update.get("$inc", {}).items():
            self.document[key] = self.document.get(key, 0) + value
        for key in update.get("$unset", {}):
            self.document.pop(key, None)


class FakeDB:
    def __init__(self):
        self.coach_sessions = FakeCollection(
            {
                "session_id": "session-1",
                "current_fen": (
                    "rnbqkbnr/pppppppp/8/8/8/8/"
                    "PPPPPPPP/RNBQKBNR w KQkq - 0 1"
                ),
            }
        )


def test_public_endgame_catalog_contains_only_verified_lessons():
    report = validate_all_content()["subjects"]["endgames"]["records"]
    expected = {
        content_id
        for content_id, record in report.items()
        if record["publishable"]
    }
    actual = {
        lesson["lesson_id"]
        for category in get_all_categories()
        for lesson in category["lessons"]
    }

    assert actual == expected
    # 20 until Step 8A (16 Dec 2026) quarantined practical_endgames/zugzwang:
    # its lost positions ask for the longest resistance, which cannot be graded.
    assert len(actual) == 19
    assert "practical_endgames/zugzwang" not in actual
    assert get_lesson("rook_endgames", "philidor") is not None


def test_public_endgame_lesson_never_contains_answers():
    lesson = get_lesson("king_and_pawn", "square_rule")

    assert lesson is not None
    assert lesson["positions"][-1]["stage"] == "independent_proof"
    for position in lesson["positions"]:
        assert position["answer_hidden"] is True
        assert "correct_move_san" not in position
        assert "correct_move_uci" not in position


def test_independent_endgame_failure_does_not_reveal_answer():
    lesson = get_lesson("king_and_pawn", "square_rule")
    final_index = len(lesson["positions"]) - 1
    result = check_move(
        "king_and_pawn",
        "square_rule",
        final_index,
        "a1a2",
    )

    assert result["correct"] is False
    assert result["stage"] == "independent_proof"
    assert "correct_move_san" not in result
    assert "correct_move_uci" not in result


def test_key_squares_accepts_kc3_and_teaches_what_that_move_prepares():
    result = check_move(
        "king_and_pawn",
        "key_squares",
        0,
        "c2c3",
    )
    bundle = build_endgame_reason_bundle(
        "king_and_pawn",
        "key_squares",
        0,
        "c2c3",
    )

    assert result["correct"] is True
    assert result["move_san"] == "Kc3"
    assert result["move_uci"] == "c2c3"
    assert "prepares c4" in result["idea"]
    assert bundle is not None
    question = bundle.question(0)
    assert question["prompt"] == "What is Kc3 preparing?"
    assert [choice["id"] for choice in question["choices"]] == [
        "reach_c4",
        "pawn_leads",
        "not_sure",
    ]
    graded = bundle.grade_component(
        index=0,
        question_id=question["question_id"],
        selected_choice_id="reach_c4",
    )
    assert graded["correct"] is True
    assert "Kc3 prepares c4" in graded["feedback"]


def test_key_squares_off_concept_move_is_not_given_a_fake_reason_question():
    # Since 17 Dec 2026 Black's King stands on c7 and b3 only draws (Syzygy),
    # so it is wrong by the goal check too, and gets no reason question.
    result = check_move(
        "king_and_pawn",
        "key_squares",
        0,
        "b2b3",
    )
    bundle = build_endgame_reason_bundle(
        "king_and_pawn",
        "key_squares",
        0,
        "b2b3",
    )

    assert result["correct"] is False
    assert "only draws" in result["on_wrong"]
    assert bundle is None


def test_opening_catalog_hides_recognition_only_records():
    report = validate_all_content()["subjects"]["openings"]
    available = get_available_openings()

    assert len(available) == report["publishable"]
    assert all(item["key"] != "kings_pawn_opening_1_e5" for item in available)


def test_opening_lesson_steps_keep_nonempty_authored_explanations():
    steps = get_lesson_move_steps("london_system", "london_main")

    assert len(steps) > 5
    assert all(step["explanation"].strip() for step in steps)


def test_every_publishable_opening_renders_a_legal_explained_line():
    for opening_key in get_publishable_content_ids("openings"):
        steps = get_lesson_move_steps(opening_key)
        assert steps, opening_key
        assert all(step["explanation"].strip() for step in steps), opening_key
        board = chess.Board()
        for step in steps:
            board.push_san(step["move"])


def test_legacy_opening_library_is_only_a_canonical_verified_projection():
    expected = {
        opening_key.replace("_", "-")
        for opening_key in get_publishable_content_ids("openings")
    }
    assert set(OPENING_DATABASE) == expected
    assert all(record["color"] in {"white", "black"} for record in OPENING_DATABASE.values())


def test_opening_match_falls_back_to_teachable_family_and_reuses_aliases():
    # The completed Najdorf now owns its exact lesson. Untaught aliases still
    # fall back to a verified family lesson such as the Giuoco/Italian pair.
    assert match_opening_to_library("Sicilian Najdorf Variation", "B90") == "sicilian-najdorf"
    assert match_opening_to_library("Giuoco Piano Game", "C54") == "italian-game"


def test_position_recognition_uses_a_verified_lesson_line():
    board = chess.Board()
    board.push_san("e4")
    opening = get_opening_for_position(board.fen())
    assert opening is not None
    assert opening.key in OPENING_DATABASE


def test_play_with_coach_catalog_is_truth_gated():
    catalog = get_lesson_catalog()
    report = validate_all_content()["subjects"]

    assert len(catalog["traps"]) == len(get_defense_ready_trap_ids())
    assert len(catalog["traps"]) == report["traps"]["publishable"]
    assert {
        "scholars_mate",
        "legals_mate",
        "blackburne_shilling_gambit",
        "elephant_trap",
        "stafford_gambit_trap",
        "tennison_gambit_trap",
    }.issubset({item["key"] for item in catalog["traps"]})
    assert len(catalog["endgames"]) == report["endgames"]["publishable"]
    assert all(item.get("canonical_source") for item in catalog["endgames"])
    assert len(catalog["opening_ideas"]) == report["opening_ideas"]["publishable"]
    # 19 until lesson-lines-check quarantined
    # grunfeld-defense/grunfeld-exchange-central-break-plan: the engine check of
    # 16 Dec 2026 found the taught 14.d5 costs 182cp, so the plan is withdrawn
    # until a person has reviewed it. 19 records, 18 of them publishable.
    assert len(catalog["opening_ideas"]) == 18
    assert "grunfeld_exchange_central_break_plan" not in {
        item["key"] for item in catalog["opening_ideas"]
    }
    assert all(item.get("canonical_source") for item in catalog["opening_ideas"])
    assert len(get_all_opening_ideas()) == 18
    assert all(
        lesson.get("lesson_kind") == "opening_plan"
        for lesson in get_all_opening_ideas()
    )
    assert all(
        trap.get("lesson_kind") != "opening_plan"
        for trap in get_all_traps()
    )


def test_opening_idea_starts_as_a_model_line_not_a_trap_defense():
    db = FakeDB()
    result = asyncio.run(
        start_lesson(
            db,
            "session-1",
            "user-1",
            "opening_plan",
            {
                "lesson_type": "opening_plan",
                "lesson_key": "wing_gambit",
            },
        )
    )

    assert result["success"] is True
    assert result["lesson_type"] == "opening_plan"
    assert result["mode"] == "execution"
    assert result["instruction"]["answer_hidden"] is False
    assert db.coach_sessions.document["lesson_type"] == "opening_plan"


def test_play_with_coach_endgame_starts_question_first():
    db = FakeDB()
    result = asyncio.run(
        start_endgame_lesson(
            db,
            "session-1",
            "user-1",
            {"category": "king_and_pawn", "lesson_key": "square_rule"},
        )
    )

    assert result["success"] is True
    assert result["instruction"]["answer_hidden"] is True
    assert result["instruction"]["stage"] == "guided_try"
    assert "move" not in result["instruction"]


def test_play_with_coach_requires_unseen_final_endgame_answer():
    db = FakeDB()
    asyncio.run(
        start_endgame_lesson(
            db,
            "session-1",
            "user-1",
            {"category": "king_and_pawn", "lesson_key": "square_rule"},
        )
    )
    raw = get_verified_lesson_data("king_and_pawn", "square_rule")
    for position in raw["positions"][:-1]:
        result = asyncio.run(
            process_endgame_move(
                db,
                "session-1",
                position["correct_move_san"],
            )
        )
        assert result["correct"] is True

    final_wrong = asyncio.run(
        process_endgame_move(db, "session-1", "a3")
    )
    assert final_wrong["stage"] == "independent_proof"
    assert final_wrong["demonstrated"] is False
    assert "expected_move" not in final_wrong


def test_scholars_defense_starts_at_the_threat_without_the_answer():
    db = FakeDB()
    result = asyncio.run(
        start_trap_lesson(
            db,
            "session-1",
            "user-1",
            {"trap_key": "scholars_mate"},
        )
    )

    assert result["mode"] == "avoidance"
    assert result["auto_played_moves"] == ["e4", "e5", "Bc4", "Nc6", "Qh5"]
    assert result["instruction"]["answer_hidden"] is True
    assert "move" not in result["instruction"]


def test_completed_legals_mate_starts_as_a_hidden_answer_defense_lesson():
    result = asyncio.run(
        start_trap_lesson(
            FakeDB(),
            "session-1",
            "user-1",
            {"trap_key": "legals_mate"},
        )
    )

    assert result["mode"] == "avoidance"
    assert result["auto_played_moves"][-1] == "Nxe5"
    assert result["instruction"]["answer_hidden"] is True
    assert "move" not in result["instruction"]
