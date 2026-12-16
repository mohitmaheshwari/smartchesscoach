"""Regression: a forced mate counts as "mate in two" only when it is mate in two.

Milestone 1, 1D (16 Dec). idea_knowledge mapped every `forced_mate` tag to
"mate_in_two", whatever its length (`facts.mate_ply`). In the 11-student cohort
only 9 of 31 such misses were mate in two, and "Mate in two" became the starting
lesson for 9 of 11 students -- for 4 of them with no real mate in two behind it.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import idea_knowledge as ik  # noqa: E402


def _mate(plies, kind="missed", concept="tactic.forced_mate"):
    return {"motif": "forced_mate", "concept_id": concept, "kind": kind, "facts": {"mate_ply": plies}}


def test_a_mate_in_two_still_counts_as_mate_in_two():
    assert ik.idea_key(_mate(3)) == "mate_in_two"


def test_a_longer_forced_mate_is_not_mate_in_two():
    for plies in (5, 7, 9, 11, 13):
        assert ik.idea_key(_mate(plies)) is None


def test_a_mate_with_no_length_is_not_mate_in_two():
    assert ik.idea_key({"motif": "forced_mate", "kind": "missed"}) is None


def test_mate_in_one_and_back_rank_keep_their_own_concept():
    assert ik.idea_key(_mate(1, concept="tactic.mate_in_one")) == "mate_in_one"
    assert ik.idea_key({"motif": "back_rank_mate", "concept_id": "tactic.back_rank_mate"}) == "back_rank_mate"


def test_longer_mates_no_longer_make_mate_in_two_a_thing_to_teach():
    obs = [{"tactic_tags": [_mate(9), _mate(11), _mate(5),
                            {"motif": "fork", "kind": "missed"}]}]
    rec = ik.record(obs, [])
    assert "mate_in_two" not in rec
    assert ik.to_teach(rec) == ["fork"]


def test_other_motifs_are_unchanged():
    for motif, key in (("fork", "fork"), ("pin", "pin"), ("skewer", "skewer"),
                       ("free_piece", "hanging_piece"), ("discovered_attack", "discovered_attack")):
        assert ik.idea_key({"motif": motif}) == key
