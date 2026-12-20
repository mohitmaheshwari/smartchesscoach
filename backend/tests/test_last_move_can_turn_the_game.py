"""A game lost by its final move has a turning move: that move.

_turning_move needed a later move of his to read the eval from, so a game he
lost with his last move (mated next move, or resigned straight after) had no
turning move at all: 13 of the 86 lost games without one in the local cohort.
Now the last move is read from the position it left. Hand-built rows.
"""
from __future__ import annotations

import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from services import student_evidence as se  # noqa: E402
from services.game_coach_review import compose_story  # noqa: E402


def _game(own_evals_white_pov, cps, color="white"):
    """Both sides; his rows carry eval_before (white POV) and cp_loss."""
    out = []
    for n, (ev, cp) in enumerate(zip(own_evals_white_pov, cps), start=1):
        out.append({"move_number": n, "move": "Qe3", "best_move": "g6", "cp_loss": cp,
                    "eval_before": ev, "is_opponent_move": False,
                    "evaluation": "blunder" if cp >= 300 else "good"})
        out.append({"move_number": n, "move": "Nf6", "cp_loss": 0, "eval_before": ev,
                    "is_opponent_move": True})
    return out


LEVEL_THEN_LAST_MOVE_LOSES = _game([0, 20, 10, 30], [0, 0, 0, 900])


def test_the_final_move_is_the_turning_move():
    d = se.deciding_move(LEVEL_THEN_LAST_MOVE_LOSES, "white")
    assert d is not None and d["move_number"] == 4


def test_turning_move_names_it_in_a_lost_game_only():
    assert se.turning_move(LEVEL_THEN_LAST_MOVE_LOSES, "white", "0-1")["move_number"] == 4
    assert se.turning_move(LEVEL_THEN_LAST_MOVE_LOSES, "white", "1-0") is None


def test_a_small_last_slip_is_not_a_turning_move():
    g = _game([0, 20, 10, 30], [0, 0, 0, 120])      # under DECIDING_CP
    assert se.deciding_move(g, "white") is None


def test_a_last_move_that_leaves_him_not_lost_is_not_a_turning_move():
    g = _game([0, 20, 10, 150], [0, 0, 0, 200])     # 150 - 200 = -50: still level
    assert se.deciding_move(g, "white") is None


def test_black_side_is_read_from_his_side():
    g = _game([0, -20, -10, -30], [0, 0, 0, 900])
    assert se.deciding_move(g, "black")["move_number"] == 4


def test_the_story_says_the_game_turned_at_the_last_move():
    s = compose_story(evals=LEVEL_THEN_LAST_MOVE_LOSES, result_str="0-1", user_color="white",
                      opening_name="", decryption_data=[], termination="checkmate")
    assert "The game turned at move 4" in s["opener"]
    assert "Move 4 decided it" in s["closing"]
    assert s["result_arc"]["decided_at_move"] == 4


def test_the_losses_reader_does_not_index_past_the_last_move():
    """losses() reads the move after the turning move; the last move has none."""
    row = {"game_id": "g", "eval_before": 30, "cp_loss": 900, "move_number": 4}
    rows = [dict(row, eval_before=0, cp_loss=0, move_number=n) for n in (1, 2, 3)] + [row]
    games = [{"game_id": "g", "user_color": "white", "result": "0-1", "termination": "checkmate"}] * se.MIN_LOST
    se.losses(games, {"g": rows})        # must not raise IndexError


def test_the_clock_line_wins_over_decided_it():
    """Dropped to lost once, came back above the line, then lost on time:
    the story must not say both "the clock decided" and "move N decided it"."""
    g = _game([0, 20, 10, -250, -150, -150], [0, 0, 400, 0, 0, 0])
    assert se.turning_move(g, "white", "0-1")["move_number"] == 3
    s = compose_story(evals=g, result_str="0-1", user_color="white",
                      opening_name="", decryption_data=[], termination="timeout")
    assert "The clock decided this game, not the board." in s["closing"]
    assert "decided it" not in s["closing"]
    assert "The game turned" not in s["opener"]
    assert s["result_arc"]["decided_at_move"] is None
