"""A move gets one grade, wherever the student reads it.

The tester's end screen on 2026-12-14 said "3 Blunders, 0 Mistakes" over a
game in which the card for 19.Qg8+ had said "Mistake"
(report_2026-12-14.md, item c). There were several graders:

  - the live decision, graded by the student's rating band;
  - a background fallback in routes/coach_play.py with its own cp bands
    (300/120/60), rating-blind, used when the live pass missed the move;
  - the badge painted on the board, which took the engine's raw word and
    not the upgrade the card's own sentence was written from.

They now share one function. These tests hold them there.
"""
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

from services.rating_resolver import move_classification_thresholds  # noqa: E402
from services.realtime_coaching_feedback import (  # noqa: E402
    _classify_move_quality,
    quality_for_change,
    quality_for_loss,
)

RATINGS = (700, 800, 1100, 1200, 1500, 1600, 1800, 1900, 2200)
LOSSES = (0, 10, 25, 29, 30, 31, 49, 50, 74, 75, 99, 100, 149, 150, 199,
          200, 299, 300, 301, 500, 900)


def test_the_two_doors_to_the_bands_agree_everywhere():
    """quality_for_loss is quality_for_change with the sign settled."""
    for rating in RATINGS:
        for loss in LOSSES:
            assert quality_for_loss(loss, rating) == quality_for_change(-loss, rating)


def test_a_loss_is_graded_the_same_whichever_side_the_student_plays():
    """The old fallback read student-relative evals through a White-relative
    function, so a Black student's game came out graded as its mirror."""
    for rating in RATINGS:
        for loss in LOSSES:
            pawns = loss / 100.0
            as_white = _classify_move_quality(0.0, -pawns, "white", rating)
            as_black = _classify_move_quality(0.0, pawns, "black", rating)
            assert as_white == as_black == quality_for_loss(loss, rating), (
                f"{loss}cp at {rating}: white={as_white} black={as_black} "
                f"loss={quality_for_loss(loss, rating)}"
            )


def test_the_grade_follows_the_rating_band_and_not_a_fixed_table():
    """The fallback's old 300/120/60 called this a mistake for everyone."""
    assert quality_for_loss(150, 800) == "inaccuracy"
    assert quality_for_loss(150, 1200) == "mistake"
    assert quality_for_loss(150, 1600) == "mistake"
    assert quality_for_loss(150, 1900) == "blunder"


def test_a_move_that_costs_nothing_is_never_a_mistake():
    for rating in RATINGS:
        assert quality_for_loss(0, rating) in ("good", "excellent")


def test_the_bands_stay_in_order_for_every_rating():
    for rating in RATINGS:
        bands = move_classification_thresholds(rating)
        assert bands["excellent"] > bands["good"] > bands["inaccuracy"] > bands["mistake"]


def test_the_route_no_longer_carries_its_own_cp_bands():
    """The fallback's hardcoded ladder is gone from the route."""
    source = (HERE / "routes" / "coach_play.py").read_text(encoding="utf-8", errors="replace")
    assert "quality_for_loss(bg_cp_loss" in source, "the fallback must use the shared bands"
    assert not re.search(r"bg_cp_loss\s*>=\s*\d+", source), (
        "a cp ladder is back in the background fallback"
    )


def test_the_badge_and_the_card_take_the_same_upgrade():
    """The critique upgrade has to reach reported_quality as well, or the
    board shows a tick over a sentence calling the move a mistake."""
    source = (HERE / "routes" / "coach_play.py").read_text(encoding="utf-8", errors="replace")
    assert 'move_quality = reported_quality = "mistake"' in source
    assert 'move_quality = reported_quality = "inaccuracy"' in source
