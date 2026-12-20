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
    # Qd2# comes after Kd7 Kd1, not as the next move, so it is not worded "Ra2 allows Qd2" (held-out
    # 18 Dec, h55: the claim verifier holds "allows X" when X is not the next move).
    assert h["habit"] == ("Before you move: check whether it allows mate. Here after Ra2, the line ends in "
                          "checkmate with Qd2.")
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


# ------------------------------------------------- 18 Dec: reasons the board proves, more often

import chess  # noqa: E402

from services.watch_session.lines import settles_at, walk  # noqa: E402


def test_a_line_is_shown_until_the_material_settles():
    # 1.Kd2 Kd7 2.Kc3 Kc6 3.Rxa6+: the capture lands on the 5th ply; the plain cut (4) would miss it.
    board = chess.Board("4k3/8/p7/8/8/8/8/R3K3 w - - 0 1")
    pv, b = [], board.copy()
    for san in ["Kd2", "Kd7", "Kc3", "Kc6", "Rxa6+"]:
        mv = b.parse_san(san)
        pv.append(mv)
        b.push(mv)
    assert settles_at(board, pv, 4) == 5
    assert settles_at(board, pv, 5) is None


def test_a_promotion_counts_as_material_and_is_named():
    board = chess.Board("8/P7/8/8/8/8/k7/4K3 w - - 0 1")
    w = walk(board, [board.parse_san("a8=Q")], chess.WHITE)
    assert w["material_for_mover"] == 8 and w["mover_promoted"] == ["queen"]
    assert "promotion" in w["events"][0]["motifs"]


def test_a_missing_take_back_is_the_reason_when_taking_back_is_better():
    # The viewer just took on f2; Black (to move) should take back with Qxf2 but plays Kh8.
    stop = _stop([_line("played", ["Kh8", "Bd4"], cp=-300),
                  _line("stronger", ["Qxf2+", "Kd1"], cp=0, takes_back_on="f2")], is_user=False)
    stop["fen"] = "6k1/8/8/8/8/8/5Bq1/4K3 b - - 0 1"
    h = habit_to_teach(stop)
    assert h["habit"] == ("After you take, check whether they take back: here after Kh8 your bishop on f2 stays, "
                          "and you keep what it took.")


def test_a_take_back_that_is_not_better_teaches_nothing():
    stop = _stop([_line("played", ["Kh8", "Bd4"], cp=0),
                  _line("stronger", ["Qxf2+", "Kd1"], cp=-20, takes_back_on="f2")], is_user=False)
    stop["fen"] = "6k1/8/8/8/8/8/5Bq1/4K3 b - - 0 1"
    assert habit_to_teach(stop) is None


def test_their_better_move_winning_a_loose_pawn_teaches_checking_your_pawns():
    stop = _stop([_line("played", ["Kd8", "Ra2"], cp=0),
                  _line("stronger", ["Qxa2", "Kd1"], mat=1, cp=200,
                        captures=[{"i": 0, "san": "Qxa2", "by": "mover", "took": "pawn"}])], is_user=False)
    assert habit_to_teach(stop)["habit"] == ("Before you move, check which of your pawns is loose: here Qxa2 "
                                             "would win your pawn and keep it.")


def test_a_pawn_grab_that_is_taken_straight_back_is_not_a_loose_pawn():
    stop = _stop([_line("played", ["Kd8", "Ra2"], cp=0),
                  _line("stronger", ["Qxa2", "Rxa2"], mat=1, cp=200,
                        captures=[{"i": 0, "san": "Qxa2", "by": "mover", "took": "pawn"},
                                  {"i": 1, "san": "Rxa2", "by": "other", "took": "queen"}])], is_user=False)
    assert habit_to_teach(stop) is None
