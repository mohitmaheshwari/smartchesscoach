"""A skipped tactic is a miss only when skipping it cost something.

Scope: chessguru_tasks/COACH_MEMORY/scope_tactic_miss_costs.md (coordinator,
15 Dec). On Mohit's own games 11 of the 13 cheapest "misses" took the same
piece another way, won more, or were already mating.
"""
from datetime import datetime, timezone

from services import coaching_relationship as cr


def _opp(**motifs):
    out = {}
    for m in ("mate_in_one", "free_material", "fork", "skewer"):
        state = motifs.get(m)
        out[m] = {"eligible": state is not None, "fires": state == "fires"}
    return out


def _row(ply=20, color="black", cp=None, grade="good", eval_before=None, **motifs):
    row = {"game_id": "g1", "ply": ply, "color": color, "tactic_opportunity": _opp(**motifs)}
    if cp is not None:
        row["cp_loss"] = cp
    if grade:
        row["execution_quality"] = grade
    if eval_before is not None:
        row["eval_before"] = eval_before
    return row


GAME = {"game_id": "g1", "user_color": "black", "platform": "lichess", "rated": True,
        "played_at_utc": datetime(2026, 12, 9, tzinfo=timezone.utc)}


def test_same_piece_taken_another_way_is_handled():
    # 0uENwGhM m9: Ndxe7 took the bishop the prover wanted Kxe7 to take.
    assert cr.chance_outcome("missed_tactic", _row(cp=0, free_material="fires")) == "handled"


def test_a_skip_that_cost_half_a_pawn_or_less_is_handled():
    assert cr.chance_outcome("fork", _row(cp=cr.FOUND_WITHIN_CP, fork="fires")) == "handled"


def test_a_skip_that_cost_more_is_missed():
    assert cr.chance_outcome("fork", _row(cp=120, grade="mistake", fork="fires")) == "missed"
    assert cr.chance_outcome("free_material", _row(cp=639, grade="blunder", free_material="fires")) == "missed"


def test_no_engine_grade_cannot_tell_and_is_never_kept():
    # a missing cp_loss is stored as 0, so 0 without a grade proves nothing
    assert cr.chance_outcome("missed_tactic", _row(cp=0, grade=None, fork="fires")) is None
    assert cr.chance_outcome("missed_tactic", _row(cp=None, fork="fires")) is None


def test_taking_the_chance_is_still_handled_whatever_the_cost():
    assert cr.chance_outcome("fork", _row(cp=300, grade="blunder", fork="taken")) == "handled"


def test_skipped_mate_in_one_with_mate_still_forced_is_handled():
    # DwO27v3R m23: Qh3+ instead of Qf3#, and he still mated.
    skip = _row(ply=46, cp=0, mate_in_one="fires")
    later = _row(ply=48, eval_before=-9980)        # white-relative: black mates
    assert cr.chance_outcome("missed_tactic", skip, later) == "handled"


def test_skipped_mate_in_one_that_gave_up_the_mate_is_missed():
    skip = _row(ply=46, cp=0, mate_in_one="fires")
    later = _row(ply=48, eval_before=-300)         # still better, no forced mate
    assert cr.chance_outcome("missed_tactic", skip, later) == "missed"


def test_skipped_mate_in_one_reads_the_mate_score_not_cp_loss():
    # a big cp_loss between two mate scores is not a miss while mate stays forced
    skip = _row(ply=10, color="white", cp=9254, grade="blunder", mate_in_one="fires")
    later = _row(ply=12, color="white", eval_before=9970)
    assert cr.chance_outcome("missed_tactic", skip, later) == "handled"


def test_skipped_mate_in_one_without_a_next_move_cannot_tell():
    assert cr.chance_outcome("missed_tactic", _row(cp=0, mate_in_one="fires")) is None


def test_chances_hands_each_move_the_students_next_move():
    rows = [_row(ply=48, cp=0, eval_before=-9980, fork="taken"),
            _row(ply=46, cp=0, mate_in_one="fires"),
            {"game_id": "g1", "ply": 47, "color": "white", "eval_before": 500}]
    found = cr.chances("missed_tactic", [GAME], rows)
    assert [(c["ply"], c["outcome"]) for c in found] == [(46, "handled"), (48, "handled")]


def test_the_watch_reads_the_fields_the_rule_needs():
    for field in ("execution_quality", "cp_loss", "eval_before"):
        assert cr._CHANCE_FIELDS.get(field) == 1
