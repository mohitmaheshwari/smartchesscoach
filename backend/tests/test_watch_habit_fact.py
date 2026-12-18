"""The habit a Watch stop teaches comes from the proved reason (18 Dec, WATCH\\luna_rating.md).

The Remember line was the commonest weak spot: it was built from whatever move
the script named. The habit now comes from lines.cost_reasons, the same proved
reasons the packet already gives, and goes into the packet as a fact.
"""
from services.watch_session.habit import _listed, habit_to_teach
from services.watch_session.lesson_checks import remember_problems

FEN = "4k3/8/8/8/8/8/8/R3K3 w - - 0 1"


def _line(label, sans, *, mat=0, cp=0, mover_lost=(), other_lost=(), captures=(), mate=False, **kw):
    return {"label": label, "san": sans[0], "line_san": list(sans), "events": kw.pop("events", []),
            "captures": list(captures), "mover_lost": list(mover_lost), "other_lost": list(other_lost),
            "material_for_mover": mat, "ends_in_mate": mate, "cp_at_end_for_mover": cp, **kw}


def _stop(lines, *, is_user=True, kinds=("played_vs_stronger",)):
    return {"fen": FEN, "is_user": is_user, "kinds": list(kinds), "branches": lines}


def test_a_move_that_allows_mate_teaches_the_mate_check():
    stop = _stop([_line("played", ["Ra2", "Kd7", "Kd1", "Qd2#"], mate=True, cp=-10000),
                  _line("stronger", ["Ra8+", "Kd7"], cp=0)])
    h = habit_to_teach(stop)
    assert h["habit"] == "Before you move: check whether it allows mate. Here Ra2 allows Qd2, checkmate."
    assert h["move"] == "Qd2"          # cost_reasons names moves without + or #


def test_a_better_capture_teaches_looking_for_it():
    stop = _stop([_line("played", ["Ra2", "Kd7"], cp=0),
                  _line("stronger", ["Rxa8", "Kd7"], mat=3, cp=300, other_lost=["knight"],
                        captures=[{"i": 0, "san": "Rxa8", "by": "mover", "took": "knight"}])])
    h = habit_to_teach(stop)
    assert h["habit"] == ("Before you settle on a move, look for a capture that wins more: here Rxa8 takes a "
                          "knight and loses nothing.")


def test_their_costly_move_teaches_what_the_trades_leave_when_the_result_agrees():
    stop = _stop([_line("played", ["Kd7", "Rxa7+", "Kc6"], mat=-1, cp=-200, mover_lost=["pawn"],
                        captures=[{"i": 1, "san": "Rxa7+", "by": "other", "took": "pawn"}])], is_user=False)
    assert habit_to_teach(stop)["habit"] == ("When they move, look for what you can win. Here after Kd7, they "
                                             "give a pawn and get nothing.")


def test_a_material_count_the_result_does_not_back_teaches_nothing():
    stop = _stop([_line("played", ["Kd7", "Rxa7+", "Kc6"], mat=-1, cp=40, mover_lost=["pawn"],
                        captures=[{"i": 1, "san": "Rxa7+", "by": "other", "took": "pawn"}])], is_user=False)
    assert habit_to_teach(stop) is None


def test_no_proved_reason_means_no_habit():
    stop = _stop([_line("played", ["Ra2", "Kd7"], cp=-80), _line("stronger", ["Ra8+", "Kd7"], cp=-20)])
    assert habit_to_teach(stop) is None


def test_pieces_are_counted_in_words():
    assert _listed(["rook", "rook", "queen"]) == "two rooks and a queen"
    assert _listed([]) == "nothing"


def test_a_new_remember_line_must_name_the_habits_move():
    stop = _stop([_line("played", ["Ra2", "Kd7"], cp=0), _line("stronger", ["Ra8+", "Kd7"], cp=300)])
    off = remember_problems({"remember": "Before you move, look for a check: here Ra8+ would give check.",
                             "_habit_move": "Rxa8"}, stop)
    on = remember_problems({"remember": "Before you move, look for a capture: here Rxa8 would take their knight.",
                            "_habit_move": "Rxa8"}, stop)
    assert "remember_not_the_habit" in {p["check"] for p in off}
    assert "remember_not_the_habit" not in {p["check"] for p in on}
