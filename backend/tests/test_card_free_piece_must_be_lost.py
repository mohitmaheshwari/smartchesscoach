"""A card may call a piece free only when the whole stored line leaves it lost.

Release-69 report on a51c794e 16.Rxc5: the card read "your rook on c5 has
nothing guarding it, and their bishop takes it". True of one move: four moves
on, 17.Bxa8 Qxa8 and 19.dxe5 gave the student back a rook and a knight. The
rule (services/piece_claims.py over line_balance.lost_or_not):

    LOST         say it.
    NOT_LOST     say what really comes back, or give another proved reason.
    CANNOT_TELL  ask instead.
"""
from __future__ import annotations

import os
import sys

import chess

_BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _BACKEND_ROOT not in sys.path:
    sys.path.insert(0, _BACKEND_ROOT)

from services.piece_claims import claims, hold_caption  # noqa: E402
from services.tactic_caption import describe, lesson_for  # noqa: E402

# a51c794e, a made-up test game: 16.Rxc5 Bxc5 17.Bxa8 Qxa8 18.d4 Bd6 19.dxe5 ...
A51 = "r2qk2r/4bppp/5n2/1Rp1n3/8/P2P2P1/4PPBP/2BQ1RK1 w kq - 0 16"
A51_LINE = ["Bxc5", "Bxa8", "Qxa8", "d4", "Bd6", "dxe5", "Bxe5", "Qb3", "O-O"]
A51_CARD = ("Rxc5 allows a free piece: your rook on c5 has nothing guarding it, and their "
            "bishop takes it. Bf4 was better. Before you move, check which pieces have "
            "nothing guarding them.")

# c85f8c97: the opponent's 54.Rxe5 takes a bishop, and the student's king takes the rook.
C85 = "8/7R/3k4/R3b3/8/1KP5/1P6/8 w - - 3 54"
C85_LINE = ["Kxe5", "Rh5+", "Ke4", "Kc4", "Kf3", "Kb5", "Kg4", "c4", "Kxh5"]


def _tag(kind, move, square, piece):
    return {"motif": "free_piece", "kind": kind, "move": move, "at_ply": 0,
            "facts": {"captured_square": square, "captured_piece": piece}}


class TestTheFreePieceTactic:
    def test_a_rook_the_line_wins_back_is_not_called_free(self):
        sentence, arrows = describe(_tag("allowed", "Bxc5", "c5", "rook"), fen_before=A51,
                                    played_san="Rxc5", mover_is_user=True, better_san="Bf4",
                                    line=A51_LINE)
        assert sentence is None and arrows == []

    def test_a_rook_for_a_bishop_is_said_as_that(self):
        tag = _tag("allowed", "Kxe5", "e5", "rook")
        sentence, _ = describe(tag, fen_before=C85, played_san="Rxe5", mover_is_user=False,
                               line=C85_LINE)
        assert sentence == ("Their Rxe5 lets you play Kxe5: your king takes their rook on e5, "
                            "and they get only a bishop back.")
        assert "free" not in sentence
        assert lesson_for(tag, sentence) == (
            "Before you take or leave a piece, count what you give and what you get back.")

    def test_a_queen_the_line_leaves_lost_is_still_free(self):
        # 22.Qa4+ Qxa4: nothing ever comes back for the queen.
        fen = "q3k2r/4bppp/6n1/8/3PP3/P5P1/5P1P/3Q1RK1 w k - 1 22"
        line = ["Qxa4", "Re1", "O-O", "h4", "h5", "Rb1", "Kh8", "Kg2", "Qxd4", "Rb5", "Qxe4+"]
        sentence, _ = describe(_tag("allowed", "Qxa4", "a4", "queen"), fen_before=fen,
                               played_san="Qa4+", mover_is_user=True, better_san="h4", line=line)
        assert sentence == ("Qa4+ allows a free piece: your queen on a4 has nothing guarding "
                            "it, and their queen takes it. h4 was better.")


class TestTheLastWordOnTheCard:
    def test_the_a51_card_gives_the_better_moves_proved_reason(self):
        said = hold_caption(A51_CARD, fen_before=A51, played_san="Rxc5", best_san="Bf4",
                            pv_after_played=A51_LINE, pv_after_best=["Bxe5"],
                            reader_is_mover=True, ask=True)
        assert said == "Bf4 was better than Rxc5 — it attacks the knight on e5."

    def test_an_opponent_card_says_what_really_came_back(self):
        said = hold_caption(
            "Their Rxe5 allows a free piece: play Kxe5. Their rook on e5 has nothing guarding "
            "it, and your king takes it. Before you move, check which pieces have nothing "
            "guarding them.", fen_before=C85, played_san="Rxe5", best_san="Rh6+",
            pv_after_played=C85_LINE, pv_after_best=[], reader_is_mover=False, ask=False)
        assert said == ("After Rxe5, your king takes their rook on e5, and they get only a "
                        "bishop back. Before you take or leave a piece, count what you give "
                        "and what you get back.")

    def test_a_line_too_short_to_tell_asks(self):
        said = hold_caption(
            "Bc4 lets hxg5 win your knight on g5. Nf3 was better.",
            fen_before="rnbqkb1r/ppp2pp1/3p1n1p/4p1N1/4P3/8/PPPP1P1P/RNBQKBR1 w Qkq - 0 7",
            played_san="Bc4", best_san="Nf3", pv_after_played=["hxg5", "d4", "Nc6", "d5"],
            pv_after_best=[], reader_is_mover=True, ask=True)
        assert "win your knight" not in said
        assert said.endswith("?") or "Nf3 was better" in said

    def test_a_capture_with_no_line_after_it_is_read_off_the_board(self):
        # 39.Nxd4 of 135371b4: a good move; no line is stored after it.
        card = ("Nxd4 wins the rook for nothing — nothing of theirs guards it. When an "
                "enemy piece sits with no defender, take it.")
        assert hold_caption(card, fen_before="2R5/p4k1p/1p2p1p1/3p2p1/3r4/3B1N1P/3N1K2/8 w - - 1 39",
                            played_san="Nxd4", best_san="Rc7+", pv_after_played=[],
                            pv_after_best=[], reader_is_mover=True, ask=False) is None

    def test_a_card_with_no_free_piece_is_left_alone(self):
        assert hold_caption("Nf3 was better. It develops a piece.", fen_before=A51,
                            played_san="Rxc5", best_san="Bf4", pv_after_played=A51_LINE,
                            pv_after_best=[], reader_is_mover=True, ask=True) is None


class TestWhatTheWordsSayIsTaken:
    def test_it_is_the_piece_before_the_one_taking(self):
        assert claims("your rook on c5 has nothing guarding it, and their bishop takes it") == [
            (chess.ROOK, chess.C5, "your")]

    def test_both_pieces_of_a_fork_are_read(self):
        assert claims("Nf3 lets them fork your knight on c3 and your rook on a1") == [
            (chess.KNIGHT, chess.C3, "your"), (chess.ROOK, chess.A1, "your")]

    def test_it_stays_in_its_own_sentence(self):
        assert claims("Your bishop was guarding f5. Now Ngf5 comes in, and if you take it, "
                      "Qg5+ leads to checkmate.") == []


class TestACostTheLineTakesBack:
    def test_a_rook_for_a_pawn_on_one_square_is_not_said(self):
        # The why engine counts c5 alone; 17.Bxa8 wins a rook back.
        said = hold_caption(
            "Rxc5 was a bad mistake. Bf4 was better \u2014 it attacks the knight on e5. After "
            "Rxc5, the exchange on c5 costs you a rook for a pawn.", fen_before=A51,
            played_san="Rxc5", best_san="Bf4", pv_after_played=A51_LINE,
            pv_after_best=["Bxe5"], reader_is_mover=True, ask=True)
        assert said == "Rxc5 was a bad mistake. Bf4 was better \u2014 it attacks the knight on e5."


class TestTheWordsThatComeBackWhenTheTacticGoes:
    def test_a_queen_trade_is_not_a_hanging_queen(self):
        # 290d8f46 20.Qxe4 Bxe4: a queen for a queen. The lesson goes with it.
        said = hold_caption(
            "Qxe4 leaves the queen on e4 hanging \u2014 you can win it with Bxe4. When your "
            "opponent leaves a piece undefended, take it. They missed Re1 here.",
            fen_before="1k1r4/ppp1bpp1/6bp/8/4q1P1/PB3N1P/1PP1QP2/2K4R w - - 0 20",
            played_san="Qxe4", best_san="Re1",
            pv_after_played=["Bxe4", "Re1", "Bxf3", "Bxf7", "Bh4", "Kb1", "Bc6"],
            pv_after_best=[], reader_is_mover=False, ask=False)
        assert said == "They missed Re1 here."

    def test_the_capture_played_is_the_one_read(self):
        # 0768ed13 46.Nxf6: no line after it; the board shows the rook was free.
        card = ("Nxf6 wins the rook for nothing \u2014 nothing of theirs guards it. When an "
                "enemy piece sits with no defender, take it.")
        assert hold_caption(card, fen_before="4r3/8/2Pk1r2/3N3Q/8/7P/5PP1/5RK1 w - - 3 46",
                            played_san="Nxf6", best_san="Qxe8", pv_after_played=[],
                            pv_after_best=[], reader_is_mover=True, ask=False) is None

    def test_nothing_is_guarding_and_hanging_are_read(self):
        assert claims("Nothing is guarding their queen \u2014 play Bxb4 and take it.") == [
            (chess.QUEEN, None, "their")]
        assert claims("their queen on b4 is hanging") == [(chess.QUEEN, chess.B4, "their")]


class TestPawnsAndWhatWasGiven:
    def test_a_pawn_your_piece_can_take_is_not_a_piece_claim(self):
        assert claims("Bg8 was better \u2014 it attacks the pawn on f7 that nothing is guarding, "
                      "and your bishop can take it next move.") == []

    def test_more_than_one_piece_given_is_all_named(self):
        # 88fa1cf8 23.Nf3: a knight and two pawns go for a bishop.
        from services.piece_claims import what_comes_back
        fen = "6k1/1p3pp1/pq2pnbp/3p4/1b1N2P1/1Pr1N2P/P2QPPB1/5RK1 w - - 2 23"
        line = ["Nf3", "Ne4", "Qd4", "Bc5", "Qe5", "Bxe3", "fxe3", "Qxe3+", "Kh2", "Qxe2", "Qb8+", "Kh7", "Nd4"]
        assert what_comes_back(fen, line, 5) == "a bishop for a knight and two pawns"
