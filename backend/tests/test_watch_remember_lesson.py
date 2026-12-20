"""The Remember line teaches a move its own lines back (rated 18 Dec, WATCH\\luna_rating.md).

The commonest fault in 120 shown stops was a Remember line teaching the wrong
thing: "look for a check: here Qd5+ would give check" from a line that ends
worse for the student, "count the pieces" on a trade that cost him nothing,
"When they play b4, look for ...". Positions are hand-built.
"""
from services.watch_session.lesson_checks import remember_problems
from services.watch_session.view import public_stop

WHITE_TO_MOVE = "4k3/8/8/8/8/8/8/R3K3 w - - 0 1"
BLACK_TO_MOVE = "4k3/8/8/8/8/8/8/R3K3 b - - 0 1"


def _checks(stop, remember):
    return sorted({p["check"] for p in remember_problems({"remember": remember}, stop)})


def _viewer_stop(best_cp, played_cp=200):
    return {"fen": WHITE_TO_MOVE, "is_user": True, "branches": [
        {"label": "played", "san": "Ra2", "line_san": ["Ra2", "Kd7"], "cp_at_end_for_mover": played_cp,
         "material_for_mover": 0},
        {"label": "best", "san": "Ra8+", "line_san": ["Ra8+", "Kd7", "Rh8"], "cp_at_end_for_mover": best_cp,
         "material_for_mover": 0}]}


def test_a_move_offered_from_a_line_worse_than_the_game_is_caught():
    assert _checks(_viewer_stop(100), "Before you move your rook, look for a check: here Ra8+ would give "
                                      "check.") == ["lesson_move_does_not_work"]


def test_a_move_whose_line_is_better_than_the_game_passes():
    assert _checks(_viewer_stop(300), "Before you move your rook, look for a check: here Ra8+ would give "
                                      "check.") == []


def test_the_best_move_of_a_lost_position_still_passes_when_it_beats_the_game():
    # Both lines end worse for him; the best one is still the lesson.
    assert _checks(_viewer_stop(-90, played_cp=-300), "Before you move, look for a check: here Ra8+ would "
                                                      "give check.") == []


def test_a_move_named_as_a_warning_is_not_read_as_offered():
    assert _checks(_viewer_stop(100), "Before you move your rook, check what it leaves: here Ra8+ let their "
                                      "king walk away.") == []


def _their_mistake_stop(cp_for_black):
    # Black's Kd7 is the stop; White (the viewer) could punish with Ra7+ in the played line.
    return {"fen": BLACK_TO_MOVE, "is_user": False, "branches": [
        {"label": "played", "san": "Kd7", "line_san": ["Kd7", "Ra7+", "Kc6"], "missed": True,
         "cp_at_end_for_mover": cp_for_black, "material_for_mover": 0}]}


def test_a_punishment_that_wins_something_passes():
    assert _checks(_their_mistake_stop(-300), "When they move their king, look for a check: here Ra7+ would "
                                              "give check.") == []


def test_a_punishment_that_ends_level_is_caught():
    assert _checks(_their_mistake_stop(40), "When they move their king, look for a check: here Ra7+ would "
                                            "give check.") == ["lesson_move_does_not_work"]


def test_counting_a_trade_that_cost_nothing_is_caught():
    stop = _viewer_stop(300)
    stop["branches"][0]["material_for_mover"] = 1
    assert _checks(stop, "Before you trade knights, count the pieces each side gives up: here you gave a "
                         "knight and got a knight and a pawn.") == ["count_on_a_trade_that_cost_nothing"]


def test_counting_a_trade_that_cost_him_passes():
    stop = _viewer_stop(300)
    stop["branches"][0]["material_for_mover"] = -2
    assert _checks(stop, "Before you start a trade, count the pieces each side gives up: here you gave a "
                         "rook for a knight.") == []


def test_a_rule_built_from_one_move_name_is_caught():
    assert _checks(_viewer_stop(300), "When they play b4, look for a pawn you can take: here Ra8+ would give "
                                      "check.") == ["rule_from_one_move"]
    assert _checks(_viewer_stop(300), "When they push a pawn, look for a check: here Ra8+ would give "
                                      "check.") == []


def test_a_saved_stop_keeps_its_beats_and_loses_only_the_bad_remember_line(monkeypatch):
    stop = {**_viewer_stop(100), "ply": 0, "move_number": 1, "mover": "white", "kinds": ["played_vs_stronger"],
            "script": {"beats": [{"say": "What would you play here?", "board": "position", "upto": 0}],
                       "remember": "Before you move your rook, look for a check: here Ra8+ would give check."}}
    out = public_stop(stop)
    assert out["remember"] == "" and out["beats"]
    stop["branches"][1]["cp_at_end_for_mover"] = 300
    # Since the re-rate fixes a Remember line also needs a proved habit (writer.finish_script).
    from services.watch_session import habit
    monkeypatch.setattr(habit, "habit_to_teach", lambda s: {"habit": "look for a check", "move": "Ra8+"})
    assert public_stop(stop)["remember"].startswith("Before you move your rook")
