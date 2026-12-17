"""A game with the coach is practice with help, never "a real game"
(Milestone 1, Step 3): independent use is the student's next rated games."""
import os
import sys
from datetime import date

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import daily_plan as dp
from services import home_three

TRAP = {"id": "trap:fried", "kind": "trap", "practice_url": "/play-with-coach?trap=fried"}
FILE = {"plan": {"steps": [{"key": "habit:gap:piece_safety:x", "title": "Keep pieces safe", "this_week": True,
                            "work": {"play": [{"ref": "g1:12", "fen": "8/8/8/8/8/8/8/K6k w - - 0 1",
                                               "user_color": "white", "source_game_id": "g1"}]}}]}}


def _coach_game_rows():
    return [dp.pick_play({}, None), dp.pick_play({}, TRAP), dp.FIRST_GAME,
            dp.pick_fix(FILE, {}), home_three._step_play(FILE, None)]


def test_no_coach_game_row_calls_itself_a_real_game():
    for row in _coach_game_rows():
        words = f"{row.get('title', '')} {row.get('text', '')}".lower()
        assert "real game" not in words, row
        assert "against your coach" not in words, row


def test_the_coach_game_says_practice_and_points_at_the_next_rated_games():
    row = dp.pick_play({}, None)
    assert row["title"] == dp.APPLY_TITLE == "A practice game with your coach."
    assert "next rated games" in row["text"]
    assert "next rated games" in home_three._step_play(FILE, None)["text"]
    assert dp.pick_play({}, TRAP)["title"].startswith("Practise")
