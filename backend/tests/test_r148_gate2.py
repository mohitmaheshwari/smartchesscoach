"""R148 gate run 2: the four fixes, each with a test that fails on 8951ae258.

Positions are hand-built in the same shapes as the gate's findings; no
student game lines or ids are used.
"""
import sys
from pathlib import Path

import chess

HERE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(HERE))

from services.verified_puzzle_feedback import build_verified_puzzle_feedback  # noqa: E402


# ---------------------------------------------------------------- item 1 --
# The gate's shape: the best move is Rxf6 from h6. The stored discovery is a
# later move -- the h7 pawn leaves and the h1 rook checks the h8 king -- and a
# discovered check keeps the king's square as `checked_square`.
LATER_CHECK_FEN = "7k/7P/5n1R/8/8/8/8/6KR w - - 0 1"
LATER_CHECK_FACT = {
    "slider_piece": "rook",
    "slider_square": "h1",
    "vacated_square": "h7",
    "target_piece": "king",
    "checked_square": "h8",
    "checkmate": False,
    "discovery_ply_in_line": 2,
    "discovery_is_immediate": False,
}

# A discovery that really is on the best move: Ng5 leaves e4 and the e1 rook
# now hits the queen on e7.
NOW_FEN = "6k1/4q3/8/8/4N3/8/8/4R1K1 w - - 0 1"
NOW_FACT = {
    "slider_piece": "rook",
    "slider_square": "e1",
    "vacated_square": "e4",
    "target_piece": "queen",
    "target_square": "e7",
    "discovery_ply_in_line": 0,
    "discovery_is_immediate": True,
}

# A discovered check on the best move itself: Nc3 leaves e4, the e1 rook
# checks the e8 king.
NOW_CHECK_FEN = "4k3/8/8/8/4N3/8/8/4R1K1 w - - 0 1"
NOW_CHECK_FACT = {
    "slider_piece": "rook",
    "slider_square": "e1",
    "vacated_square": "e4",
    "target_piece": "king",
    "checked_square": "e8",
    "discovery_ply_in_line": 0,
    "discovery_is_immediate": True,
}


def _discovery_puzzle(fen, best_uci, fact):
    return {
        "fen": fen,
        "best_move_uci": best_uci,
        "source": "your_game",
        "verified_admission": {
            "status": "specific",
            "concept_id": "tactic.discovered_attack",
            "verifier_facts": [fact],
        },
    }


def test_a_later_discovery_is_not_said_on_the_first_move():
    puzzle = _discovery_puzzle(LATER_CHECK_FEN, "h6f6", LATER_CHECK_FACT)
    for correct, played in ((False, "h6h5"), (True, "h6f6")):
        out = build_verified_puzzle_feedback(puzzle, played, correct=correct)
        assert "None" not in out["feedback"]
        assert "clears h7" not in out["why"]
        assert "uncovering" not in out["why"]
        # What is said instead is true on the board.
        assert out["why"] == "Rxf6 takes the knight on f6."


def test_the_gate_board_really_has_no_discovery_after_rxf6():
    board = chess.Board(LATER_CHECK_FEN)
    board.push_uci("h6f6")
    assert chess.H1 not in board.attackers(chess.WHITE, chess.H8)


def test_a_discovery_on_the_best_move_is_still_named():
    out = build_verified_puzzle_feedback(
        _discovery_puzzle(NOW_FEN, "e4g5", NOW_FACT), "e4g5", correct=True)
    assert out["why"] == (
        "Ng5 clears e4, uncovering the rook on e1 against the queen on e7.")


def test_a_discovered_check_names_the_kings_square():
    out = build_verified_puzzle_feedback(
        _discovery_puzzle(NOW_CHECK_FEN, "e4c3", NOW_CHECK_FACT),
        "e4c3", correct=True)
    assert out["why"] == (
        "Nc3+ clears e4, uncovering the rook on e1 against the king on e8.")


def test_a_fact_whose_squares_do_not_match_the_board_is_not_said():
    wrong = dict(NOW_FACT, slider_square="a1")
    out = build_verified_puzzle_feedback(
        _discovery_puzzle(NOW_FEN, "e4g5", wrong), "e4g5", correct=True)
    assert "uncovering" not in out["why"]
    assert "None" not in out["feedback"]
