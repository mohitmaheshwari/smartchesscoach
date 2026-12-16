"""A recapture that only evens a trade is not a free piece.

Milestone 1, defect 2 (2026-12-16). The free-piece prover sees one position.
After 4.Bxc6, the bishop on c6 looks free to Black, but bxc6 only pays back
the knight White just took. Counting it made "finds free pieces" a strength
for students who were simply taking back.

The first test fails on working-code 56d40873f (no `previous` argument, and
the deriver row counts the recapture) and passes after the fix. The second
guards the other side: a recapture that wins MORE than was lost stays
(Qxg7 Bxg7).
"""
import os
import sys

import chess

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.move_observation_deriver import derive_observations_for_game  # noqa: E402
from services.tactic_opportunity import opportunities  # noqa: E402


def _before_and_after(sans):
    board = chess.Board()
    for san in sans[:-1]:
        board.push_san(san)
    fen_before = board.fen()
    move = board.push_san(sans[-1])
    return fen_before, move.uci(), board.fen()


def test_taking_back_after_a_fair_trade_is_not_free_material():
    # 1.e4 e5 2.Nf3 Nc6 3.Bb5 a6 4.Bxc6: Black to move.
    prev_fen, prev_uci, fen = _before_and_after(
        ["e4", "e5", "Nf3", "Nc6", "Bb5", "a6", "Bxc6"])
    # Through the deriver, as stored: Black (the student) answers bxc6.
    obs = derive_observations_for_game(
        {"move_evaluations": [{
            "move_number": 4, "move": "bxc6", "move_uci": "b7c6", "fen_before": fen,
            "evaluation": "good", "cp_loss": 10, "best_move_uci": "d7c6"}],
         "opponent_move_evaluations": [{
            "move_number": 4, "move": "Bxc6", "move_uci": prev_uci,
            "fen_before": prev_fen, "evaluation": "good", "cp_loss": 20}]},
        game_id="g-trade", user_id="u-trade", user_color="black",
    )
    fm = obs[0]["tactic_opportunity"]["free_material"]
    assert "b7c6" not in fm["chances"] and "d7c6" not in fm["chances"]
    assert fm["eligible"] is False


def test_a_recapture_that_wins_more_than_was_lost_stays_free():
    # 1.d4 e5 2.Qd3 exd4 3.Qxd4 Nc6 4.Qxg7: the queen took a pawn; Bxg7
    # wins the queen for it.
    prev_fen, prev_uci, fen = _before_and_after(
        ["d4", "e5", "Qd3", "exd4", "Qxd4", "Nc6", "Qxg7"])
    got = opportunities(fen, "f8g7",
                        previous={"fen_before": prev_fen, "move_uci": prev_uci})
    assert "f8g7" in got["free_material"]["chances"]


def test_a_previous_move_that_does_not_lead_here_filters_nothing():
    prev_fen, prev_uci, fen = _before_and_after(
        ["e4", "e5", "Nf3", "Nc6", "Bb5", "a6", "Bxc6"])
    plain = opportunities(fen, "b7c6")
    wrong = opportunities(fen, "b7c6",
                          previous={"fen_before": chess.STARTING_FEN, "move_uci": "e2e4"})
    assert wrong["free_material"]["chances"] == plain["free_material"]["chances"]
