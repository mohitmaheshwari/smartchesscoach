"""A skewer is named only when the engine's own line wins the piece behind.

The geometry alone called R2xe3 a skewer (a queen in front, a pawn behind)
when the reply was simply fxe3. On the 33 skewer labels in the 12-student
cohort, 7 were backed by Stockfish and 26 were not (17 Dec). The gate reads
the stored line after the best move (`pv_after_best`), as the pin is read by
its prover. Positions here are built by hand, not taken from student games.
"""
from services.cognitive_gap_subtypes import (
    _detect_tactic_on_move,
    _skewer_is_provable,
    classify_missed_tactic,
)

import chess

# White to play Ra1-e1+: the king on e5 is in front, the rook on e8 behind.
SKEWER = "4r3/8/8/4k3/8/8/8/R5K1 w - - 0 1"
# The same, with a black knight on d3 that can take the rook on e1.
TAKEN_BACK = "4r3/8/8/4k3/8/3n4/8/R5K1 w - - 0 1"


def mv(fen, line, best="a1e1", cp_loss=500):
    return {"fen_before": fen, "best_move_uci": best, "cp_loss": cp_loss,
            "pv_after_best": line, "move": "Kh1", "evaluation": "blunder"}


def test_the_positions_are_skewers_by_geometry():
    for fen in (SKEWER, TAKEN_BACK):
        assert _detect_tactic_on_move(chess.Board(fen), "a1e1") == "skewer"


def test_the_king_steps_aside_and_the_rook_behind_falls():
    subtype, _ = classify_missed_tactic(mv(SKEWER, ["Kd6", "Rxe8"]), None, None)
    assert subtype == "missed_skewer"


def test_the_skewering_piece_is_just_taken_back():
    # The R2xe3 / fxe3 shape: the geometry is there, the skewer is not.
    m = mv(TAKEN_BACK, ["Nxe1", "Kf2"])
    assert not _skewer_is_provable(chess.Board(TAKEN_BACK), "a1e1", m)
    subtype, _ = classify_missed_tactic(m, None, None)
    assert subtype == "missed_generic_tactic"


def test_no_stored_line_names_no_skewer():
    subtype, _ = classify_missed_tactic(mv(SKEWER, []), None, None)
    assert subtype == "missed_generic_tactic"
    subtype, _ = classify_missed_tactic(mv(SKEWER, [], cp_loss=80), None, None)
    assert subtype is None


def test_the_line_never_takes_the_piece_behind():
    # A check that leads elsewhere (the perpetual and mate-by-other-means shape).
    m = mv(SKEWER, ["Kd6", "Re2", "Kd7", "Re1"])
    assert classify_missed_tactic(m, None, None)[0] == "missed_generic_tactic"


def test_the_payoff_may_come_on_the_pieces_second_move():
    # Re1+ Kd6, then a quiet rook move, then Rxe8: still the same skewer.
    m = mv(SKEWER, ["Kd6", "Re2", "Kc7", "Rxe8"])
    assert classify_missed_tactic(m, None, None)[0] == "missed_skewer"


def test_a_payoff_on_the_third_move_is_too_late():
    m = mv(SKEWER, ["Kd6", "Re2", "Kc7", "Re3", "Kb7", "Rxe8"])
    assert classify_missed_tactic(m, None, None)[0] == "missed_generic_tactic"


def test_a_uci_line_is_read_too():
    subtype, _ = classify_missed_tactic(mv(SKEWER, ["e5d6", "e1e8"]), None, None)
    assert subtype == "missed_skewer"


def test_a_line_that_does_not_fit_the_board_names_no_skewer():
    subtype, _ = classify_missed_tactic(mv(SKEWER, ["Qh5", "Rxe8"]), None, None)
    assert subtype == "missed_generic_tactic"
