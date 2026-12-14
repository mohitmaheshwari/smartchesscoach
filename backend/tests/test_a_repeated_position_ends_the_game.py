"""A position repeated five times ends the game.

The tester played Rh7+ Kg8 Rg7+ Kh8 five times over and Play with Coach
carried on (report_2026-12-14, item e). Two separate faults:

  1. the board the route asks is rebuilt from one FEN and then pushed once,
     and python-chess answers every repetition question from the move stack,
     so `is_fivefold_repetition()` could not have returned True whatever
     happened on the board;
  2. apply_game_over_to_update stamped a termination_reason for a fivefold
     repetition and for seventy-five moves, but only set status/result for
     mate, stalemate and insufficient material -- so even a detected
     repetition left the game active.

Threefold and the fifty-move rule are a player's to claim and this product
gives a student no way to claim one, so they are deliberately NOT ended.
"""
import sys
from pathlib import Path

import chess

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

from routes.coach_play import apply_game_over_to_update  # noqa: E402
from services.coach_game_board import (  # noqa: E402
    board_with_history,
    drawn_without_a_claim,
    starting_fen_of,
)

# The shape the tester repeated: a rook checking from a file the enemy king
# cannot reach, the king stepping between two squares, nobody getting closer.
SHUFFLE = ["Rb8+", "Kh7", "Rb7+", "Kh8"]
SHUFFLE_START = "7k/1R6/8/8/8/8/8/6K1 w - - 0 1"


def _session(moves, starting_fen=SHUFFLE_START):
    return {
        "starting_fen": starting_fen,
        "move_history": [{"move": san, "by": "player"} for san in moves],
    }


def test_the_board_the_route_builds_cannot_see_a_repetition():
    """Why the check had to move off that board. The fault, kept on file."""
    played = SHUFFLE * 4
    full = chess.Board(SHUFFLE_START)
    for san in played:
        full.push_san(san)
    assert full.is_fivefold_repetition(), "the sequence really does repeat five times"

    # What the route does: one FEN, one push.
    one_push = chess.Board(full.fen())
    assert not one_push.is_fivefold_repetition()
    assert not one_push.is_repetition(2), "a bare FEN remembers nothing"


def test_the_shuffle_is_not_a_draw_before_the_fifth_time():
    """Three cycles is four sightings: the position before the first cycle
    counts as one, so the fifth lands at the end of the fourth cycle."""
    for cycles in (1, 2, 3):
        board = board_with_history(_session(SHUFFLE * cycles))
        assert board is not None
        assert drawn_without_a_claim(board) is None, f"ended after {cycles} cycles"


def test_the_fifth_sighting_is_a_draw_nobody_has_to_claim():
    board = board_with_history(_session(SHUFFLE * 4))
    assert board.is_repetition(5), "the position really has come round five times"
    assert drawn_without_a_claim(board) == "fivefold_repetition"


def test_a_threefold_repetition_is_left_to_be_claimed():
    """Not a bug: the student has no way to claim one, so it is not ended."""
    board = board_with_history(_session(SHUFFLE * 2))
    assert board.is_repetition(3), "it really is a threefold"
    assert drawn_without_a_claim(board) is None


def test_the_session_update_completes_the_game_as_a_draw():
    session = _session(SHUFFLE * 4)
    board = chess.Board(board_with_history(session).fen())   # as the route has it
    update = apply_game_over_to_update(board, {}, session)
    assert update.get("status") == "completed", update
    assert update.get("result") == "draw", update
    assert update.get("termination_reason") == "fivefold_repetition", update


def test_a_game_still_running_is_not_completed():
    session = _session(SHUFFLE * 1)
    board = chess.Board(board_with_history(session).fen())
    assert apply_game_over_to_update(board, {}, session) == {}


def test_a_mate_is_still_a_mate():
    board = chess.Board("rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3")
    assert board.is_checkmate()
    update = apply_game_over_to_update(board, {"_user_is_mated": True}, None)
    assert update["status"] == "completed"
    assert update["result"] == "loss"
    assert update["termination_reason"] == "checkmate"


def test_a_game_from_a_set_position_counts_from_that_position():
    session = _session(SHUFFLE, starting_fen=SHUFFLE_START)
    assert starting_fen_of(session) == SHUFFLE_START
    assert starting_fen_of({"fen_history": ["8/8/8/8/8/8/8/K6k w - - 0 1"]}) == (
        "8/8/8/8/8/8/8/K6k w - - 0 1"
    )
    assert starting_fen_of({}) == chess.STARTING_FEN


def test_moves_that_cannot_be_replayed_change_nothing():
    assert board_with_history({"move_history": [{"move": "Qz9"}]}) is None
    assert drawn_without_a_claim(None) is None
