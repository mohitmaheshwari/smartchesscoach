"""When the coach captures, the card says what was taken before anything else.

Positions are from real coach games. Before 2026-12-09 about a third of coach
captures never said a piece had been lost.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.live_v5_teaching import coach_move_narration_for_live_move as narrate  # noqa: E402


def words(fen, san, colour, *history):
    return narrate(fen_before=fen, played_san=san, user_color=colour,
                   move_history_san=list(history))["explanation"]


@pytest.mark.parametrize("fen,san,colour,expected", [
    # A queen goes and cannot be won back; it used to say only that the
    # capturing bishop can be taken.
    ("r2qk1nr/ppp2ppp/3p4/2b1p3/2BNP1b1/2NP4/PPP2PPP/R1BQ1RK1 b kq - 0 7", "Bxd1", "white",
     "Bxd1 takes your queen on d1. You can take back."),
    # Guarded: say so, and never "defend, move, or counter-threat".
    ("r1bqkb1r/ppp1pppp/2n5/3pP3/3Pn3/3B1P2/PPP3PP/RNBQK1NR w KQkq - 1 7", "fxe4", "black",
     "fxe4 takes your knight on e4. Your pawn can take back, but the coach's bishop guards e4."),
    ("r2q4/ppp2kpp/3P1n2/2b2b2/3P4/2N2P2/PPn3PP/R1BQR1K1 b - - 0 13", "Nxa1", "white",
     "Nxa1 takes your rook on a1, and you cannot take back."),
])
def test_the_capture_comes_first(fen, san, colour, expected):
    assert words(fen, san, colour) == expected


def test_a_much_better_move_is_mentioned_but_not_named():
    from services.live_v5_teaching import better_than_taking_back
    # White took on e4; Black can take back with the pawn, but has better.
    fen = "r4rk1/3q3p/3pbBp1/1Pp2p2/2B1P3/P2P3P/1Q3PP1/R4RK1 b - - 0 25"
    said = narrate(fen_before=fen, played_san="fxe4", user_color="white", better_reply=True)
    assert said["explanation"] == (
        "fxe4 takes your pawn on e4. You can take back with your pawn, but you have a better move.")
    import chess
    board = chess.Board(fen)
    board.push_san("fxe4")
    after = board.fen()
    ask = lambda *top: better_than_taking_back(after, "f5e4", top)  # noqa: E731
    assert ask(("Bxe6+", 500), ("dxe4", 310))
    assert ask(("Bxe6+", 500), ("Qc3", 400), ("Qd2", 300))  # taking back is not even third
    assert not ask(("dxe4", 310), ("Qc3", 100))
    assert not ask(("Bxe6+", 500), ("dxe4", 400))
    assert not ask(("Bxe6+", 2500), ("dxe4", 1200))  # both simply win
    assert not ask(("Bxe6+", 500)) and not ask() and not ask(("nonsense", 1), ("dxe4", 2))


def test_a_recapture_is_called_one():
    # ...Qxd1 Rxd1: the route's history already ends with the coach's own move.
    fen = "rnb1kbnr/ppp2ppp/8/8/8/8/PPP2PPP/RNBqKBNR w KQkq - 0 5"
    history = ["e4", "e5", "d4", "exd4", "Qxd4", "d5", "exd5", "Qxd1"]
    said = words(fen, "Kxd1", "black", *history, "Kxd1")
    assert said.startswith("Kxd1 takes back: your queen on d1 is gone")


def test_taking_back_needs_the_piece_that_captured():
    # Last capture on e4 was by a knight; what the coach takes is a pawn.
    fen = "rnbqkb1r/pppp1ppp/4pn2/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 3"
    assert words(fen, "Nxe4", "white", "Nxe4") == \
        "Nxe4 takes your pawn on e4, and you cannot take back."


def test_another_loose_piece_is_not_called_the_piece_that_moved():
    # Rxd4 (d1d4) wins the queen AND is the engine's own best reply here, so
    # the card is allowed to send the student after it. The endorsement comes
    # from the search run when the move was played -- see
    # tests/test_look_for_the_capture_only_when_taking_is_right.py for why a
    # static exchange count alone is not enough.
    said = narrate(
        fen_before="rnb1kb1r/pp2pppp/5n2/2P5/3q1B2/2N5/PPP1PPPP/3RKBNR b Kkq - 1 6",
        played_san="e5", user_color="white",
        v2_context={"v2": True, "student_best_reply_uci": "d1d4"},
    )["explanation"]
    assert "left one of its pieces loose" in said


def test_the_most_valuable_target_is_named():
    said = words("3rkr2/ppp3pp/1bn2q2/1P6/4P1b1/PQN5/2P1N1PP/2KR1B1R b - - 2 16", "Nd4", "white")
    assert said == "Nd4 attacks your queen on b3."


def test_a_new_queen_is_not_a_quiet_pawn_move():
    said = words("8/4P1k1/8/8/8/8/p5PP/6K1 w - - 0 50", "e8=Q", "black")
    assert "becomes a queen" in said
