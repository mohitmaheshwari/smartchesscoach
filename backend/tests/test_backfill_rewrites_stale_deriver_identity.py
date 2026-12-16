"""A deriver fix that keeps SCHEMA_VERSION must still be re-derivable.

Milestone 1 (16 Dec): the deriver fixes changed the deriver identity but not
SCHEMA_VERSION 27. The backfill script judged a stored row "already_current"
from schema_version and the destination-safety fact alone, so a rebuild
would have written nothing. --rewrite-stale-identity rewrites a row whose
stored deriver_identity differs from the running deriver.
"""
from scripts.backfill_move_observations import (
    classify_destination_safety_observation,
    read_user_ids,
    SCHEMA_VERSION,
)
from scripts.move_observation_rebuild_check import compare, count_rows
from services.destination_safety_detector import FACT_VERSION, QUALITY_ID

_FACT = {
    "version": FACT_VERSION,
    "quality_id": QUALITY_ID,
    "derivation_status": "ok",
    "eligible": False,
    "outcome": None,
    "fires": False,
    "reason": "x",
}


def _row(sha):
    return {
        "schema_version": SCHEMA_VERSION,
        "destination_safety_exact": dict(_FACT),
        "deriver_identity": {"manifest_sha256": sha},
    }


def test_same_schema_older_deriver_is_skipped_without_the_flag():
    out = classify_destination_safety_observation(_row("old"), _row("new"))
    assert out["storage"] == "already_current"
    assert out["write_required"] is False


def test_same_schema_older_deriver_is_rewritten_with_the_flag():
    out = classify_destination_safety_observation(
        _row("old"), _row("new"), rewrite_stale_identity=True
    )
    assert out["storage"] == "stale_identity"
    assert out["write_required"] is True


def test_a_row_without_any_identity_counts_as_older():
    stored = _row("x")
    del stored["deriver_identity"]
    out = classify_destination_safety_observation(
        stored, _row("new"), rewrite_stale_identity=True
    )
    assert out["write_required"] is True


def test_same_deriver_is_left_alone_even_with_the_flag():
    out = classify_destination_safety_observation(
        _row("new"), _row("new"), rewrite_stale_identity=True
    )
    assert out["storage"] == "already_current"
    assert out["write_required"] is False


def test_user_ids_file_ignores_comments_blanks_and_repeats(tmp_path):
    f = tmp_path / "pilot.txt"
    f.write_text("# pilot\nuser_a\n\nuser_b  # second\nuser_a\n", encoding="utf-8")
    assert read_user_ids(f) == ["user_a", "user_b"]


def test_rebuild_check_counts_and_flags_leftovers():
    rows = [
        {"game_id": "g1", "deriver_identity": {"manifest_sha256": "new"},
         "tactic_opportunity": {"free_material": {"eligible": True, "fires": False}},
         "responded_to_threat": True},
        {"game_id": "g1", "deriver_identity": {"manifest_sha256": "old"},
         "coaching_takeaway": "MoveClassification.BLUNDER-ed",
         "ignored_opponent_threat": True},
    ]
    c = count_rows(rows, "new")
    assert c["rows"] == 2 and c["games"] == 1 and c["rows_current_identity"] == 1
    assert c["free_material_chances"] == 1 and c["free_material_taken"] == 1
    assert c["threat_answered"] == 1 and c["threat_ignored"] == 1
    assert c["enum_takeaways"] == 1
    before = {"users": {"u": c}, "ALL": c}
    _, problems = compare(before, before)
    assert any("older deriver" in p for p in problems)
    assert any("enum" in p for p in problems)
