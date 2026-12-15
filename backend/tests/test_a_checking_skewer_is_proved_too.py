"""A skewer that gives check is proved, not refused.

R134 made a skewer provable: the line is played out with python-chess and the
piece behind has to really fall. The proof flipped the board to the attacker
first, because legal_exchange_gain refuses a side that is not to move. For a
CHECKING skewer that flip is fatal -- the side being skewered is in check, so
flipping leaves its king capturable, _with_side_to_move refuses, and the
prover says "no skewer". The strongest kind of skewer, a king forced to step
aside, was the one kind that could never be named (Game Review, 2026-12-15).

A checking skewer needs no flip and no plain-capture comparison: the king is
already in check and must answer. All that is left to prove is that the piece
behind still falls.

Every position here is checked with is_valid() and every claim counted by
playing the line, never by eye.

Run:
    python -m pytest tests/test_a_checking_skewer_is_proved_too.py -q
"""
import os
import sys

import chess
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from mistake_classifier import (  # noqa: E402
    _skewer_worth_naming,
    _with_side_to_move,
    detect_walked_into_skewer,
    find_skewers,
)

# White's rook on a1 checks the king on a5 down the a-file, with the rook on
# a8 behind it. Black is to move and in check.
WON = "r7/8/8/k7/8/8/7K/R7 b - - 0 1"

# The same shape with a pawn behind instead of a rook. Kb6 defends it, so
# nothing is won.
NOTHING = "8/p7/8/k7/8/8/7K/R7 b - - 0 1"


def _prove(fen, attacker=chess.WHITE):
    board = chess.Board(fen)
    assert board.is_valid(), "a control position has to be legal"
    found = find_skewers(board, attacker)
    return board, found, _skewer_worth_naming(board, found, attacker,
                                              not attacker)


def test_both_controls_are_legal_checking_positions():
    """The premise of every test below, stated once."""
    for fen in (WON, NOTHING):
        board = chess.Board(fen)
        assert board.is_valid(), fen
        assert board.turn == chess.BLACK
        assert board.is_check(), "the skewer is already on the board"


def test_the_flip_still_refuses_a_checked_board():
    """The helper is not what changed -- it is still right to refuse.

    Every other question the prover asks needs a board the attacker could
    really move on. This pins that behaviour so the fix cannot be mistaken
    for a change to the flip.
    """
    board = chess.Board(WON)
    assert _with_side_to_move(board, chess.WHITE) is None


def test_a_checking_skewer_that_wins_the_rook_is_named():
    board, found, proved = _prove(WON)
    assert found, "find_skewers sees the shape"
    assert proved is not None, "and the prover now proves it"
    assert proved["wins_centipawns"] == 500, "the rook on a8"

    # Counted again here, independently of the prover: after EVERY legal
    # answer Black has, the rook on a8 is still there and still winnable.
    behind = chess.parse_square(proved["behind_piece"]["square"])
    assert behind == chess.A8
    for reply in board.legal_moves:
        answered = board.copy()
        answered.push(reply)
        assert answered.piece_at(behind) is not None
        from services.caption_facts import legal_exchange_gain
        assert legal_exchange_gain(answered, behind, chess.WHITE) == 500


def test_a_checking_skewer_that_wins_nothing_stays_quiet():
    board, found, proved = _prove(NOTHING)
    assert found, "the shape is there"
    assert proved is None, "but Kb6 defends the pawn, so there is nothing to win"

    # The reason, counted: one of Black's answers saves the pawn.
    from services.caption_facts import legal_exchange_gain
    saved = []
    for reply in board.legal_moves:
        answered = board.copy()
        san = board.san(reply)
        answered.push(reply)
        if legal_exchange_gain(answered, chess.A7, chess.WHITE) <= 0:
            saved.append(san)
    assert saved, "at least one answer has to save it, or the test proves nothing"
    assert "Kb6" in saved


def test_the_bishop_on_h7_is_still_not_a_skewer():
    """R134's own case, kept passing: a shape is not a skewer.

    The tester played Bxh7 and the end screen said "Opponent can now skewer
    your bishop". The answer was simply Rxh7; the pawn five squares behind was
    worth nothing. The checking branch must not reopen that door.
    """
    before = chess.Board(
        "r1bqkbnr/pp1p2pp/4pp2/4P3/1p1P4/3B1N2/PPP2PPP/R1BQK2R w - - 0 20")
    after = before.copy()
    after.push(before.parse_san("Bxh7"))
    assert not after.is_check(), "this one is not a check, so the old path runs"
    assert detect_walked_into_skewer(before, after, chess.WHITE) is None


def test_a_check_that_is_not_the_front_piece_is_not_this_case():
    """The branch only fires for the checked king itself.

    A position can be a check AND carry an unrelated skewer shape. The front
    piece then is not the king, nothing forces it to move, and the ordinary
    proof has to run instead of this shortcut.
    """
    board = chess.Board(WON)
    found = find_skewers(board, chess.WHITE)
    assert found
    king_sq = board.king(board.turn)
    for skewer in found:
        front = chess.parse_square(skewer["front_piece"]["square"])
        assert front == king_sq, (
            "this control's front piece IS the king; a front piece that is not "
            "the king takes the other path")


# ─── THROUGH THE TWO REAL CALLERS ────────────────────────────────
#
# R136 routes services/move_critique._skewer_that_wins through this same
# prover, from both frames. Which frame a caller is in decides whether the
# checking branch may fire at all, so both are pinned here.

# White to move. Rb1-a1 gives check down the a-file and skewers the king on
# a5 to the rook on a8 behind it; Rb2 is a quiet alternative that wins nothing.
MISSED_BEFORE = "r7/8/8/k7/8/8/7K/1R6 w - - 0 1"

# The tester's Bxh7 again, this time through move_critique: rook h8, bishop
# h7 in front, pawn h2 far behind. A walked-into frame.
WALKED_BEFORE = (
    "r1bqkbnr/pp1p2pp/4pp2/4P3/1p1P4/3B1N2/PPP2PPP/R1BQK2R w - - 0 20")


def test_the_critique_names_a_checking_skewer_the_student_missed():
    """The missed-opportunity frame, end to end through classify_move."""
    from services.move_critique import classify_move

    board = chess.Board(MISSED_BEFORE)
    assert board.is_valid()
    played = board.parse_san("Rb2")
    best = board.parse_san("Ra1+")

    after_best = board.copy()
    after_best.push(best)
    assert after_best.is_check(), "the premise: the best move gives check"
    assert after_best.turn != board.turn, (
        "the missed frame puts the side being skewered to move, which is the "
        "only frame the checking branch may fire in")

    critique = classify_move(board, played, "Rb2", best, "Ra1+", cp_loss=400)
    assert critique.tactical_pattern_missed == "skewer opportunity"
    assert "Best had: skewer opportunity" in critique.notes


def test_the_walked_into_caller_cannot_reach_the_checking_branch():
    """The other frame, on the case that started all of this.

    _played_walked_into_something passes `not board_before.turn` as the
    attacker, and the board it hands over is the one after the student's move
    -- so the attacker is always the side to move there, and the checking
    branch is out of reach whatever the position. The ordinary proof runs, and
    on Bxh7 it still refuses: the answer is Rxh7, and the pawn behind is worth
    nothing.
    """
    from services.move_critique import _skewer_that_wins
    from services.position_facts import extract_facts

    board = chess.Board(WALKED_BEFORE)
    assert board.is_valid()
    played = board.parse_san("Bxh7")
    best = board.parse_san("Ng5")
    attacker = not board.turn          # exactly what that caller passes

    after = board.copy()
    after.push(played)
    assert after.turn == attacker, (
        "the walked-into frame always has the attacker to move, so "
        "`board_after.turn != opponent` is false and the shortcut is unreachable")

    played_facts = extract_facts(board, played, "Bxh7")
    best_facts = extract_facts(board, best, "Ng5")
    assert len(played_facts.skewers_on_us) > len(best_facts.skewers_on_us), (
        "the shape really is there, or this test proves nothing")
    assert _skewer_that_wins(board, played, played_facts.skewers_on_us,
                             best_facts.skewers_on_us, attacker) is False


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
