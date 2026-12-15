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


def status(chances=None, games_read=0, diagnostic=None, standings=None):
    return cm.habit_status(IDEAS, standings or {}, chances or {}, games_read, (), diagnostic)


def counts(missed, handled):
    return {"missed": missed, "handled": handled}


# ---------------------------------------------------------------------------
# The proof: same rating, different games, different plans
# ---------------------------------------------------------------------------
def test_two_students_at_the_same_rating_get_different_plans_because_their_games_differ():
    # A leaves pieces where they are lost and passes up free captures.
    a, _ = day_plan(_DB(**_evidence(captures=(3, 0), loose=(3, 0))), 1000)
    # B takes the free captures and keeps his pieces safe.
    b, _ = day_plan(_DB(**_evidence(captures=(0, 3), loose=(0, 3), threats=(0, 3))), 1000)
    assert a["basics"]["id"] == "steps:captures"
    assert b["basics"] is None
    new_b = dp.pick_new(1000, {}, set(), list(dp.NEW_KINDS), None, (), b)
    assert not str(new_b["id"]).startswith("steps:")


def test_a_player_rated_above_the_old_ceiling_gets_the_habit_his_games_ask_for():
    plan, _ = day_plan(_DB(**_evidence(loose=(4, 1))), 1500)
    # The chain: captures and threats are presumed (his games do not ask for
    # them), so loose pieces is ready at once.
    assert plan["basics"]["id"] == "steps:loose_pieces"


# ---------------------------------------------------------------------------
# No evidence and keeping it are different things (coordinator, 15 Dec)
# ---------------------------------------------------------------------------
def test_no_read_game_and_no_diagnostic_is_no_evidence():
    out = status()
    assert all(out[h] == cm.HABIT_NO_EVIDENCE for h in HABITS)
    assert cm.needed_habits(out) == frozenset()


def test_games_with_chances_handled_mean_he_keeps_the_habit():
    out = status({"steps:captures": counts(0, 4), "steps:loose_pieces": counts(1, 3),
                  "steps:threats": counts(0, 3)}, games_read=10)
    assert out["steps:captures"] == out["steps:loose_pieces"] == out["steps:threats"] == cm.HABIT_KEEPS
    assert out["steps:before_you_move"] == cm.HABIT_KEEPS
    assert cm.needed_habits(out) == frozenset()


def test_too_few_chances_cannot_tell_which_is_neither_a_need_nor_keeping_it():
    out = status({"steps:captures": counts(2, 0)}, games_read=10)
    assert out["steps:captures"] == cm.HABIT_CANNOT_TELL      # two misses, two chances: not yet
    assert out["steps:opening_basics"] == cm.HABIT_CANNOT_TELL  # games cannot show openings


def test_more_chances_missed_than_handled_is_a_need():
    out = status({"steps:captures": counts(3, 2), "steps:threats": counts(2, 2)}, games_read=10)
    assert out["steps:captures"] == cm.HABIT_NEEDS
    assert out["steps:threats"] == cm.HABIT_KEEPS              # missed must beat handled
    assert out["steps:before_you_move"] == cm.HABIT_NEEDS      # one of the three is enough


# ---------------------------------------------------------------------------
# The window and whose moves count
# ---------------------------------------------------------------------------
def test_only_the_last_ten_games_count():
    ev = _evidence(captures=(0, 3), games=12)
    # Three misses, all in the two oldest games (e10, e11).
    rows = ev["move_observations"].rows + [
        {"user_id": "u1", "game_id": g, "ply": 90 + i, "color": "white",
         "tactic_opportunity": {"free_material": {"eligible": True, "fires": True}}}
        for i, g in enumerate(("e10", "e11", "e11"))]
    games, chances, _ = dp_run(dp.habit_evidence(_DB(games=ev["games"], move_observations=_Coll(rows)), "u1"))
    assert games == cm.HABIT_RECENT_GAMES == 10
    assert chances["steps:captures"] == counts(0, 3)


def test_games_with_the_coach_and_the_opponents_moves_do_not_count():
    games = [{"game_id": "c1", "platform": "coach", "user_color": "white"},
             {"game_id": "g1", "platform": "lichess", "user_color": "white"}]
    miss = {"tactic_opportunity": {"free_material": {"eligible": True, "fires": True}}}
    rows = [{"game_id": "c1", "color": "white", **miss},
            {"game_id": "g1", "color": "black", **miss},
            {"game_id": "g1", "color": "white", **miss}]
    assert cm.habit_chances(games, rows)["steps:captures"] == counts(1, 0)


def test_a_missed_fork_is_not_a_missed_capture():
    rows = [{"game_id": "g1", "color": "white",
             "tactic_opportunity": {"fork": {"eligible": True, "fires": True}}}]
    games = [{"game_id": "g1", "platform": "lichess", "user_color": "white"}]
    assert cm.habit_chances(games, rows)["steps:captures"] == counts(0, 0)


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
    games_keep = {"steps:loose_pieces": counts(0, 3)}
    early = status(games_keep, games_read=4, diagnostic=reading(True, piece_safety="weak"))
    assert early["steps:loose_pieces"] == cm.HABIT_NEEDS
    later = status(games_keep, games_read=10, diagnostic=reading(False, piece_safety="weak"))
    assert later["steps:loose_pieces"] == cm.HABIT_KEEPS


# ---------------------------------------------------------------------------
# A class he started stays until he passes it; the beginner path is his own
# ---------------------------------------------------------------------------
def test_a_class_he_started_stays_until_he_passes_it_even_with_no_evidence():
    started = _Coll([{"user_id": "u1", "self_serve": True, "kind": "class", "class_id": "threats", "passed": False,
                      "started_at": at(1) - timedelta(minutes=5), "finished_at": at(1), "item_state": {}}])
    plan, _ = day_plan(_DB(academy_class_sessions=started), 1400)
    assert plan["basics"]["id"] == "steps:threats" and plan["basics"]["reason_code"] == "continue"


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
