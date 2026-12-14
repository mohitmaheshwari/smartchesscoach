"""The curriculum map and the NEW rule (chessguru_tasks/CURRICULUM/scope.md)."""
from datetime import datetime, timedelta, timezone

from services.curriculum_map import (
    IdeaStanding, StudentState, build_map, curriculum_map, next_new, ready_ideas,
    standing_from_attempts, standing_from_skill,
)

NOW = datetime(2026, 12, 14, 12, tzinfo=timezone.utc)


def day(n, hour=12):
    return NOW - timedelta(days=n) + timedelta(hours=hour - 12)


def attempts(*rows):
    """rows of (puzzle_id, correct, days_ago)."""
    return [{"puzzle_id": p, "correct": c, "at": day(d)} for p, c, d in rows]


def solved_alone(days_ago=5, prefix="p"):
    return standing_from_attempts(attempts(*[(f"{prefix}{i}", True, days_ago) for i in range(3)]))


# --------------------------------------------------------------------------
# The real map
# --------------------------------------------------------------------------
def test_real_map_has_every_ladder_idea_and_no_dangling_prerequisite():
    m = curriculum_map()
    assert sum(1 for i in m.values() if i.family == "tactic") == 32
    assert all(p in m for i in m.values() for p in i.after)


def test_coordinator_order_pin_before_skewer():
    m = curriculum_map()
    assert m["theme:skewer"].after == ("theme:pin",)
    assert m["theme:discovered_attack"].after == ("theme:pin",)
    assert m["theme:zugzwang"].after == ("skill:endgame_opposition",)


# --------------------------------------------------------------------------
# Standing: attempted is not learned
# --------------------------------------------------------------------------
def test_six_wrong_attempts_is_learning_not_learned():
    s = standing_from_attempts(attempts(*[(f"p{i}", False, 1) for i in range(6)]))
    assert s.state == StudentState.LEARNING and not s.established


def test_right_only_after_the_reveal_is_with_help():
    # Wrong first, then right on the SAME puzzle after the answer was shown.
    s = standing_from_attempts(attempts(("p1", False, 1), ("p1", True, 1), ("p2", False, 1), ("p2", True, 1),
                                        ("p3", False, 1), ("p3", True, 1)))
    assert s.state == StudentState.CAN_DO_WITH_HELP and s.first_correct == 0


def test_three_fresh_first_answers_right_is_alone():
    s = solved_alone()
    assert s.state == StudentState.CAN_DO_ALONE and s.established_at == day(5)


def test_repeating_one_solved_puzzle_never_counts_twice():
    s = standing_from_attempts(attempts(("p1", True, 3), ("p1", True, 2), ("p1", True, 1)))
    assert s.first_correct == 1 and s.state == StudentState.CAN_DO_WITH_HELP


def test_low_share_of_first_answers_is_not_alone():
    rows = [(f"w{i}", False, 2) for i in range(3)] + [(f"r{i}", True, 2) for i in range(3)]
    assert standing_from_attempts(attempts(*rows)).state == StudentState.CAN_DO_WITH_HELP


def test_recalled_days_later_on_a_fresh_puzzle_is_reliable():
    rows = [(f"p{i}", True, 10) for i in range(3)] + [("new", True, 2)]
    s = standing_from_attempts(attempts(*rows))
    assert s.state == StudentState.RELIABLE and s.recalled and not s.needs_reinforcement


def test_missing_a_fresh_puzzle_later_flags_reinforcement():
    rows = [(f"p{i}", True, 10) for i in range(3)] + [("new", False, 2)]
    s = standing_from_attempts(attempts(*rows))
    assert s.state == StudentState.CAN_DO_ALONE and s.needs_reinforcement


def test_games_that_show_it_count_as_used_in_games():
    s = standing_from_attempts([], {"found": 3, "missed": 1, "state": "knows"})
    assert s.state == StudentState.USED_IN_GAMES and s.from_games and s.established


def test_skill_tree_learned_rule_is_reused():
    assert standing_from_skill(True, 5).state == StudentState.CAN_DO_ALONE
    assert standing_from_skill(False, 0).state == StudentState.NEW


# --------------------------------------------------------------------------
# The NEW rule
# --------------------------------------------------------------------------
def test_demo_49_no_new_games_still_gets_a_lesson_with_an_honest_reason():
    """A 1000 player with no evidence at all: NEW is a real idea at his level,
    and the reason never claims a mistake."""
    pick = next_new(curriculum_map(), {}, 1000, now=NOW)
    assert pick is not None
    assert pick["id"] == "theme:mate_in_one"          # nothing before it on the map
    assert pick["reason_code"] == "level"
    assert "mistake" not in pick["reason_text"].lower()
    assert pick["topic_key"] == "lesson:theme:mate_in_one"


def test_prerequisite_gates_the_next_idea():
    m = curriculum_map()
    ready = {i.id for i in ready_ideas(m, {}, 1300, "tactic")}
    assert "theme:fork" not in ready                   # needs free pieces first
    assert "theme:hanging_piece" in ready


def test_demo_54_established_prerequisite_brings_the_next_idea():
    """Free pieces done alone a few days ago: the coach moves on to what builds
    on it, without waiting for another mistake."""
    m = curriculum_map()
    pick = next_new(m, {"theme:hanging_piece": solved_alone(4)}, 1300, now=NOW)
    assert pick["reason_code"] == "next_step"
    assert "theme:hanging_piece" in m[pick["id"]].after
    assert "free pieces" in pick["reason_text"]


def test_two_prerequisites_both_needed_for_the_in_between_move():
    m = curriculum_map()
    only_fork = {"theme:hanging_piece": solved_alone(20), "theme:fork": solved_alone(3)}
    assert "theme:intermezzo" not in {i.id for i in ready_ideas(m, only_fork, 1500, "tactic")}
    both = {**only_fork, "theme:pin": solved_alone(2, "q")}
    assert "theme:intermezzo" in {i.id for i in ready_ideas(m, both, 1500, "tactic")}


def test_far_below_his_level_is_presumed_known():
    m = curriculum_map()
    ready = {i.id for i in ready_ideas(m, {}, 1600, "tactic")}
    assert "theme:mate_in_one" not in ready            # 943 < 1600 - 400
    assert "theme:exposed_king" in ready               # its prerequisite, mate in two (1106), is presumed
    assert "theme:fork" not in ready                   # free pieces (1392) is in his window: not presumed
    assert "theme:hanging_piece" in ready


def test_continue_an_idea_he_started():
    m = curriculum_map()
    started = standing_from_attempts(attempts(("p1", False, 1), ("p2", True, 1)))
    pick = next_new(m, {"theme:fork": started, "theme:hanging_piece": solved_alone(9)}, 1300, now=NOW)
    assert (pick["id"], pick["reason_code"]) == ("theme:fork", "continue")


def test_stuck_three_days_steps_back_to_a_missing_prerequisite():
    m = curriculum_map()
    stuck = standing_from_attempts(attempts(("a", False, 3), ("b", False, 2), ("c", True, 1)))
    assert stuck.practice_days == 3
    pick = next_new(m, {"theme:skewer": stuck}, 1300, now=NOW)
    assert (pick["id"], pick["reason_code"]) == ("theme:pin", "step_back")
    assert "skewer" in pick["reason_text"]


def test_stuck_with_prerequisites_in_place_changes_the_method():
    m = curriculum_map()
    stuck = standing_from_attempts(attempts(("a", False, 3), ("b", False, 2), ("c", True, 1)))
    pick = next_new(m, {"theme:skewer": stuck, "theme:pin": solved_alone(20, "q")}, 1300, now=NOW)
    assert (pick["id"], pick["reason_code"], pick["medium"]) == ("theme:skewer", "another_way", "game")


def test_his_openings_come_before_plain_level():
    m = curriculum_map()
    pick = next_new(m, {}, 1100, now=NOW, opening_ideas={"theme:attacking_f2_f7": "Italian Game"})
    assert pick["id"] == "theme:attacking_f2_f7" and pick["reason_code"] == "opening"
    assert "Italian Game" in pick["reason_text"]


def test_missed_in_games_is_a_tie_break_with_a_true_reason():
    m = curriculum_map()
    pick = next_new(m, {}, 1100, now=NOW, missed=["theme:back_rank_mate", "theme:mate_in_one"])
    assert pick["reason_code"] == "in_games"


def test_knowledge_day_picks_a_skill_tree_lesson_in_his_band():
    m = curriculum_map()
    pick = next_new(m, {}, 1200, now=NOW, family_order=("knowledge",))
    assert pick["family"] == "knowledge" and m[pick["id"]].teachable
    assert m[pick["id"]].low <= 1200 <= m[pick["id"]].high


def test_build_map_reads_bare_and_skill_prerequisites():
    m = build_map([{"key": "a", "median": 900, "title": "A"}, {"key": "b", "median": 1000, "title": "B"}],
                  {"b": ["a", "skill:x"]}, {"x": {"kind": "endgame", "label": "X", "prerequisites": []}})
    assert m["theme:b"].after == ("theme:a", "skill:x")
