"""responded_to_threat / ignored_opponent_threat say whether the threat is gone.

Milestone 1, defect 8 (2026-12-16). The pair graded the MOVE (_is_good_enough),
not the threat. 1C's example, G-S01-26: after 1.e4 e5 2.Nf3 Nf6 the e4 pawn
is attacked; 3.Nc3 defends it, but the move is graded an inaccuracy (33), so
it was stored "ignored". The reverse also happened: a move graded fine that
leaves the threat standing was stored "responded"; now it is neither
(threat still there, move fine: the player chose something better).

The main tests fail on working-code 56d40873f and pass after the fix.

Since v29 the call also needs the engine facts the analysis worker stores
(services/threat_check.py; tests/test_threat_call_rules.py). These tests are
about the board half, so each row carries facts that make the threat real and
an answer near the best move.
"""
import os
import sys

import chess

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.move_observation_deriver import derive_observations_for_game  # noqa: E402


def _fen_after(sans):
    board = chess.Board()
    for san in sans:
        board.push_san(san)
    return board.fen()


# A real threat (ignoring it costs 1.7 pawns) with an answer at the best move.
# `answers` lists the moves that leave every attacked man safe in these positions.
REAL = {"v": 1, "depth": 14, "in_check": False, "plain_check": False,
        "best_cp": 30, "answer_cp": 30, "other_cp": -140, "pass_cp": -140,
        "answers": ["b1c3", "d2d3", "e4d5"]}


def _obs(user_san, user_uci, evaluation, cp_loss,
         opening=("e4", "e5", "Nf3"), opp=("Nf6", "g8f6"), number=3):
    before_opp = _fen_after(opening)
    fen = _fen_after(list(opening) + [opp[0]])
    rows = derive_observations_for_game(
        {"move_evaluations": [{
            "move_number": number, "move": user_san, "move_uci": user_uci, "fen_before": fen,
            "evaluation": evaluation, "cp_loss": cp_loss, "threat_check": REAL}],
         "opponent_move_evaluations": [{
            "move_number": number - 1, "move": opp[0], "move_uci": opp[1],
            "fen_before": before_opp, "evaluation": "good", "cp_loss": 0}]},
        game_id="g-threat", user_id="u-threat", user_color="white",
    )
    return rows[0]


def test_defending_the_pawn_is_responding_even_if_the_move_is_graded_down():
    obs = _obs("Nc3", "b1c3", "inaccuracy", 33)
    assert obs["opponent_previous"]["created_threat"] is True
    assert obs["responded_to_threat"] is True
    assert obs["ignored_opponent_threat"] is False


def test_leaving_the_pawn_hanging_with_a_weak_move_is_ignoring():
    obs = _obs("a3", "a2a3", "inaccuracy", 60)
    assert obs["opponent_previous"]["created_threat"] is True
    assert obs["responded_to_threat"] is False
    assert obs["ignored_opponent_threat"] is True


def test_leaving_the_threat_with_a_fine_move_is_neither():
    # Three-way rule (16 Dec): the threat stands but the move was good enough,
    # so the player chose something better. Before the fix the move's grade
    # alone made this "responded".
    obs = _obs("a3", "a2a3", "good", 20)
    assert obs["opponent_previous"]["created_threat"] is True
    assert obs["responded_to_threat"] is False
    assert obs["ignored_opponent_threat"] is False


def test_taking_the_threatening_piece_meets_the_threat():
    # 1.e4 d5 attacks the loose e4 pawn; 2.exd5 takes the attacker.
    obs = _obs("exd5", "e4d5", "best", 0, opening=("e4",), opp=("d5", "d7d5"), number=2)
    assert obs["opponent_previous"]["created_threat"] is True
    assert obs["responded_to_threat"] is True
