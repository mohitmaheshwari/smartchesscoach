"""Habits from the student's own evidence, not the rating (Mohit, 15 Dec:
"if that's not your weakness, it should not do that, i want you to be very
adaptive"). And a tactic his games show he misses is never presumed known,
however far below his rating.

Fixtures only: no real student is read.
"""
from datetime import timedelta

from services import curriculum_map as cm
from services import daily_plan as dp
from tests.test_curriculum_wiring import NOW, _Coll, _DB, _evidence, _users, at, day_plan

IDEAS = cm.curriculum_map()
HABITS = ("steps:captures", "steps:threats", "steps:loose_pieces", "steps:before_you_move",
          "steps:opening_basics")


def status(chances=None, games_read=0, diagnostic=None, standings=None, band=None):
    return cm.habit_status(IDEAS, standings or {}, chances or {}, games_read, (), diagnostic, band)


def counts(missed, handled):
    return {"missed": missed, "handled": handled}


# ---------------------------------------------------------------------------
# The proof: same rating, different games, different plans
# ---------------------------------------------------------------------------
def test_two_students_at_the_same_rating_get_different_plans_because_their_games_differ():
    # A leaves a piece where it is lost on 6 of his 20 chances (30%).
    a, _ = day_plan(_DB(**_evidence(loose=(6, 14))), 1000)
    # B on 1 of 25: in line with players at his level.
    b, _ = day_plan(_DB(**_evidence(loose=(1, 24))), 1000)
    assert a["basics"]["id"] == "steps:loose_pieces"
    assert b["basics"] is None
    new_b = dp.pick_new(1000, {}, set(), list(dp.NEW_KINDS), None, (), b)
    assert not str(new_b["id"]).startswith("steps:")


def test_a_player_rated_above_the_old_ceiling_gets_the_habit_his_games_ask_for():
    plan, _ = day_plan(_DB(**_evidence(loose=(6, 14))), 1500)
    # captures and threats are not asked for, so they are presumed and loose
    # pieces is ready at once.
    assert plan["basics"]["id"] == "steps:loose_pieces"


# ---------------------------------------------------------------------------
# The verdict is the calibrated drill rule, not a number picked here
# ---------------------------------------------------------------------------
def test_needs_is_the_coach_files_own_drill_rule():
    from services import player_behaviour_reading as pbr

    key = cm.HABIT_QUALITY_ID["steps:loose_pieces"]
    for missed, handled, band in ((6, 14, None), (5, 15, "beginner_low"), (3, 37, "intermediate"),
                                  (2, 38, "intermediate"), (1, 24, None)):
        out = status({"steps:loose_pieces": counts(missed, handled)}, games_read=10, band=band)
        owed = bool(pbr.needs_drill(key, missed, missed + handled, band))
        assert (out["steps:loose_pieces"] == cm.HABIT_NEEDS) == owed


def test_the_same_rate_is_ordinary_for_a_beginner_and_a_need_at_intermediate():
    # 3 of 30 (10%): under the beginner band's 14.4%, far over intermediate's 2.7%.
    low = status({"steps:loose_pieces": counts(3, 27)}, games_read=10, band="beginner_low")
    mid = status({"steps:loose_pieces": counts(3, 27)}, games_read=10, band="intermediate")
    assert low["steps:loose_pieces"] == cm.HABIT_KEEPS
    assert mid["steps:loose_pieces"] == cm.HABIT_NEEDS


def test_a_shadow_grade_count_never_decides_a_habit():
    # Captures and threats are counted, but their detectors are Shadow grade
    # (detector_quality): his games say nothing about them to the plan.
    assert not cm.games_may_decide("steps:captures") and not cm.games_may_decide("steps:threats")
    assert cm.games_may_decide("steps:loose_pieces")
    out = status({"steps:captures": counts(15, 5), "steps:threats": counts(15, 5)}, games_read=10)
    assert out["steps:captures"] == out["steps:threats"] == cm.HABIT_CANNOT_TELL


# ---------------------------------------------------------------------------
# No evidence and keeping it are different things (coordinator, 15 Dec)
# ---------------------------------------------------------------------------
def test_no_read_game_and_no_diagnostic_is_no_evidence():
    out = status()
    assert all(out[h] == cm.HABIT_NO_EVIDENCE for h in HABITS)
    assert cm.needed_habits(out) == frozenset()


def test_games_with_chances_handled_mean_he_keeps_the_habit():
    out = status({"steps:loose_pieces": counts(0, 30)}, games_read=10)
    assert out["steps:loose_pieces"] == cm.HABIT_KEEPS
    assert cm.needed_habits(out) == frozenset()


def test_too_few_chances_cannot_tell_which_is_neither_a_need_nor_keeping_it():
    out = status({"steps:loose_pieces": counts(5, 5)}, games_read=10)
    assert out["steps:loose_pieces"] == cm.HABIT_CANNOT_TELL     # 10 chances, under MIN_CHANCES
    assert out["steps:opening_basics"] == cm.HABIT_CANNOT_TELL   # games cannot show openings


def test_the_routine_follows_a_need():
    out = status({"steps:loose_pieces": counts(6, 14)}, games_read=10)
    assert out["steps:loose_pieces"] == out["steps:before_you_move"] == cm.HABIT_NEEDS


# ---------------------------------------------------------------------------
# The window and whose moves count
# ---------------------------------------------------------------------------
def test_only_the_last_ten_games_count():
    ev = _evidence(loose=(0, 20), games=12)
    # Six misses, all in the two oldest games (e10, e11).
    rows = ev["move_observations"].rows + [
        {"user_id": "u1", "game_id": ("e10", "e11")[i % 2], "ply": 90 + i, "color": "white",
         "destination_safety_exact": {"eligible": True, "outcome": "miss"}} for i in range(6)]
    games, chances, _, _ = dp_run(dp.habit_evidence(_DB(games=ev["games"], move_observations=_Coll(rows)), "u1"))
    assert games == cm.HABIT_RECENT_GAMES == 10
    assert chances["steps:loose_pieces"]["missed"] == 0


def test_games_with_the_coach_and_the_opponents_moves_do_not_count():
    games = [{"game_id": "c1", "platform": "coach", "user_color": "white"},
             {"game_id": "g1", "platform": "lichess", "user_color": "white"}]
    miss = {"destination_safety_exact": {"eligible": True, "outcome": "miss"}}
    rows = [{"game_id": "c1", "color": "white", **miss},
            {"game_id": "g1", "color": "black", **miss},
            {"game_id": "g1", "color": "white", **miss}]
    assert cm.habit_chances(games, rows)["steps:loose_pieces"] == counts(1, 0)


def test_a_missed_fork_is_not_a_missed_capture():
    rows = [{"game_id": "g1", "color": "white",
             "tactic_opportunity": {"fork": {"eligible": True, "fires": True, "coachable": True}}}]
    games = [{"game_id": "g1", "platform": "lichess", "user_color": "white"}]
    assert cm.habit_chances(games, rows)["steps:captures"] == counts(0, 0)


def test_a_skipped_free_capture_is_a_miss_only_when_it_cost_something():
    games = [{"game_id": "g1", "platform": "lichess", "user_color": "white"}]
    skip = {"game_id": "g1", "color": "white",
            "tactic_opportunity": {"free_material": {"eligible": True, "fires": True}}}
    rows = [
        {**skip, "execution_quality": "mistake", "cp_loss": 200},   # cost a lot: missed
        {**skip, "execution_quality": "good", "cp_loss": 20},       # did as well: handled
        {**skip, "cp_loss": 0},                                     # no engine grade: cannot tell
        {"game_id": "g1", "color": "white", "execution_quality": "best", "cp_loss": 0,
         "tactic_opportunity": {"free_material": {"eligible": True, "fires": False}}},  # took it
    ]
    assert cm.habit_chances(games, rows)["steps:captures"] == counts(1, 2)


def test_loose_pieces_count_only_moves_that_had_the_chance():
    rows = [{"game_id": "g1", "color": "white", "destination_safety_exact": {"eligible": False, "outcome": "miss"}},
            {"game_id": "g1", "color": "white", "destination_safety_exact": {"eligible": True, "outcome": "miss"}}]
    games = [{"game_id": "g1", "platform": "lichess", "user_color": "white"}]
    assert cm.habit_chances(games, rows)["steps:loose_pieces"] == counts(1, 0)


# ---------------------------------------------------------------------------
# The diagnostic, before the games lead
# ---------------------------------------------------------------------------
def reading(leads, **ideas):
    return {"answered": 4, "leads": leads,
            "ideas": [{"key": k, "weakness": v == "weak", "showed": "alone" if v == "alone" else "missed",
                       "sure": True} for k, v in ideas.items()]}


def test_with_no_games_the_diagnostic_decides():
    out = status(diagnostic=reading(True, piece_safety="weak", threat_response="alone"))
    assert out["steps:loose_pieces"] == cm.HABIT_NEEDS
    assert out["steps:threats"] == cm.HABIT_KEEPS
    assert out["steps:captures"] == cm.HABIT_CANNOT_TELL      # answered, but nothing on captures


def test_the_diagnostic_leads_until_ten_games_then_the_games_do():
    games_keep = {"steps:loose_pieces": counts(0, 25)}
    early = status(games_keep, games_read=4, diagnostic=reading(True, piece_safety="weak"))
    assert early["steps:loose_pieces"] == cm.HABIT_NEEDS
    later = status(games_keep, games_read=10, diagnostic=reading(False, piece_safety="weak"))
    assert later["steps:loose_pieces"] == cm.HABIT_KEEPS


# ---------------------------------------------------------------------------
# A class he started stays until he passes it; the beginner path is his own
# ---------------------------------------------------------------------------
def test_a_class_he_started_stays_until_he_passes_it_under_the_ceiling():
    started = _Coll([{"user_id": "u1", "self_serve": True, "kind": "class", "class_id": "threats", "passed": False,
                      "started_at": at(1) - timedelta(minutes=5), "finished_at": at(1), "item_state": {}}])
    plan, _ = day_plan(_DB(academy_class_sessions=started), 1100)
    assert plan["basics"]["id"] == "steps:threats" and plan["basics"]["reason_code"] == "continue"


def test_opening_the_class_does_not_switch_off_a_measured_need_at_1500():
    """Found in review, 20 Dec. A 1500 whose games show loose pieces is
    offered that habit; he opens the class and does not pass. From the next
    day his status is "started", which above the ceiling is not offered --
    so clicking would have turned his real need off. It must not."""
    started = _Coll([{"user_id": "u1", "self_serve": True, "kind": "class", "class_id": "loose_pieces",
                      "passed": False, "started_at": at(1) - timedelta(minutes=5), "finished_at": at(1),
                      "item_state": {}}])
    db = _DB(academy_class_sessions=started, **_evidence(loose=(6, 14)))
    plan, _ = day_plan(db, 1500)
    assert plan["basics"]["id"] == "steps:loose_pieces"


def test_a_class_he_started_stops_coming_back_above_the_ceiling():
    """Changed 20 Dec. This used to assert the opposite at 1400.

    Mohit saw a 1400 given the beginner class "Spot every capture" day after
    day. The only reason it kept coming was that he had once opened it:
    HABIT_STARTED counted as a need at any rating. Clicking a class is not
    evidence of needing it. His stored sessions are untouched -- he can still
    finish it himself; it just stops being tomorrow's NEW.
    """
    started = _Coll([{"user_id": "u1", "self_serve": True, "kind": "class", "class_id": "threats", "passed": False,
                      "started_at": at(1) - timedelta(minutes=5), "finished_at": at(1), "item_state": {}}])
    plan, _ = day_plan(_DB(academy_class_sessions=started), 1400)
    assert plan["basics"] is None


def test_a_student_who_said_he_is_new_keeps_the_beginner_path():
    plan, _ = day_plan(_DB(users=_users("learning_moves")), None)
    assert plan["basics"]["id"] == "steps:rook"


# ---------------------------------------------------------------------------
# Change 3: a missed tactic is never presumed known
# ---------------------------------------------------------------------------
def test_a_tactic_far_below_his_rating_is_taught_when_his_games_show_he_misses_it():
    idea = "theme:mate_in_one"                     # median 943, far below 2000 - 400
    pick = cm.next_new(IDEAS, {}, 2000, now=NOW, family_order=("tactic",))
    assert pick["id"] != idea
    pick = cm.next_new(IDEAS, {}, 2000, now=NOW, family_order=("tactic",), missed=[idea])
    assert pick["id"] == idea and pick["reason_code"] == "in_games"


def test_the_day_plan_passes_his_missed_ideas_to_the_ladder():
    plan, _ = day_plan(_DB(), 2000, priority=["mate_in_one"])
    assert plan["tactic"]["id"] == "theme:mate_in_one"
    plan, _ = day_plan(_DB(), 2000)
    assert plan["tactic"]["id"] != "theme:mate_in_one"


def dp_run(coro):
    import asyncio

    return asyncio.run(coro)
