"""Structural Phase 6 validation-route security and ownership checks."""
from __future__ import annotations

import ast
from pathlib import Path


ROUTE_PATH = Path(__file__).parents[1] / "routes" / "coach.py"
SOURCE = ROUTE_PATH.read_text(encoding="utf-8")
TREE = ast.parse(SOURCE)


def _class_fields(class_name: str):
    node = next(
        item
        for item in TREE.body
        if isinstance(item, ast.ClassDef) and item.name == class_name
    )
    return {
        item.target.id
        for item in node.body
        if isinstance(item, ast.AnnAssign) and isinstance(item.target, ast.Name)
    }


def _function_source(function_name: str) -> str:
    node = next(
        item
        for item in TREE.body
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef))
        and item.name == function_name
    )
    return ast.get_source_segment(SOURCE, node) or ""


def test_scorecard_request_contains_no_board_caption_or_account_override():
    fields = _class_fields("GameReviewValidationRequest")
    assert fields == {"presentation_variant", "ratings", "notes"}
    assert not {
        "fen",
        "pgn",
        "caption",
        "plan_id",
        "user_id",
        "email",
        "critical_truth_failure",
    }.intersection(fields)


def test_review_get_resolves_account_access_before_honoring_query_mode():
    function = _function_source("get_game_decryption_v5")
    flag_lookup = function.index('"feature_flags.personalized_game_review_coach": 1')
    ownership = function.index("require_game_access(db, user, game_id)")
    mode_resolution = function.index("resolve_blind_variant(")
    analysis_lookup = function.index("db.game_analyses.find_one")
    assert flag_lookup < ownership < mode_resolution < analysis_lookup
    assert "review_access.comparison_allowed" in function
    assert "public_validation_packet(" in function
    assert "except HTTPException:" in function


def test_v5_regeneration_clears_the_stale_plan_with_the_stale_captions():
    function = _function_source("get_game_decryption_v5")
    assert "personalized_review_quality_v2_enabled()" in function
    assert "review_formula_stale" in function
    # Replaced together when the new cards are saved, not cleared before
    # (tests/test_a_review_never_gets_stuck.py runs it).
    saving = function[function.index("review_build.save("):]
    assert '"decryption_v5_data": decryption_data' in saving
    assert 'unset=() if _game_teaching_plan else ("game_teaching_plan",)' in saving


def test_candidate_comparison_is_separate_from_legacy_and_kill_switched():
    function = _function_source("get_game_decryption_v5")
    assert "personalized_enriched_data.append(personalized_move)" in function
    assert 'enriched_move.pop("candidate_comparison", None)' in function
    assert 'personalized_move.pop("candidate_comparison", None)' in function
    # The env flag is a kill switch, not an audience: os.getenv has no user
    # dimension, so a flag-only gate would ship the unfinished experience to
    # every account. The route must resolve per-account eligibility instead.
    assert "candidate_experience_allowed(" in function
    assert "user.user_id" in function
    assert "candidate_caption_enabled(" not in function, (
        "a bare flag read here would bypass the enrollment check"
    )
    assert 'personalized_response["decryption_data"]' in function


def test_background_read_regeneration_disables_side_effects_and_models():
    function = _function_source("get_game_decryption_v5")
    background = function[function.index("async def _background_generate_v5") :]
    assert "persist_learning_side_effects=False" in background
    assert "allow_llm_polish=False" in background


def test_scorecard_route_rechecks_access_and_server_plan_before_storage():
    function = _function_source("submit_game_review_validation")
    access = function.index("personalized_game_review_access(user_doc)")
    ownership = function.index("user_scope_filter(user)")
    analysis = function.index("db.game_analyses.find_one")
    projection = function.index("maybe_attach_phase5_review_fields(")
    document = function.index("build_validation_review_document(")
    storage = function.index("store_validation_review(")
    assert access < ownership < analysis < projection < document < storage
    assert "request.presentation_variant" in function
    assert "request.ratings" in function
    assert "request.notes" in function
    assert "request.plan_id" not in function
    assert "request.presentation_mode" not in function
    assert "request.critical_truth_failure" not in function
    assert "QUALITY_V2_FEATURE_FLAG" in function
    assert "personalized_review_quality_v2_enabled()" in function


def test_validation_route_uses_one_canonical_collection_and_service():
    function = _function_source("submit_game_review_validation")
    assert "VALIDATION_COLLECTION" in function
    assert "insert_one" not in function
    assert "update_one" not in function
