"""A piece is "won" only when the line keeps it and they could not save it."""
import sys
from pathlib import Path

import chess

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.best_move_tactic_detector import detect_missed_tactic  # noqa: E402
from services.caption_pipeline import lead_with_the_repetition  # noqa: E402
from services.reasoning.differential import exchange_ledger, exchange_sentence, takes_next  # noqa: E402


def test_queens_traded_is_not_a_queen_won():
    got = detect_missed_tactic(
        "3r1k1r/p7/1pQb1p1p/2p4q/3P2p1/2B4P/PP3PP1/3RR1K1 w - - 0 24", "dxc5",
        "Qxc5 Qxc5 bxc5 Bxf6 Kf7 Bxh8 gxh3 Bc3".split(), "white", 600)
    assert (got or {}).get("piece_type") != "queen"


def test_a_piece_they_had_time_to_save_is_not_won():
    got = detect_missed_tactic(
        "3q1rk1/pp2nppp/3b4/3p1p1N/1PrP1P2/P6P/1B4P1/R2Q1RK1 b - - 0 19", "Nc8",
        "Rf2 g6 Qf3 Nb6 g4 gxh5".split(), "black", -310)
    assert (got or {}).get("kind") != "piece_capture"


def test_a_piece_taken_after_a_check_is_still_won():
    got = detect_missed_tactic(
        "8/8/p1R5/Pp1p4/1K1PkP1P/1PP5/4r3/8 w - - 1 44", "Re6+", ["Kf5", "Rxe2"], "white", 900)
    assert got["kind"] == "piece_capture" and got["piece_type"] == "rook"


def test_a_piece_for_the_same_piece_is_even():
    board = chess.Board("r2qr1k1/1bp1npb1/pp1p1n1p/4p1p1/4P1P1/P1NPBB1P/1PPQ1P1N/R4RK1 w - - 0 15")
    group = exchange_ledger(board, "Nd5 Nexd5 exd5 Bxd5 Bxd5 Nxd5".split(), chess.WHITE)[0]
    said = exchange_sentence(group, played_san="Nd5", reply_san="Nexd5", alt_san="h4",
                             received=True, mover_is_user=True)
    assert said["text"] == "After Nd5, the trades on d5 leave you a pawn down."


def test_a_capture_still_waiting_when_the_line_stops():
    board = chess.Board("4k3/8/8/3n4/4P3/8/8/4K3 b - - 0 1")
    assert takes_next(board, ["Kf8"], chess.BLACK) == 0
    board = chess.Board("4k3/8/8/3n4/4P3/8/8/4K3 b - - 0 1")
    assert takes_next(board, ["Kf8"], chess.WHITE) >= 300


def test_a_win_given_away_by_repeating():
    assert lead_with_the_repetition("Qb3+", "Qc2+") == (
        "You had this won. Qb3+ brings back the same position for the third time, so the "
        "game is a draw. When you are winning, do not repeat your moves. Qc2+ was better.")
