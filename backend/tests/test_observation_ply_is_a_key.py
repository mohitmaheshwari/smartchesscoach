"""move_observations.ply is a stored KEY: White N -> 2N, Black N -> 2N-1.

Milestone 1, defect 5 (2026-12-16). The numbering is the reverse of PGN order,
and Mohit decided to keep it: readers use it as a key (and to sort one
player's moves in one game), and no reader uses it as a board position. See
docs/move_observations_ply_is_a_key.md for every reader checked.

This test pins the numbering so that a change to it fails here first, before
it silently breaks every saved key.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.move_observation_deriver import derive_observations_for_game  # noqa: E402

AFTER_E4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


def _ply(colour, fen, uci):
    obs = derive_observations_for_game(
        {"move_evaluations": [{"move_number": 1, "move_uci": uci, "fen_before": fen,
                               "evaluation": "good", "cp_loss": 0}],
         "opponent_move_evaluations": []},
        game_id="g-ply", user_id="u-ply", user_color=colour,
    )
    return obs[0]["ply"]


def test_white_move_n_is_stored_as_2n():
    assert _ply("white", START, "e2e4") == 2


def test_black_move_n_is_stored_as_2n_minus_1():
    assert _ply("black", AFTER_E4, "e7e5") == 1
