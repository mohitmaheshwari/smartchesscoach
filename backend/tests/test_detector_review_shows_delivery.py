"""The review page must say whether a ruling can change what a player sees.

`allowed_mate` was judged 55 times in this queue across three days in
September, 52 of those rulings true, and promoted to CAPTION grade on that
evidence. `detect_allowed_mate` had exactly ONE caller in the product: the
queue itself. A full review session went into a detector that could not reach
a player, and the page showed no sign of it -- it displayed the grade, and a
grade only says a detector is ALLOWED to speak.

So `_delivery_for` answers the other half, and these tests pin the part that
is easy to get wrong: it must never print a confident "reaches nobody" when
it does not know. There are three states and all three are load-bearing.
"""
from __future__ import annotations

import pytest

from routes.admin_detector_review import DETECTOR_QUALITY_IDS, _delivery_for

# A census that proves these subtypes are emitted. Values are the real prod
# counts, measured 2026-12-04, so the fixture cannot drift into fantasy.
CENSUS = {
    "destination_safety_exact": 6525,
    "tactical_seq_loss": 5316,
    "ignored_king_attack": 4737,
    "missed_mate": 4414,
    "simple_hang": 2675,
    "missed_pin": 1338,
    "missed_skewer": 1243,
    "missed_fork": 1129,
    "missed_discovered_attack": 620,
    "retreated_a_developed_piece": 216,
}


def test_a_graded_detector_with_observations_reaches_a_player():
    out = _delivery_for("simple_hang", CENSUS)
    assert out["reaches_player"] == "yes"
    assert out["fires"] == 2675
    assert "on cards now" in out["why"]


def test_a_graded_detector_with_no_observations_is_flagged_unwired():
    """The allowed_mate case, which is the reason this field exists.

    It is caption grade. Until a classifier emits the subtype AND existing
    games are re-derived, the census has nothing for it -- and the page must
    say so rather than showing a green grade.
    """
    out = _delivery_for("allowed_mate", CENSUS)
    assert out["reaches_player"] == "no"
    assert out["fires"] == 0
    assert "NOT WIRED" in out["why"]
    assert "re-derive" in out["why"]


def test_a_shadow_detector_says_so_and_does_not_claim_a_bug():
    """Shadow is a decision, not a defect. The wording must not conflate them.

    A reviewer seeing "reaches nobody" on a shadow detector should understand
    their rulings are building a packet, not being wasted.
    """
    out = _delivery_for("left_book", CENSUS)
    assert out["reaches_player"] == "no"
    assert "promotion packet" in out["why"]
    assert "NOT WIRED" not in out["why"]


def test_an_unlisted_detector_fails_closed_and_says_why():
    out = _delivery_for("definitely_not_a_real_detector", CENSUS)
    assert out["reaches_player"] == "no"
    assert out["quality_id"] is None
    assert "fails closed" in out["why"]


def test_an_empty_census_is_unknown_and_never_reaches_nobody():
    """The failure that would make this field worse than nothing.

    If the aggregation errors, every graded detector would read "reaches
    nobody" -- a confident wrong answer on the exact page that exists to stop
    confident wrong answers. An absent census is unknown.
    """
    out = _delivery_for("simple_hang", {})
    assert out["reaches_player"] == "unknown"
    assert "unavailable" in out["why"]


@pytest.mark.parametrize("detector", sorted(DETECTOR_QUALITY_IDS))
def test_every_mapped_detector_gets_a_three_valued_answer_and_a_reason(detector):
    out = _delivery_for(detector, CENSUS)
    assert out["reaches_player"] in ("yes", "no", "unknown"), detector
    assert out["why"], detector


def test_a_non_gap_quality_id_is_unknown_rather_than_guessed():
    """Only the game-story path is determined here.

    `tactic:` and `curriculum:` ids travel another route, so claiming "no" for
    them would be the same overconfidence in a new place.
    """
    non_gap = [d for d, q in DETECTOR_QUALITY_IDS.items()
               if q and not q.startswith("gap:")]
    if not non_gap:
        pytest.skip("no non-gap ids mapped on this page")
    from routes.admin_detector_review import _grade_for

    checked = 0
    for detector in non_gap:
        if _grade_for(detector) in ("shadow", "disabled"):
            continue  # shadow is answerable without knowing the path
        out = _delivery_for(detector, CENSUS)
        assert out["reaches_player"] == "unknown", (detector, out)
        assert "does not determine" in out["why"]
        checked += 1
    if not checked:
        pytest.skip("every non-gap id mapped here is shadow or disabled")
