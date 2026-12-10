"""Progress 2: the coach's story of one student (services/progress_two.py).

Guards the four ways this page could lie: showing a board we cannot stand
behind, saying something no reader proved, drawing an empty story, and letting
an example read as the student's own games.
"""
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

import chess

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from routes.page_two import PAGE_TWO_SURFACES  # noqa: E402
from services import progress_two as p2  # noqa: E402

DAY = datetime(2026, 12, 3, 9, 0, tzinfo=timezone.utc)
GAME = {"game_id": "g1", "user_color": "white", "played_at_utc": DAY, "platform": "lichess"}
# After 1.e4 e5, White to play.
FEN = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
ROW = {"game_id": "g1", "ply": 3, "move_number": 2, "color": "white", "fen_before": FEN,
       "move_uci": "g1f3", "missed_pattern": "piece_safety", "subtype": "simple_hang",
       "severity": "critical", "cp_loss": 300}
WORKING = {"status": "ready", "title": "Keeping your pieces safe",
           "what_to_do": "ask whether they can take it",
           "why": "In your last 20 games, you put a piece where it could be taken 9 times."}
CAUSE = {"losses": {"window": 40, "lost": 18,
                    "cause": {"topic": "piece_safety", "in_games": 11,
                              "what": "he left a piece where it could be taken.",
                              "detail": "In one of his games, his rook on g8 could be taken."}}}


# -- a board we can stand behind, or none ----------------------------------
def test_the_move_is_named_off_the_board_not_from_the_row():
    """`move_san` is in the row, and is not used: the SAN is read off the
    position, so a wrong one stored in 2026 cannot reach a student."""
    one = p2.moment({**ROW, "move_san": "Qh5??"}, None, GAME, "m1")
    assert one["played"]["san"] == "Nf3"
    assert one["fen"] == FEN


def test_a_move_the_board_refuses_is_not_shown():
    assert p2.moment({**ROW, "move_uci": "g1g8"}, None, GAME, "m1") is None
    assert p2.moment({**ROW, "move_uci": "zzzz"}, None, GAME, "m1") is None
    assert p2.moment({**ROW, "fen_before": "not a fen"}, None, GAME, "m1") is None
    assert p2.moment({**ROW, "fen_before": None}, None, GAME, "m1") is None


def test_the_board_is_turned_the_way_the_student_saw_it():
    assert p2.moment(ROW, None, GAME, "m1")["orientation"] == "white"
    black = p2.moment({**ROW, "color": "black"}, None, {**GAME, "user_color": "black"}, "m1")
    assert black["orientation"] == "black"


def test_the_moment_links_to_that_game_at_that_move():
    assert p2.moment(ROW, None, GAME, "m1")["href"] == "/game/g1?move=2"
    assert p2.moment(ROW, None, GAME, "m1")["words"] == "your game on 3 December"


# After 1.e4 e5 2.Nf3 Nc6, White to play. 3.Nxe5 leaves the knight there for
# nothing; 3.Bc4 leaves it safe.
OPEN = "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3"


def test_the_loose_piece_is_named_only_when_the_board_shows_it_loose():
    """A stored piece_safety label says a piece was loose somewhere. Which
    piece is read off the position after the move, not guessed from the row."""
    row = {**ROW, "fen_before": OPEN, "move_uci": "f3e5"}
    assert p2.moment(row, None, GAME, "m1")["note"] == "Your knight on e5 could be taken here."


def test_a_safe_move_is_never_called_loose_even_on_a_piece_safety_row():
    row = {**ROW, "fen_before": OPEN, "move_uci": "f1c4"}
    note = p2.moment(row, None, GAME, "m1")["note"]
    assert "could be taken" not in note
    assert note == "This is a move I would like you to look at again."


def test_a_note_may_quote_a_stored_fact_by_name():
    """The only two fields a note quotes are the ones progress_student counts
    for this page's numbers, and each says what it says and nothing more."""
    free = {**ROW, "fen_before": OPEN, "move_uci": "f1c4", "missed_free_piece": True}
    assert p2.moment(free, None, GAME, "m1")["note"] == (
        "There was a piece here you could have taken for nothing.")
    threat = {**ROW, "fen_before": OPEN, "move_uci": "f1c4", "ignored_opponent_threat": True}
    assert p2.moment(threat, None, GAME, "m1")["note"] == (
        "They had just threatened something, and this move let it happen.")


def test_a_piece_is_only_said_to_be_taken_when_the_board_shows_it():
    """`taken_piece` needs the next position to prove it. Without one the note
    never claims the piece was taken."""
    assert "and it was" not in p2.moment(ROW, None, GAME, "m1")["note"]


# -- one moment per game, worst first --------------------------------------
def test_one_moment_per_game_newest_game_first():
    games = [GAME, {**GAME, "game_id": "g0", "played_at_utc": datetime(2026, 12, 1, tzinfo=timezone.utc)}]
    rows = [ROW, {**ROW, "ply": 5, "move_number": 3},
            {**ROW, "game_id": "g0", "ply": 7, "move_number": 4}]
    out = p2.moments_from(games, rows)
    assert [m["id"] for m in out] == ["m1", "m2"]
    assert [m["href"] for m in out] == ["/game/g1?move=2", "/game/g0?move=4"]


def test_the_worst_move_of_a_game_is_the_one_shown():
    rows = [{**ROW, "ply": 3, "move_number": 2, "severity": "minor", "cp_loss": 60},
            {**ROW, "ply": 5, "move_number": 3, "severity": "critical", "cp_loss": 400}]
    assert p2.moments_from([GAME], rows)[0]["href"] == "/game/g1?move=3"


def test_a_move_that_went_right_is_not_a_moment():
    assert p2.moments_from([GAME], [{**ROW, "missed_pattern": None}]) == []


# -- the story -------------------------------------------------------------
def test_no_moment_means_no_story():
    assert p2.compose({"working_on": WORKING}, CAUSE, []) is None


def test_nothing_proved_means_no_story_however_many_boards():
    assert p2.compose({}, {}, p2.moments_from([GAME], [ROW])) is None


def test_the_story_says_why_he_loses_and_what_we_are_working_on():
    story = p2.compose({"working_on": WORKING, "games": {"read": 40},
                        "strengths": [{"text": "You punish a loose piece when you see one."}]},
                       CAUSE, p2.moments_from([GAME], [ROW]))
    whole = json.dumps(story)
    assert "a piece was sitting where it could be taken" in whole
    assert "That was 11 of them" in whole
    assert "keeping your pieces safe" in whole           # the objective, in a sentence
    assert "9 times" in whole                            # a plain count is allowed
    assert story["sample"] is False


def test_the_story_asks_about_the_move_it_showed_and_stops_there():
    story = p2.compose({"working_on": WORKING}, CAUSE, p2.moments_from([GAME], [ROW]))
    assert "Nf3" in story["ask"]["question"]
    assert story["ask"]["question"].count("?") == 1       # one question, not three
    assert story["next"]["href"] == "/game/g1?move=2"
    assert "ask whether they can take it" in story["next"]["text"]


def test_the_shown_moment_is_pointed_at_from_the_words():
    story = p2.compose({"working_on": WORKING}, CAUSE, p2.moments_from([GAME], [ROW]))
    taps = [piece for para in story["said"] for piece in para if isinstance(piece, dict)]
    assert [t["moment"] for t in taps] == [story["show"]]
    assert story["show"] in story["moments"]


def test_the_coach_never_says_counted_or_measured():
    """The brief's words: no "counted", "measured", "sample" or centipawns in
    the coach's voice."""
    story = p2.compose({"working_on": WORKING, "games": {"read": 40},
                        "strengths": [{"text": "You punish a loose piece."}]},
                       CAUSE, p2.moments_from([GAME], [ROW]))
    spoken = " ".join(
        [piece for para in story["said"] for piece in para if isinstance(piece, str)]
        + [piece["words"] for para in story["said"] for piece in para if isinstance(piece, dict)]
        + [story["ask"]["question"], story["ask"]["placeholder"], story["next"]["text"]]
    ).lower()
    for word in ("counted", "measured", "opportunity rate", "centipawn", "sample", "cp loss"):
        assert word not in spoken


# -- the example -----------------------------------------------------------
def test_the_example_says_whose_games_it_is():
    story = p2.sample_story()
    assert story["sample"] is True
    assert "stranger" in story["label"]


def test_every_board_in_the_example_is_a_real_position():
    for one in p2.sample_story()["moments"].values():
        board = chess.Board(one["fen"])                  # raises if it is not legal
        assert board.is_valid()
        assert one["note"]


def test_the_example_is_not_asked_about_the_student_s_own_game():
    story = p2.sample_story()
    assert all(one["href"] is None for one in story["moments"].values())


# -- the gate --------------------------------------------------------------
def test_the_page_is_behind_the_one_gate():
    assert "progress_2" in PAGE_TWO_SURFACES
