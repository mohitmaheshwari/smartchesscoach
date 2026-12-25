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
    assert sum(1 for i in m.values() if i.family == "tactic" and i.kind == "theme") == 32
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


def test_a_prerequisite_that_slipped_is_not_claimed_as_done_alone():
    """Journey proof, 14 Dec: the day after a fork look back went wrong, NEW
    said "You solve fork puzzles on your own now" on the same card as "This
    one slipped last time". Nothing is built on it until its look back is
    right again: the pick is the next idea at his level, said as that."""
    m = curriculum_map()
    slipped = standing_from_attempts(attempts(*[(f"p{i}", True, 6) for i in range(3)], ("look", False, 1)))
    assert slipped.established and slipped.needs_reinforcement
    pick = next_new(m, {"theme:hanging_piece": slipped}, 1300, now=NOW)
    assert pick["reason_code"] == "level" and pick["id"] == "theme:mate_in_one"
    held = next_new(m, {"theme:hanging_piece": solved_alone(6)}, 1300, now=NOW)
    assert held["reason_code"] == "next_step"                # the same student had it not slipped
    assert "on your own" not in pick["reason_text"]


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


# --------------------------------------------------------------------------
# First Steps under the map (basics family; coordinator, 14 Dec)
# --------------------------------------------------------------------------
from services import curriculum_map as _cm  # noqa: E402


def _basics(rating, standings=None, **kw):
    from datetime import datetime, timezone

    return _cm.next_new(_cm.curriculum_map(), standings or {}, rating,
                        now=datetime(2026, 12, 14, 12, tzinfo=timezone.utc), family_order=("basics",), **kw)


def _class(cid, passed, days_ago, kind="class", clean=True):
    from datetime import datetime, timedelta, timezone

    t = datetime(2026, 12, 14, 12, tzinfo=timezone.utc) - timedelta(days=days_ago)
    return {"class_id": cid, "kind": kind, "passed": passed, "started_at": t - timedelta(minutes=10),
            "finished_at": t, "item_state": {"x": {"clean": clean, "solved": True}}}


def test_new_to_chess_starts_at_the_rook_and_a_rated_beginner_at_the_habits():
    assert _basics(500, new_to_chess=True)["id"] == "steps:rook"
    six = _basics(600)
    assert six["id"] == "steps:captures" and six["reason_code"] == "level" and six["reason_text"] == ""
    assert _basics(400)["id"] == "steps:captures"


def test_habits_stop_at_their_ceiling_even_when_his_coaching_is_about_one():
    """chessguru.ai/learn-the-moves?class=captures reached a player above the
    habits' ceiling (15 Dec): a habit in focus skipped the ceiling."""
    assert _basics(1300) is None
    focus = _cm.habits_in_focus("piece_safety")
    assert focus == {"steps:loose_pieces"}
    assert _basics(1300, focus=focus, objective="Keeping your pieces safe") is None
    for topic in ("piece_safety", "missed_tactic", "king_safety", "opening_knowledge"):
        assert _basics(1300, focus=_cm.habits_in_focus(topic), objective="X") is None
    # Up to the ceiling, his coaching still leads, with its reason.
    pick = _basics(1100, {"steps:captures": _cm.standing_from_sessions([_class("captures", True, 9)]),
                          "steps:threats": _cm.standing_from_sessions([_class("threats", True, 9)])},
                   focus=focus, objective="Keeping your pieces safe", practice_offered={"steps:captures",
                                                                                       "steps:threats"})
    assert pick["id"] == "steps:loose_pieces" and pick["reason_code"] in ("focus", "next_step")
    # Watched topics count too, folded the way coach memory folds them.
    assert _cm.habits_in_focus(None, ["fork"]) == {"steps:captures"}
    assert _cm.habits_in_focus(None, ["opponent_threats"]) == {"steps:threats"}


def test_a_passed_class_brings_the_next_and_a_failed_one_comes_back():
    passed = {"steps:captures": _cm.standing_from_sessions([_class("captures", True, 1)])}
    nxt = _basics(600, passed, practice_offered={"steps:captures"})   # its practice was offered already
    assert nxt["id"] == "steps:threats" and nxt["reason_code"] == "next_step"
    # The class by the name the day card gives it ("what"), not the page title.
    assert nxt["reason_text"] == "You passed “Spot every capture”. This builds on it."
    failed = {"steps:captures": _cm.standing_from_sessions([_class("captures", False, d) for d in (5, 3, 1)])}
    again = _basics(600, failed)
    assert again["id"] == "steps:captures" and again["reason_code"] == "continue"   # never "in a real game"


def test_class_standing_look_back_and_coach_memory_steps():
    from datetime import date

    # A pass in the sitting that taught it: with help, but he may move on (Step 6).
    st = _cm.standing_from_sessions([_class("captures", True, 4)])
    assert st.state == StudentState.CAN_DO_WITH_HELP and not st.established and st.moved_on
    due = _cm.due_look_back(_cm.curriculum_map(), {"steps:captures": st}, {}, date(2026, 12, 14))
    assert due["id"] == "steps:captures" and due["reason_code"] == "recall"
    # Right first time 3+ days after the pass: alone. Again 3+ days after
    # that: reliable. Wrong: it slipped.
    ok = _cm.standing_from_sessions([_class("captures", True, 4), _class("captures", True, 0, "recall")])
    assert ok.state == StudentState.CAN_DO_ALONE and ok.established
    twice = _cm.standing_from_sessions([_class("captures", True, 8), _class("captures", True, 4, "recall"),
                                        _class("captures", True, 0, "recall")])
    assert twice.state == StudentState.RELIABLE
    slip = _cm.standing_from_sessions([_class("captures", True, 4), _class("captures", True, 0, "recall", clean=False)])
    assert slip.needs_reinforcement
    # Steps: first session introduces; a pass is practice with help; a recall
    # right 3+ days later is shown_independently, and one more after that recalled.
    assert _cm.class_steps([], _class("captures", True, 4)) == ["introduced", "practised_with_help"]
    assert _cm.class_steps([], _class("captures", False, 4)) == ["introduced", "practised_with_help"]
    assert _cm.class_steps([_class("captures", True, 4)], _class("captures", True, 0, "recall")) == \
        ["shown_independently"]
    assert _cm.class_steps([_class("captures", True, 8), _class("captures", True, 4, "recall")],
                           _class("captures", True, 0, "recall")) == ["recalled"]
    # checkmate has no recall item: never owed a look back.
    cm_st = {"steps:checkmate": _cm.standing_from_sessions([_class("checkmate", True, 4)])}
    assert _cm.due_look_back(_cm.curriculum_map(), cm_st, {}, date(2026, 12, 14)) is None


def test_offered_moves_classes_by_his_answer_and_habits_by_their_ceiling():
    ideas = _cm.curriculum_map()
    rook, captures = ideas["steps:rook"], ideas["steps:captures"]
    assert captures.kind == "habit" and captures.high == 1199 and rook.kind == "rules"
    assert _cm.first_steps_student("learning_moves")
    assert not any(_cm.first_steps_student(s) for s in ("know_rules", "plays_regularly", "experienced", None))
    assert _cm.new_to_chess(None, "learning_moves") and not _cm.new_to_chess(640, "learning_moves")
    # How the pieces move: only for "I'm new". A habit: up to 1199, said or not.
    assert _cm.offered(rook, 500, True) and not _cm.offered(rook, 500, False)
    assert _cm.offered(captures, 600) and _cm.offered(captures, 1199) and not _cm.offered(captures, 1200)
    assert not _cm.offered(captures, 1300, True)
    assert _cm.offered(ideas["theme:fork"], 1300)


def test_a_class_he_merely_started_stops_coming_back_above_its_ceiling():
    """Mohit, 20 Dec: a 1400 was given the beginner class "Spot every capture".

    A class he once opened and never passed returned every day, because
    HABIT_STARTED counts as a need at any rating. Clicking a class is not
    evidence that he needs it. A MEASURED need still reaches him at any
    rating -- that is Mohit's 15 Dec rule and it is kept.
    """
    ideas = _cm.curriculum_map()
    assert ideas["steps:captures"].high == 1199

    started = {"steps:captures": _cm.HABIT_STARTED}
    measured = {"steps:captures": _cm.HABIT_NEEDS}

    # Above the ceiling: a started class is dropped, a measured need is not.
    assert _cm.needed_habits(started, ideas, 1400) == frozenset()
    assert _cm.needed_habits(measured, ideas, 1400) == frozenset({"steps:captures"})
    # At and under the ceiling: both reach him, exactly as before.
    for level in (1100, 1199):
        assert _cm.needed_habits(started, ideas, level) == frozenset({"steps:captures"})
        assert _cm.needed_habits(measured, ideas, level) == frozenset({"steps:captures"})
    # Level not known, or a caller that did not read it: unchanged.
    assert _cm.needed_habits(started, ideas, None) == frozenset({"steps:captures"})
    assert _cm.needed_habits(started) == frozenset({"steps:captures"})
    # Evidence that teaches nothing is still never offered.
    for said in (_cm.HABIT_KEEPS, _cm.HABIT_CANNOT_TELL, _cm.HABIT_NO_EVIDENCE):
        assert _cm.needed_habits({"steps:captures": said}, ideas, 900) == frozenset()


def test_only_captures_is_left_with_no_route_to_a_strong_player():
    """Which habits a player above the ceiling can still be given, and why.

    Corrected in review, 20 Dec: an earlier version of this test said
    "captures and threats". threats is in DIAGNOSTIC_HABIT, so the
    diagnostic can still call it a measured need, and a measured need
    reaches him at any rating. Only captures has neither route.
    """
    from services import detector_quality as dq

    # Shadow grade: their own games can never return a measured need.
    for habit in ("steps:captures", "steps:threats"):
        assert not _cm.games_may_decide(habit), habit
    # ...but the diagnostic speaks for threats, and not for captures.
    assert "steps:threats" in _cm.DIAGNOSTIC_HABIT.values()
    assert "steps:captures" not in _cm.DIAGNOSTIC_HABIT.values()
    # loose_pieces is Plan grade, so his games still decide it -- and must.
    assert _cm.games_may_decide("steps:loose_pieces")
    assert dq.can_influence(_cm.HABIT_QUALITY_ID["steps:loose_pieces"], "plan")


def test_opening_a_class_cannot_switch_off_a_measured_need():
    """Found in review, 20 Dec, in my own first fix.

    habit_status sets "started" and returns BEFORE it reads the games, so a
    1500 with a real loose_pieces need who opens the class would have been
    "started" from the next day -- which above the ceiling is not offered.
    Clicking would have turned his measured need off. Above the ceiling a
    started class is judged on its evidence instead.
    """
    ideas = _cm.curriculum_map()
    loose = "steps:loose_pieces"
    started = {loose: _cm.standing_from_sessions([_class("loose_pieces", False, 1)])}
    # 6 missed of 14 chances is the drill rule firing (test_habits_from_evidence).
    chances = {loose: {"missed": 6, "handled": 8}}

    # Above the ceiling "started" no longer short-circuits: the status is
    # whatever his evidence says, so a measured need can still be found.
    # (That it IS found for 6-of-14 is proved end to end, against the real
    # calibration and band, by test_habits_from_evidence.py's
    # test_opening_the_class_does_not_switch_off_a_measured_need_at_1500.)
    at_1500 = _cm.habit_status(ideas, started, chances, games_read=10, rating=1500)
    assert at_1500[loose] != _cm.HABIT_STARTED

    # Under the ceiling, "finish what you began" still wins, as before.
    at_1100 = _cm.habit_status(ideas, started, chances, games_read=10, rating=1100)
    assert at_1100[loose] == _cm.HABIT_STARTED
    # And with no rating given, the old behaviour is unchanged.
    assert _cm.habit_status(ideas, started, chances, games_read=10)[loose] == _cm.HABIT_STARTED

    # "Before every move" is judged the same way, not left on started.
    routine = {_cm.HABIT_ROUTINE: _cm.standing_from_sessions(
        [_class("before_you_move", False, 1)])}
    assert _cm.habit_status(ideas, routine, chances, games_read=10,
                            rating=1500)[_cm.HABIT_ROUTINE] != _cm.HABIT_STARTED
    assert _cm.habit_status(ideas, routine, chances, games_read=10,
                            rating=1100)[_cm.HABIT_ROUTINE] == _cm.HABIT_STARTED


def test_one_game_cannot_start_a_beginner_class_above_the_ceiling():
    """The single rule both callers use (daily_plan.ready_for and
    coach_game_idea.for_session), so the coach game's end screen cannot
    promise a class Home will not show tomorrow."""
    ideas = _cm.curriculum_map()
    proven = {"steps:captures", "theme:fork"}
    # At 1400 the beginner class is filtered out; the tactic is not.
    assert _cm.proved_in_one_game(proven, ideas, 1400) == frozenset({"theme:fork"})
    # At and under the ceiling, and with no rating, nothing is filtered.
    assert _cm.proved_in_one_game(proven, ideas, 1100) == frozenset(proven)
    assert _cm.proved_in_one_game(proven, ideas, None) == frozenset(proven)


def test_the_habit_positions_pools_hold_nothing_at_1400():
    """Why a beginner class is not simply swapped for real positions.

    If this ever fails because positions at 1400+ were built, serving those
    to a strong player becomes possible and the choice should be revisited.
    """
    from services import habit_positions as hp
    import json

    data = json.loads(hp.DATA.read_text(encoding="utf-8"))
    for pool, rows in data["pools"].items():
        top = max(int(r[1]) for r in rows)
        assert top < 1400, "%s now reaches %d" % (pool, top)


def test_no_path_carries_a_class_he_is_not_offered():
    from datetime import date

    ideas = _cm.curriculum_map()
    # A habit he started, or passed, above the ceiling: not continued, not
    # practised, not looked back at.
    started = {"steps:captures": _cm.standing_from_sessions([_class("captures", False, 1)])}
    passed = {"steps:captures": _cm.standing_from_sessions([_class("captures", True, 1)])}
    old_pass = {"steps:captures": _cm.standing_from_sessions([_class("captures", True, 4)])}
    assert _basics(1300, started) is None and _basics(1300, passed) is None
    assert _cm.due_look_back(ideas, old_pass, {}, date(2026, 12, 14), rating=1300) is None
    assert _cm.all_due_topics(ideas, old_pass, {}, date(2026, 12, 14), rating=1300) == []
    # Under the ceiling, all three as before (R94).
    assert _basics(900, started)["reason_code"] == "continue"
    assert _basics(900, passed)["practice"] is True
    assert _cm.due_look_back(ideas, old_pass, {}, date(2026, 12, 14), rating=900)["id"] == "steps:captures"
    assert _cm.all_due_topics(ideas, old_pass, {}, date(2026, 12, 14), rating=900) == ["lesson:steps:captures"]
    # A how-the-pieces-move class he started, with no "I'm new": not continued
    # nor looked back at; with it, both.
    rook_started = {"steps:rook": _cm.standing_from_sessions([_class("rook", False, 1)])}
    rook_passed = {"steps:rook": _cm.standing_from_sessions([_class("rook", True, 4)])}
    assert (_basics(600, rook_started) or {}).get("id") != "steps:rook"
    assert _basics(600, rook_started, first_steps=True)["id"] == "steps:rook"
    assert _cm.due_look_back(ideas, rook_passed, {}, date(2026, 12, 14), rating=600) is None
    assert _cm.due_look_back(ideas, rook_passed, {}, date(2026, 12, 14), rating=600,
                             first_steps=True)["id"] == "steps:rook"
    # A habit above its ceiling never stands in front of a ladder idea:
    # "hanging piece" comes after "pieces with no protector".
    focus = _cm.habits_in_focus("piece_safety")
    assert "steps:loose_pieces" in ideas["theme:hanging_piece"].after
    assert not any(i.id.startswith("steps:") for i in _cm.ready_ideas(ideas, {}, 1300, focus=focus))
    assert _cm._met("steps:loose_pieces", ideas, {}, 1300, focus=focus)


# --------------------------------------------------------------------------
# Practice on real games, the day after a habit class (coordinator, 14 Dec)
# --------------------------------------------------------------------------
def _practice(cid, days_ago, wrong):
    from datetime import datetime, timedelta, timezone

    t = datetime(2026, 12, 14, 12, tzinfo=timezone.utc) - timedelta(days=days_ago)
    items = [{"item_id": f"p{i}"} for i in range(3)]
    state = {f"p{i}": {"clean": i >= wrong, "solved": True} for i in range(3)}
    return {"class_id": cid, "kind": "practice", "started_at": t - timedelta(minutes=5), "finished_at": t,
            "items": items, "item_state": state}


def test_the_day_after_a_habit_class_new_is_its_practice_once():
    passed = {"steps:captures": _cm.standing_from_sessions([_class("captures", True, 1)])}
    pick = _basics(600, passed)
    assert pick["id"] == "steps:captures" and pick["practice"] is True
    assert pick["reason_code"] == "practice" and pick["reason_text"] == "You passed it yesterday."
    # Passed today: the class is the day's learning; practice waits for tomorrow.
    today = {"steps:captures": _cm.standing_from_sessions([_class("captures", True, 0)])}
    assert _basics(600, today)["id"] == "steps:threats"
    # Back after four days: still offered, with the day named.
    later = {"steps:captures": _cm.standing_from_sessions([_class("captures", True, 4)])}
    assert _basics(600, later)["reason_text"] == "You passed it on Thursday."
    # Too long ago, already practised, or offered on an earlier day: the next class.
    old = {"steps:captures": _cm.standing_from_sessions([_class("captures", True, 8)])}
    assert _basics(600, old)["id"] == "steps:threats"
    done = {"steps:captures": _cm.standing_from_sessions([_class("captures", True, 2), _practice("captures", 1, 0)])}
    assert done["steps:captures"].practised and _basics(600, done)["id"] == "steps:threats"
    # "Starting the game" has no real-game positions: no practice.
    opening = {"steps:opening_basics": _cm.standing_from_sessions([_class("opening_basics", True, 1)])}
    assert not (_basics(600, opening) or {}).get("practice")


def test_a_practice_is_help_not_recall_and_two_misses_bring_the_look_back_first():
    from datetime import date

    clean = _cm.standing_from_sessions([_class("captures", True, 2), _practice("captures", 1, 1)])
    assert clean.state == StudentState.CAN_DO_WITH_HELP and not clean.needs_reinforcement and not clean.recalled
    slipped = _cm.standing_from_sessions([_class("captures", True, 2), _practice("captures", 1, 2)])
    assert slipped.needs_reinforcement
    due = _cm.due_look_back(_cm.curriculum_map(), {"steps:captures": slipped}, {}, date(2026, 12, 14))
    assert due["id"] == "steps:captures" and due["reason_code"] == "slipped"
    # A look back right first time afterwards clears it.
    back = _cm.standing_from_sessions([_class("captures", True, 4), _practice("captures", 3, 3),
                                       _class("captures", True, 0, "recall")])
    assert not back.needs_reinforcement and back.state == StudentState.CAN_DO_ALONE
    # Coach memory: practice is practised_with_help, whatever the answers.
    assert _cm.class_steps([_class("captures", True, 2)], _practice("captures", 1, 0)) == ["practised_with_help"]
