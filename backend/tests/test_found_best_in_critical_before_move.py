"""found_best_in_critical judges the moment from the board BEFORE the move.

Milestone 1, defect 3 (2026-12-16). `is_critical` is set from the outcome
(an eval swing the move itself made), so "found the best move in a critical
moment" picked its own sample. The moment must now be critical for a reason
visible before the move: the opponent's last move was a blunder, or the
board holds a proved tactic. A threat alone is not enough.

Both cases fail on working-code 56d40873f and pass after the fix.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.move_observation_deriver import derive_observations_for_game  # noqa: E402

START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
# 1.e4 e5 2.Nf3 Qh4?? -- the black queen on h4 hangs to Nxh4.
FREE_QUEEN = "rnb1kbnr/pppp1ppp/8/4p3/4P2q/5N2/PPPP1PPP/RNBQKB1R w KQkq - 1 3"


def _one(row):
    obs = derive_observations_for_game(
        {"move_evaluations": [row], "opponent_move_evaluations": []},
        game_id="g-critical", user_id="u-critical", user_color="white",
    )
    assert len(obs) == 1
    return obs[0]


def test_a_swing_after_the_move_is_not_a_critical_moment():
    # Best move, flagged critical only by the turning-point trigger (the
    # outcome). Nothing on the board before the move made it critical.
    obs = _one({
        "move_number": 1, "move": "e4", "move_uci": "e2e4", "fen_before": START,
        "evaluation": "best", "cp_loss": 0, "best_move_uci": "e2e4",
        "is_critical": True, "critical_reason": "turning_point",
    })
    assert obs["found_best_in_critical"] is False


def test_a_proved_chance_before_the_move_is_a_critical_moment():
    # The board proves a free queen before he moves; he takes it and it is
    # the engine's best. No eval-swing flag is needed for the moment to count.
    obs = _one({
        "move_number": 3, "move": "Nxh4", "move_uci": "f3h4", "fen_before": FREE_QUEEN,
        "evaluation": "best", "cp_loss": 0, "best_move_uci": "f3h4",
        "is_critical": False,
    })
    assert obs["tactic_opportunity"]["free_material"]["eligible"] is True
    assert obs["found_best_in_critical"] is True


def test_a_threat_alone_is_not_a_critical_moment():
    # 1.e4 Nf6 attacks the e4 pawn: a threat, but nothing sharp. White
    # defends with the best move; that is not "the best move in a sharp
    # moment" (a threat stands before 4,434 of 16,071 cohort moves).
    after_e4 = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
    after_nf6 = "rnbqkb1r/pppppppp/5n2/8/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 1 2"
    obs = derive_observations_for_game(
        {"move_evaluations": [{
            "move_number": 2, "move": "Nc3", "move_uci": "b1c3", "fen_before": after_nf6,
            "evaluation": "best", "cp_loss": 0, "best_move_uci": "b1c3",
            "is_critical": True, "critical_reason": "turning_point"}],
         "opponent_move_evaluations": [{
            "move_number": 1, "move": "Nf6", "move_uci": "g8f6", "fen_before": after_e4,
            "evaluation": "good", "cp_loss": 0}]},
        game_id="g-threat", user_id="u-threat", user_color="white",
    )
    assert obs[0]["opponent_previous"]["created_threat"] is True
    assert obs[0]["found_best_in_critical"] is False
