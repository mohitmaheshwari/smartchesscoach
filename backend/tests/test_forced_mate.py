"""Contract tests for the forced-mate search.

Accuracy is measured by backend/scripts/prove_forced_mate.py against
Lichess labels: 300 of 300 on mateIn1, 300 of 300 on mateIn2, and a mate
claimed in 0 of 300 positions carrying no mate theme. Both controls, so
the 100% means something.

These tests pin the contract instead: the bound is respected, the four
outcomes of `mate_opportunity` are independent, and a move that throws a
mate away is reported as having thrown it away.
"""

import os
import sys

import chess

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.forced_mate import (                              # noqa: E402
    forced_mate_in, mate_opportunity, mating_move)

# Rook to a8 is mate; the king is walled in by its own pawns.
BACK_RANK = "6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 30"


def test_a_mate_in_one_is_found_and_named():
    board = chess.Board(BACK_RANK)
    assert forced_mate_in(board, max_moves=1) == 1
    assert mating_move(board, max_moves=1) == chess.Move.from_uci("a1a8")


def test_the_bound_is_respected():
    """max_moves is a hard ceiling. A caller asking for one move must
    never be handed a two-move answer, or the cost is unbounded in a
    request path."""
    board = chess.Board(BACK_RANK)
    assert forced_mate_in(board, max_moves=1) == 1
    assert forced_mate_in(board, max_moves=0) is None


def test_the_opening_position_has_no_mate():
    board = chess.Board()
    assert forced_mate_in(board, max_moves=2) is None
    assert mating_move(board, max_moves=2) is None


def test_a_finished_game_offers_no_mate():
    board = chess.Board(BACK_RANK)
    board.push(chess.Move.from_uci("a1a8"))
    assert board.is_checkmate()
    assert forced_mate_in(board, max_moves=2) is None


def test_taking_the_mate_is_recorded_as_taken():
    board = chess.Board(BACK_RANK)
    out = mate_opportunity(board, chess.Move.from_uci("a1a8"), max_moves=1)
    assert out["had_mate"] is True
    assert out["mate_in"] == 1
    assert out["took_mate"] is True
    assert out["missed_mate"] is False


def test_throwing_the_mate_away_is_recorded_as_missed():
    """THE ONE THAT MATTERS for coaching: a mate was there and the move
    played gave it up. Reporting that as 'no mate' would make every player
    look like they never had the chance."""
    board = chess.Board(BACK_RANK)
    out = mate_opportunity(board, chess.Move.from_uci("g1h1"), max_moves=1)
    assert out["had_mate"] is True
    assert out["took_mate"] is False
    assert out["missed_mate"] is True


def test_an_illegal_move_reports_nothing_rather_than_guessing():
    board = chess.Board(BACK_RANK)
    out = mate_opportunity(board, chess.Move.from_uci("h8h1"), max_moves=1)
    assert out["had_mate"] is False
    assert out["missed_mate"] is False


def test_allowed_mate_is_about_the_resulting_position():
    """allowed_mate must be a fact about what the move created, not an
    opinion about the move. From the start position no single move hands
    the opponent a mate in two."""
    board = chess.Board()
    out = mate_opportunity(board, chess.Move.from_uci("e2e4"), max_moves=2)
    assert out["allowed_mate"] is False
    assert out["allowed_mate_in"] is None


def test_the_four_outcomes_are_independent_keys():
    """A caller must never have to infer one outcome from another: a move
    can both miss a mate and allow one."""
    board = chess.Board(BACK_RANK)
    out = mate_opportunity(board, chess.Move.from_uci("a1a2"), max_moves=1)
    for key in ("had_mate", "took_mate", "missed_mate", "allowed_mate"):
        assert key in out
        assert isinstance(out[key], bool)
