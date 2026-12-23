"""store_checked_reading: an approved reading is stored word for word only when
today's games still give the same moment and the text still checks out."""
import importlib.util
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import coach_reading as cr  # noqa: E402
from tests.test_coach_reading import pack_games  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "store_checked_reading",
    Path(__file__).resolve().parents[1] / "scripts" / "store_checked_reading.py")
scr = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(scr)


def approved(**over):
    games = pack_games()
    moment = cr.the_moment({"game": 1, "move": 4, "side": "white",
                            "idea": "look at what the knight was doing",
                            "lesson": "habit"}, games)
    out = {"letter": "You play for the attack, and I like that.",
           "connection": "They attack early.",
           "talk": {"say": ["Look at this knight."], "question": "q",
                    "if_good": "In the game, Ng5 let Black take on e4.",
                    "if_not": "b", "takeaway": "t"},
           "moment": moment, "expect_game": 1, "model": "m", "attempts": 1,
           "source": "a trial"}
    out.update(over)
    return out


def test_the_approved_text_passes_and_is_stored_word_for_word():
    games = pack_games()
    given = approved()
    out = scr.gate(given, games)
    assert out["ok"], out
    bundle = {"games": games, "game_ids": ["g1"], "chars": 10}
    reading = scr.reading_from(given, out["teach_first"], bundle)
    assert reading["letter"] == given["letter"]
    assert reading["talk"] == given["talk"]
    assert reading["moment"] == given["moment"]
    assert reading["game_ids"] == ["g1"] and reading["version"] == cr.READING_VERSION
    assert cr.move_item_id(reading["moment"]) == "g1:m4w"


def test_a_game_that_moved_in_the_pack_is_refused():
    out = scr.gate(approved(expect_game=8), pack_games())
    assert not out["ok"] and "game 1 today, not game 8" in out["why"]


def test_a_game_not_in_the_pack_is_refused():
    given = approved()
    given["moment"] = {**given["moment"], "game_id": "gone"}
    assert not scr.gate(given, pack_games())["ok"]


def test_a_different_position_is_refused():
    given = approved()
    given["moment"] = {**given["moment"], "fen_before": "8/8/8/8/8/8/8/K6k w - - 0 1"}
    out = scr.gate(given, pack_games())
    assert not out["ok"] and "fen_before" in out["why"]


def test_a_time_as_a_number_is_refused_even_when_approved():
    out = scr.gate(approved(letter="You spent 114 seconds on one move."), pack_games())
    assert not out["ok"] and out["wrong"]


def test_an_invented_move_is_refused_even_when_approved():
    out = scr.gate(approved(letter="Qh7 would have won at once."), pack_games())
    assert not out["ok"] and out["wrong"]
