"""The review knows how the game ended, not only who won.

1. The card rebuild (routes/coach.py) read the game with only pgn and colour,
   so the end-of-game words got result "*" and ending "unknown": every game was
   a loss, a won game got the "why you lost" texts, and a time loss was never
   seen. On the local cohort: 182 of 242 won games, 41 of 42 time losses.
2. The story (compose_story) knew the result but not the ending, so a game lost
   on time read like any other loss.
Hand-built rows; no database.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from services.game_coach_review import compose_story  # noqa: E402


def _rows(final_user_eval_white_pov: int, *, blunder_at: int = 10):
    """White's moves only matter here; one real mistake at `blunder_at`."""
    out = []
    for n in range(1, 21):
        cp = 180 if n == blunder_at else 0
        ev = 0 if n < 20 else final_user_eval_white_pov
        out.append({"move_number": n, "move": "Nf3", "best_move": "Nc3", "cp_loss": cp,
                    "eval_before": ev + cp if n == 20 else ev, "is_opponent_move": False,
                    "evaluation": "mistake" if cp else "good", "fen_before": None})
        out.append({"move_number": n, "move": "Nf6", "cp_loss": 0, "eval_before": ev,
                    "is_opponent_move": True})
    return out


def _story(evals, result, termination):
    return compose_story(evals=evals, result_str=result, user_color="white",
                         opening_name="", decryption_data=[], termination=termination)


def test_a_time_loss_says_on_time():
    s = _story(_rows(0), "0-1", "timeout")
    assert "you lost on time as White" in s["opener"]
    assert s["result_arc"]["result_label"] == "you lost on time as White"


def test_a_time_loss_while_level_says_the_clock_decided_it():
    s = _story(_rows(0), "0-1", "timeout")
    assert "The clock decided this game, not the board." in s["closing"]


def test_a_time_loss_while_lost_on_the_board_does_not_blame_the_clock():
    s = _story(_rows(-600), "0-1", "timeout")
    assert "on time" in s["opener"]
    assert "clock decided" not in s["closing"]


def test_a_time_win_while_losing_says_so():
    s = _story(_rows(-600), "1-0", "timeout")
    assert "you won on time as White" in s["opener"]
    assert "You were losing on the board when their clock ran out." in s["closing"]


def test_a_time_win_while_winning_has_no_clock_sentence():
    s = _story(_rows(300), "1-0", "timeout")
    assert "you won on time as White" in s["opener"]
    assert "clock" not in s["closing"]


def test_other_endings_read_as_before():
    for term in ("resignation", "checkmate", "", "unknown"):
        s = _story(_rows(0), "0-1", term)
        assert "you lost as White" in s["opener"], term
        assert "clock" not in s["closing"], term


def test_a_draw_on_time_is_not_called_a_time_loss():
    s = _story(_rows(0), "1/2-1/2", "timeout")
    assert "on time" not in s["opener"] and "clock" not in s["closing"]


def test_the_rebuild_reads_result_and_termination():
    """routes/coach.py: the game read before the background build."""
    src = (BACKEND / "routes" / "coach.py").read_text(encoding="utf8")
    i = src.index("# Start background generation")
    call = src[i:src.index(")", src.index("db.games.find_one", i)) + 1]
    proj = call[call.index("{\"_id\": 0"):]
    assert re.search(r'"result":\s*1', proj), proj
    assert re.search(r'"termination":\s*1', proj), proj


def test_the_story_route_passes_termination():
    src = (BACKEND / "routes" / "games.py").read_text(encoding="utf8")
    i = src.index("story = cards_are_current(analysis) and compose_story(")
    assert "termination=" in src[i:i + 500]
