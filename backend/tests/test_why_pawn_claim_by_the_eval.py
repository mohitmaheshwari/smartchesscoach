"""A pawn claim stands when the eval gap is at least a pawn, whatever the rating label says.

Mohit, 2026-12-23, screenshot of a review card: White's 5.d4 left the d4 pawn with three
attackers and two defenders, and Bxd4 Bxd4 Nxd4 wins it. The card said "Play Bxd4 - it wins a
pawn"; the Why box under it said "There is no single tactic to point at here. c4 was the better
move." For a player under 1000 a loss up to 1.5 pawns is graded "inaccuracy"
(rating_resolver, beginner_low), and the material claim refused every inaccuracy.

The position is hand-built (move order 1.g3 e5 2.Bg2 Nf6 3.b3 Nc6 4.Bb2 Bc5); the lines are
Stockfish's (depth 22 on this PC: 5.d4 Bxd4 6.Bxd4 Nxd4 7.c4; better 5.c4 d5 6.cxd5 Nxd5).
Run: python -m pytest backend/tests/test_why_pawn_claim_by_the_eval.py
"""
from __future__ import annotations

import os
import sys

import chess

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.reasoning.differential import classify_gap, exchange_ledger, material_claim  # noqa: E402

FEN = "r1bqk2r/pppp1ppp/2n2n2/2b1p3/8/1P4P1/PBPPPPBP/RN1QK1NR w KQkq - 4 5"
PLAYED = "d4 Bxd4 Bxd4 Nxd4 c4 d6 Nc3 Ne6 e3 a5"
BETTER = "c4 d5 cxd5 Nxd5 a3 Be6 Qc2 Bb6"


def _claim(gap, move_class):
    board = chess.Board(FEN)
    played = exchange_ledger(board, PLAYED.split(), board.turn)
    better = exchange_ledger(board, BETTER.split(), board.turn)
    return material_claim(played, better, played_plies=10, alt_plies=8, received=True, gap=gap,
                          move_class=move_class, played_san="d4", reply_san="Bxd4", alt_san="c4",
                          mover_is_user=False, played_to="d4")


def test_the_d4_pawn_really_is_short_of_defenders():
    board = chess.Board(FEN)
    board.push_san("d4")
    assert len(board.attackers(chess.BLACK, chess.D4)) == 3
    assert len(board.attackers(chess.WHITE, chess.D4)) == 2


def test_under_1000_a_loss_of_more_than_a_pawn_is_graded_an_inaccuracy():
    assert classify_gap(113, 900) == "inaccuracy"
    assert classify_gap(113, 1500) == "mistake"


def test_the_pawn_claim_stands_on_an_inaccuracy_when_the_gap_is_a_pawn_or_more():
    claim = _claim(113, "inaccuracy")
    assert claim is not None and claim["mechanism"] == "WINS_MATERIAL"
    assert "pawn" in claim["text"] and "d4" in claim["text"]


def test_the_same_claim_on_a_mistake_is_unchanged():
    assert _claim(113, "mistake")["text"] == _claim(113, "inaccuracy")["text"]


def test_a_gap_under_a_pawn_still_gets_no_pawn_claim():
    # ho20 and ho18: a pawn claim on a smaller gap contradicts the eval.
    assert _claim(60, "inaccuracy") is None
    assert _claim(None, "inaccuracy") is None
