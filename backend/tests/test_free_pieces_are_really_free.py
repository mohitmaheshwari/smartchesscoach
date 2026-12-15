"""A card says "free piece" only when the stored line leaves that side without it."""
import chess
import pytest

from services.caption_pipeline import MoveInputs
from services.distilled_caption_service import _facts_caption
from services.tactic_caption import (
    describe, what_the_capture_costs)
from services.piece_claims import hold_caption


def _free(fen, played, reply, square, piece, line):
    tag = {"motif": "free_piece", "kind": "allowed", "at_ply": 0, "move": reply,
           "facts": {"captured_square": square, "captured_piece": piece}}
    return describe(tag, fen_before=fen, played_san=played, mover_is_user=True,
                    better_san=None, line=line)[0]


def test_the_knight_that_opened_the_diagonal_was_not_free():
    # 15.Nxe5 of a51c794e: the knight that takes back left c6, so Bxa8 wins a rook.
    before = "r2qk2r/4bppp/2n2n2/1Rp1p3/8/P2P1NP1/4PPBP/2BQ1RK1 w kq - 0 15"
    assert chess.Board(before).is_valid()
    line = ["Nxe5", "Bxa8", "Qxa8", "Rxc5"]
    assert _free(before, "Nxe5", "Nxe5", "e5", "knight", line) is None
    said = what_the_capture_costs(before, "Nxe5", line)
    assert "free" not in (said or "") and "pawn" not in (said or "")


def test_a_piece_the_line_never_gives_back_is_still_free():
    fen = "r3k2r/1p1nbp1b/1qp2p1p/p2p1P2/3P2PN/2N4P/PPP1Q3/2K1RB1R b kq - 2 15"
    line = ["Qxe7", "Rhe8", "Qxe8", "Rxe8", "Rxe8+", "Kc7", "Nf3", "Ne5"]
    assert "free piece" in (_free(fen, "O-O-O", "Qxe7", "e7", "bishop", line) or "")


@pytest.mark.parametrize("fen,played,line,said", [
    ("7r/Q7/1p3pkp/2P4q/8/2B3P1/PP5p/3rR2K w - - 1 30", "Rxd1",
     ["Qxd1+", "Kxh2", "Re8", "Qb7", "Re2+", "Qg2", "Rxg2+", "Kxg2"], "Rxd1 trades rooks."),
    ("r2qr1k1/pb2npbp/3p2p1/2pP4/2P1R3/1P3NP1/P2B1PBP/R2Q2K1 b - - 0 18", "Bxa1",
     ["Qxa1", "Nf5", "Rxe8+", "Qxe8", "g4", "Ng7", "Bh6", "Qf8"],
     "Bxa1 wins a rook for your bishop."),
    ("2kr3r/p1qnnppp/2b1p3/2p1P3/2P2B2/1B2QN2/2P2PPP/R2R2K1 w - - 1 18", "Rxd7",
     ["Rxd7", "Ne1", "Rhd8", "c3", "Qb6", "Bc2", "Qb2", "Rc1"],
     "Rxd7 gives up your rook for their knight."),
    ("r1b2rk1/p1q1bppp/5n2/3Np3/8/3B1Q1P/PPPB1PP1/R4RK1 b - - 0 15", "Bb7",
     ["Nxc7", "Bxf3", "Nxa8", "Bxa8", "Rfe1", "e4", "Bf1", "Rc8"],
     "After Bb7, Nxc7 takes your queen on c7. You take their queen back, but in the end "
     "that is your rook for their knight."),
    ("1r5k/6p1/4Q2p/p2n4/2q5/P2N3P/1P2RPP1/6K1 w - - 1 31", "Re5",
     ["Qxd3", "Rxd5", "Qb1+", "Kh2", "Qxb2", "Qe5", "Qxe5+", "Rxe5"],
     "After Re5, Qxd3 takes your knight on d3. You take their knight in return."),
])
def test_the_card_says_what_the_capture_costs(fen, played, line, said):
    assert what_the_capture_costs(fen, played, line) == said


def test_a_card_never_goes_blank():
    # 24.Kxd5 of saved game 1: no line is stored, and the knight on c7 hangs
    # after it, so "for nothing" cannot be proved. The card keeps the capture.
    held = hold_caption(
        "Kxd5 wins the knight for nothing \u2014 nothing of theirs guards it. "
        "When an enemy piece sits with no defender, take it.",
        fen_before="2r5/ppN2k2/3p2pq/3np3/2K3b1/3P1n2/PPP2P1P/R7 w - - 5 24",
        played_san="Kxd5", best_san=None, pv_after_played=[], pv_after_best=[],
        reader_is_mover=True, ask=False)
    assert held == "Kxd5 takes the knight."


def _inputs(fen, san, is_user, **more):
    return MoveInputs(fen_before=fen, played_san=san, mover_is_user=is_user,
                      mover_is_white=fen.split()[1] == "w", user_color="white",
                      full_move_number=20, move_history_san=more.pop("history", []), **more)


def test_taking_one_piece_and_leaving_another_is_not_for_nothing():
    caption, _ = _facts_caption(_inputs(
        "8/1kr4p/4p1p1/5p2/2P1RPKn/1B6/2P4P/8 w - - 0 35", "Kxh4", True))
    assert "for nothing" not in caption and "they can take your rook on e4 next" in caption


def test_a_rook_paid_for_with_a_knight_says_so():
    line = ("8/1kr4p/4p1p1/5p2/2P1RPKn/1B6/2P4P/8 w - - 0 35", ["Kxh4"])
    caption, _ = _facts_caption(_inputs(
        "8/1kr4p/4p1p1/5p2/2P1RP1K/1B6/2P4P/8 b - - 0 35", "fxe4", False,
        history=["f5+", "Kxh4"], prev_user_line=line))
    assert caption == ("fxe4 takes your rook. You took their knight first, so it is your "
                       "rook for their knight.")
