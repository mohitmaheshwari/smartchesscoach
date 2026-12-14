"""
The "Before you play" warning is proved on the board, not counted.

report_2026-12-14, false claim 1. Game 1, move 23, position
`3r3r/2pkqnp1/Q1p2n1p/p1b5/3N2P1/4B2P/PP3P2/2RKR3 w`:

    "Bad trade! Losing queen for pawn. After capturing the pawn, your queen
     can be recaptured. You lose 8 points of material."

about Qxc6+, where the ONLY legal reply is Kc8 (the knight on d4 guards c6)
and which was Stockfish's own top move at +4.81. After the student played it
anyway, the move card said "Nothing of theirs can take again" — the coach
contradicting itself inside one move.

Cause: pre_move_guardian._detect_bad_trade asked
`board_after.is_attacked_by(them, to_square)` and subtracted piece values. An
attacker is not a recapture: it can be pinned, it can be a king walking into
check, and after a capture that gives check the opponent usually has no
capture at all. It now plays the exchange out with
caption_facts.legal_exchange_gain.

Run directly:
    python -m pytest tests/test_the_warning_before_a_move_is_proved.py
"""

import os
import sys

import chess

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from coach_play.pre_move_guardian import PreMoveGuardian, RiskLevel  # noqa: E402

GUARDIAN = PreMoveGuardian()

# The tester's own position, White to move.
TESTERS_FEN = "3r3r/2pkqnp1/Q1p2n1p/p1b5/3N2P1/4B2P/PP3P2/2RKR3 w - - 0 23"


def _verdict(fen, san):
    board = chess.Board(fen)
    return GUARDIAN._detect_bad_trade(board, board.parse_san(san))


def test_the_testers_position_has_exactly_one_legal_reply():
    board = chess.Board(TESTERS_FEN)
    board.push_san("Qxc6+")
    assert [board.san(m) for m in board.legal_moves] == ["Kc8"]


def test_no_bad_trade_warning_on_the_engines_top_move():
    assert _verdict(TESTERS_FEN, "Qxc6+") is None


def test_a_real_bad_trade_still_warns():
    # Queen takes the d5 pawn; the c6 pawn recaptures. Queen for a pawn.
    fen = "rnbqkbnr/pp1ppppp/2p5/3p4/8/8/PPPQPPPP/RNB1KBNR w KQkq - 0 3"
    said = _verdict(fen, "Qxd5")
    assert said is not None
    assert said["level"] is RiskLevel.CRITICAL
    assert said["details"]["net_value"] == -8
    assert said["details"]["proved_exchange_cp"] == -800


def test_an_even_trade_is_not_a_warning():
    # Nxc6 bxc6: a knight for a knight. Nothing to warn about.
    fen = "r1bqkbnr/pppp1ppp/2n5/4N3/8/8/PPPP1PPP/RNBQKB1R w KQkq - 0 4"
    assert _verdict(fen, "Nxc6") is None


def test_a_knight_for_a_pawn_is_still_a_warning():
    # Nxe5 Nxe5 really is a knight for a pawn, and the guardian says so.
    fen = "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3"
    said = _verdict(fen, "Nxe5")
    assert said is not None
    assert said["details"]["proved_exchange_cp"] == -200


def test_winning_a_free_piece_is_not_a_warning():
    fen = "r1b1kb1r/ppp1pppp/2n5/1p1n4/P3P3/5N2/1PPP1PPP/RNBQKB1R w KQkq - 0 5"
    assert _verdict(fen, "exd5") is None


def test_a_non_capture_is_never_a_bad_trade():
    assert _verdict(TESTERS_FEN, "b3") is None


def test_a_pinned_recapturer_does_not_make_a_bad_trade():
    """
    The attacker count said "recapture"; the pin says otherwise.
    Black's d7 pawn is pinned against the king by the rook on d1, so after
    Rxc6 nothing legal takes back.
    """
    fen = "3k4/3p4/2n5/8/8/8/8/2RRK3 w - - 0 1"
    board = chess.Board(fen)
    move = board.parse_san("Rxc6")
    after = board.copy()
    after.push(move)
    assert not any(m.to_square == move.to_square for m in after.legal_moves), (
        "the fixture is wrong: something can legally recapture"
    )
    assert GUARDIAN._detect_bad_trade(board, move) is None
