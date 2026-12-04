from __future__ import annotations

from services.human_behavior_engine import MoveDistribution
from services.human_policy_runtime import (
    MAIA2_LOWEST_RESOLVED_ELO,
    MAIA2_PINNED_PACKAGE_VERSION,
)
from services.puzzle_human_difficulty_shadow import (
    MEASURED_RATING_GRID,
    build_puzzle_human_difficulty_shadow,
)


FEN = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
ENABLED = {
    "HUMAN_POLICY_EVIDENCE_ENABLED": "true",
    "PUZZLE_HUMAN_DIFFICULTY_SHADOW_ENABLED": "true",
}


class RatingAwareMaia:
    def available(self):
        return True

    def predict(self, ctx, top_k=20):
        probability = {800: 0.10, 1000: 0.20, 1200: 0.35, 1400: 0.50}[ctx.player_elo]
        return MoveDistribution(
            "maia2",
            MAIA2_PINNED_PACKAGE_VERSION,
            {"e2e4": probability, "d2d4": 0.08},
        )


def test_measured_grid_is_stored_as_shadow_without_authority():
    shadow, reason = build_puzzle_human_difficulty_shadow(
        fen=FEN,
        answer_uci="e2e4",
        maia=RatingAwareMaia(),
        env=ENABLED,
    )
    assert reason == "shadow_recorded"
    packet = shadow.contract_dict()
    assert packet["rating_grid"] == list(MEASURED_RATING_GRID)
    assert [item["answer_probability"] for item in packet["ratings"]] == [
        0.10, 0.20, 0.35, 0.50
    ]
    assert packet["shadow_only"] is True
    assert packet["changes_admission"] is False
    assert packet["changes_answer"] is False
    assert packet["changes_serving"] is False
    assert packet["chess_authority"] is False


def test_disabled_or_illegal_answer_abstains():
    assert build_puzzle_human_difficulty_shadow(
        fen=FEN, answer_uci="e2e4", maia=RatingAwareMaia(), env={}
    ) == (None, "disabled")
    assert build_puzzle_human_difficulty_shadow(
        fen=FEN, answer_uci="e2e5", maia=RatingAwareMaia(), env=ENABLED
    ) == (None, "illegal_answer")


def test_missing_answer_probability_is_partial_not_invented():
    class SparseMaia(RatingAwareMaia):
        def predict(self, ctx, top_k=20):
            probabilities = {"d2d4": 0.4}
            if ctx.player_elo == 1200:
                probabilities["e2e4"] = 0.2
            return MoveDistribution("maia2", MAIA2_PINNED_PACKAGE_VERSION, probabilities)

    shadow, reason = build_puzzle_human_difficulty_shadow(
        fen=FEN,
        answer_uci="e2e4",
        maia=SparseMaia(),
        env=ENABLED,
    )
    assert reason == "shadow_recorded"
    packet = shadow.contract_dict()
    assert packet["status"] == "partial"
    assert packet["ratings"][0]["answer_probability"] is None
    assert packet["ratings"][2]["answer_probability"] == 0.2


# ------------------------------- half the grid shares one model bucket
#
# This module sweeps a rating grid to say how findability varies with
# rating, and Maia-2 buckets everything under 1100 together. So two of
# the four measured points cannot differ, however the fake above behaves.
#
# RatingAwareMaia returns 0.10 at 800 and 0.20 at 1000, which the real
# checkpoint will never do. That fake is fine for testing plumbing and
# it is NOT evidence that the grid resolves; measured 2026-12-04, 800 and
# 1000 agreed within 1e-12 on every move of three positions.


def test_the_grid_points_below_the_model_floor_are_marked_as_such():
    shadow, _ = build_puzzle_human_difficulty_shadow(
        fen=FEN,
        answer_uci="e2e4",
        maia=RatingAwareMaia(),
        env=ENABLED,
    )
    packet = shadow.contract_dict()
    marked = {
        item["rating"]: "rating_below_model_resolution" in item["warnings"]
        for item in packet["ratings"]
    }
    assert marked == {800: True, 1000: True, 1200: False, 1400: False}


def test_a_reader_comparing_ratings_is_handed_only_the_resolved_points():
    shadow, _ = build_puzzle_human_difficulty_shadow(
        fen=FEN,
        answer_uci="e2e4",
        maia=RatingAwareMaia(),
        env=ENABLED,
    )
    packet = shadow.contract_dict()
    assert packet["rating_grid"] == list(MEASURED_RATING_GRID)
    # The grid is left as measured; what changed is that the record now
    # says which of its points measure their own rating.
    assert packet["resolved_rating_grid"] == [1200, 1400]
    assert len(packet["resolved_rating_grid"]) < len(packet["rating_grid"])


def test_every_marked_point_is_below_the_published_floor():
    """Guards the marking against drifting away from the constant."""
    shadow, _ = build_puzzle_human_difficulty_shadow(
        fen=FEN,
        answer_uci="e2e4",
        maia=RatingAwareMaia(),
        env=ENABLED,
    )
    for item in shadow.contract_dict()["ratings"]:
        below = item["rating"] < MAIA2_LOWEST_RESOLVED_ELO
        assert item["resolves_rating"] is not below, item


def test_the_warnings_survive_into_the_stored_packet():
    """The record used to drop them, which mattered most here: this is
    the one consumer whose whole output is rating-conditioned."""
    shadow, _ = build_puzzle_human_difficulty_shadow(
        fen=FEN,
        answer_uci="e2e4",
        maia=RatingAwareMaia(),
        env=ENABLED,
    )
    packet = shadow.contract_dict()
    assert all("warnings" in item for item in packet["ratings"])
    assert any(item["warnings"] for item in packet["ratings"])
    # And the fingerprint does not cover them, so v1 rows stay readable.
    assert packet["input_fingerprint"] == shadow.input_fingerprint
