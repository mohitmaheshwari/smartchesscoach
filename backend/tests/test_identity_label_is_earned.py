"""
A personality label has to be earned by the traits behind it.

Measured in prod on 2026-12-08, over the read-only tunnel, against all 33
documents in `player_identity`:

    stored player_identity docs: 33
    labels: {'The Improviser': 33}
    sessions>=3: 10
    label supported by own traits: 0

Every stored identity said "The Improviser", and not one of them had traits
inside that label's own ranges. The cause was arithmetic, not data: the old
matcher started `best_score` at -inf and returned the highest-scoring label
rather than a qualifying one, and a player with no evidence at all (every
trait 0.0) scores highest on Improviser. So the setup screen greeted students
we knew nothing about with "I remember your games. You tend to play like the
improviser."

These tests pin the two halves of the fix:
  1. the matcher only returns a label whose every trait range is satisfied,
     so a player with no evidence falls through to "The Learner";
  2. `label_is_supported` is the check `GET /coach/play/identity` applies
     before it answers has_identity: True.
"""

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from coach_play.identity_engine import (  # noqa: E402
    IDENTITY_LABELS,
    IdentityEngine,
    IdentityTrait,
    TraitSnapshot,
    label_is_supported,
)


def _engine(**traits):
    engine = IdentityEngine()
    engine.traits = TraitSnapshot(**traits)
    return engine


def test_a_player_with_no_evidence_is_not_given_a_personality():
    """All-zero traits used to score highest on 'The Improviser'."""
    label, description, _icon = _engine()._determine_identity_label()
    assert label == "The Learner", (
        f"a player with no evidence was labelled {label!r}; "
        "the fallback must be reachable"
    )
    assert "developing" in description.lower()


def test_the_learner_is_not_one_of_the_matchable_labels():
    """It is the absence of a label, so it must not be matchable."""
    assert "The Learner" not in [spec["label"] for spec in IDENTITY_LABELS]


def test_a_returned_label_always_satisfies_its_own_ranges():
    """Every label the matcher can return must pass label_is_supported."""
    engine = _engine(
        aggression=70.0,
        calculation=60.0,
        consistency=55.0,
        resilience=50.0,
        risk_tolerance=40.0,
    )
    label, _description, _icon = engine._determine_identity_label()
    assert label != "The Learner"
    assert label_is_supported(label, engine.traits.to_dict())


def test_label_is_supported_rejects_the_prod_shape():
    """
    The sample snapshot read from prod 2026-12-08: aggression 0.0,
    calculation 0.0, consistency 0.0, risk_tolerance 0.0, resilience -39.0,
    stored with identity_label "The Improviser".
    """
    snapshot = {
        "aggression": 0.0,
        "calculation": 0.0,
        "consistency": 0.0,
        "resilience": -39.0,
        "risk_tolerance": 0.0,
    }
    assert label_is_supported("The Improviser", snapshot) is False


@pytest.mark.parametrize(
    "label,snapshot",
    [
        (None, {"aggression": 90.0}),
        ("The Warrior", None),
        ("Not A Label", {"aggression": 90.0, "resilience": 90.0}),
        ("The Warrior", {"aggression": "not a number", "resilience": 90.0}),
        ("The Warrior", {}),
    ],
)
def test_label_is_supported_is_false_on_anything_it_cannot_check(label, snapshot):
    assert label_is_supported(label, snapshot) is False


def test_every_label_has_at_least_one_satisfying_snapshot():
    """
    Positive control. A gate that nothing can pass is indistinguishable from
    a gate that is broken, so prove each of the eight labels is reachable by
    building a snapshot from the midpoint of its own declared ranges.
    """
    for spec in IDENTITY_LABELS:
        snapshot = {trait.value: 0.0 for trait in IdentityTrait}
        for trait, (low, high) in spec["traits"].items():
            snapshot[trait.value] = (low + high) / 2.0
        assert label_is_supported(spec["label"], snapshot), (
            f"{spec['label']} cannot be satisfied by the midpoint of its "
            "own ranges"
        )
