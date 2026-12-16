"""`coachable` must read the worker's in-memory label, which is an Enum.

Milestone 1, defect 1 (2026-12-16). The analysis worker hands the deriver its
in-memory rows, where `evaluation` is a stockfish_service.MoveClassification
(str, Enum). str() of it is "MoveClassification.BLUNDER", so the coachable rule
never saw an error label and stored False: 170 of 190 cohort error rows (for
example G-S01-26 move 18, Rxd8+ skipped for a 703 cp blunder). Mongo stores the
enum's value, so a re-run from stored data gave True and hid the bug. The same
label printed into takeaways as "MoveClassification.MISTAKE-ed".

Both tests fail on working-code 56d40873f and pass after the fix.
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.move_observation_deriver import derive_observations_for_game  # noqa: E402
from services.tactic_opportunity import opportunities  # noqa: E402
from stockfish_service import MoveClassification  # noqa: E402

# 1.e4 e5 2.Nf3 Qh4?? -- the queen on h4 hangs to Nxh4.
FREE_QUEEN = "rnb1kbnr/pppp1ppp/8/4p3/4P2q/5N2/PPPP1PPP/RNBQKB1R w KQkq - 1 3"


def test_the_rule_reads_an_enum_label():
    got = opportunities(FREE_QUEEN, "a2a3", engine={
        "best_move_uci": "f3h4", "evaluation": MoveClassification.BLUNDER, "cp_loss": 850})
    assert got["free_material"]["fires"] is True
    assert got["free_material"]["coachable"] is True


def test_a_worker_row_skipping_a_free_queen_is_coachable():
    # The row exactly as the worker passes it: the label is the Enum member.
    obs = derive_observations_for_game(
        {"move_evaluations": [{
            "move_number": 3, "move": "a3", "move_uci": "a2a3", "fen_before": FREE_QUEEN,
            "evaluation": MoveClassification.BLUNDER, "cp_loss": 850,
            "best_move_uci": "f3h4"}],
         "opponent_move_evaluations": []},
        game_id="g-enum", user_id="u-enum", user_color="white",
    )
    assert obs[0]["tactic_opportunity"]["free_material"]["coachable"] is True
    assert obs[0]["execution_quality"] == "blunder"
    assert "MoveClassification" not in (obs[0]["coaching_takeaway"] or "")
