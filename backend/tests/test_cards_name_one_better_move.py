"""R152: what a review card may claim about the opening, a free piece, a guard and a missed mate.

Counted on 466 local games: ten cards praised two better moves, three said the
opponent missed a piece they had just taken, and every "X covers d4" credited
the wrong piece.
"""
import os
import sys

import chess
import pytest

_BACKEND_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if _BACKEND_ROOT not in sys.path:
    sys.path.insert(0, _BACKEND_ROOT)

from services.caption_facts import _confirm_own_alignment, _recommended_move_why  # noqa: E402
from services.caption_pipeline import best_move_is_no_mistake, inject_curriculum_deviation_facts  # noqa: E402
from services.card_reason import _settle_sacrifice, no_mistake_on_a_good_move, reword, still_mates_but_missed_one  # noqa: E402
from services.opening_note import note_for_this_card  # noqa: E402
from services.tactic_caption import describe, just_taken_by, lesson_for, say_took_back  # noqa: E402

D4 = chess.Board("rnbqkbnr/pppppppp/8/8/3P4/8/PPP1PPPP/RNBQKBNR b KQkq - 0 1").fen()
KID = ("Nf6 stops e4 for a moment and keeps your options open. d5 is the most popular reply "
       "in our games and is just as sound, but it commits the centre immediately.")


class TestTheOpeningNote:
    def _note(self, played, better, note=KID, book="Nf6", fen=D4):
        return note_for_this_card(note, fen_before=fen, played_san=played,
                                  book_san=book, better_san=better)

    def test_the_book_move_is_praised_when_the_card_calls_it_better(self):
        assert self._note("g6", "Nf6") == (
            "Nf6 stops e4 for a moment and keeps your options open.")

    def test_a_card_never_names_two_better_moves(self):
        assert self._note("g6", "d5") is None

    def test_no_better_move_means_no_praise_for_the_book_move(self):
        assert self._note("g6", None) is None

    def test_it_stops_at_a_move_nobody_played(self):
        fen = chess.Board()
        fen.push_san("e4")
        note = ("e5 takes your share of the middle and opens the bishop. "
                "c5, c6 and e6 are all good replies. This course follows e5.")
        assert self._note("g5", "e5", note, "e5", fen.fen()) == (
            "e5 takes your share of the middle and opens the bishop.")

    def test_a_scrap_of_a_sentence_is_not_a_note(self):
        fen = chess.Board()
        fen.push_san("e4")
        note = "e5 meets White head on. c5, c6 and e6 are all good replies."
        assert self._note("g5", "e5", note, "e5", fen.fen()) is None

    def test_the_next_step_is_not_another_choice(self):
        board = chess.Board()
        for san in ("e4", "c5", "Bc4"):
            board.push_san(san)
        note = ("Against the early Bc4, e6 is clean \u2014 it prepares d5, kicking the bishop and "
                "taking the centre. Don't rush ...e5 or leave f7 loose.")
        assert self._note("g6", "e6", note, "e6", board.fen()) == note.split(" Don't")[0]

    def test_what_it_says_about_the_played_move_stays(self):
        board = chess.Board()
        for san in ("e4", "e5", "Nf3", "Nc6", "d4", "exd4"):
            board.push_san(san)
        note = "Ng5 is the single most common mistake in this opening. Take back with Nxd4 instead."
        assert self._note("Ng5", "Bc4", note, "Nxd4", board.fen()) == (
            "Ng5 is the single most common mistake in this opening.")

    def test_it_does_not_call_the_mistake_fine(self):
        note = "g6 is just as good here. Nf6 is the move of this course."
        assert self._note("g6", "Nf6", note) is None

    def test_the_fact_reaches_the_caption_only_then(self):
        for better, said in (("Nf6", "Nf6 "), ("Nc6", None)):
            facts = {}
            inject_curriculum_deviation_facts(
                facts, move_history_san_excl_current=["d4"], move_san="b6", user_color="black",
                is_user=True, cp_loss=60, full_move_number=1, fen_before=D4, best_move=better)
            clause = facts.get("curriculum_deviation_clause")
            assert clause is None if said is None else clause.startswith(said), (better, facts)


def _free(fen, played, reply, kind, line, *, user, better=None, just_taken=None):
    board = chess.Board(fen)
    if kind == "allowed":
        board.push_san(played)
    move = board.parse_san(reply)
    tag = {"motif": "free_piece", "kind": kind, "at_ply": 0, "move": reply,
           "facts": {"captured_square": chess.square_name(move.to_square),
                     "captured_piece": chess.piece_name(board.piece_type_at(move.to_square))}}
    said, _ = describe(tag, fen_before=fen, played_san=played, mover_is_user=user,
                       better_san=better, line=line, just_taken=just_taken)
    return said, lesson_for(tag, said)


class TestFreeMeansNothingWasPaid:
    # A knight takes the f7 pawn and the king takes the knight.
    F7 = "rnbqkb1r/ppp2ppp/3p1n2/4N3/4P3/8/PPPP1PPP/RNBQKB1R w KQkq - 0 4"
    LINE = ["Kxf7", "d4", "Be7", "Nc3", "Re8", "Be2", "Kg8"]

    def test_my_piece_for_a_pawn_says_so(self):
        said, lesson = _free(self.F7, "Nxf7", "Kxf7", "allowed", self.LINE, user=True, better="Nf3")
        assert said == ("Nxf7 takes a pawn, but their king takes your knight on f7. "
                        "Nf3 was better.")
        assert lesson.startswith("Before you take or leave a piece, count")

    def test_their_piece_for_a_pawn_says_the_same(self):
        said, _ = _free(self.F7, "Nxf7", "Kxf7", "allowed", self.LINE, user=False)
        assert said == "Their Nxf7 takes a pawn, but you can play Kxf7: you win a knight for a pawn."

    # White's queen and king both look at the bishop on g2.
    G2 = "6k1/5ppp/8/8/8/8/3Q1PbP/6K1 w - - 0 1"

    def test_taking_it_with_another_piece_is_not_missing_it(self):
        fen = "6k1/5ppp/8/8/8/6Q1/5PbP/6K1 w - - 0 1"
        said, _ = _free(fen, "Qxg2", "Kxg2", "missed", ["Kxg2", "g6", "Qd3", "Kg7", "Qd4+"],
                        user=False, better="Kxg2")
        assert said == "Your opponent took your bishop with their queen. Kxg2 was better for them."

    def test_my_own_wrong_taker_is_told_which_piece_takes(self):
        fen = "6k1/5ppp/8/8/8/6Q1/5PbP/6K1 w - - 0 1"
        said, lesson = _free(fen, "Qxg2", "Kxg2", "missed", ["Kxg2", "g6", "Qd3", "Kg7", "Qd4+"],
                             user=True, better="Kxg2")
        assert said == ("You played Qxg2; Kxg2 was stronger \u2014 take with your king, "
                        "not your queen.")
        assert lesson == ""

    def test_without_a_better_move_it_says_nothing(self):
        fen = "6k1/5ppp/8/8/8/6Q1/5PbP/6K1 w - - 0 1"
        said, _ = _free(fen, "Qxg2", "Kxg2", "missed", ["Kxg2", "g6", "Qd3", "Kg7", "Qd4+"],
                        user=False, better="h3")
        assert said is None

    def test_a_recapture_is_taking_back(self):
        line = ["Kxg2", "g6", "Qd5", "Kg7", "Qd4+"]
        said, lesson = _free(self.G2, "Qe3", "Kxg2", "missed", line, user=True,
                             just_taken=("g2", "rook"))
        assert said == ("You missed Kxg2: your king takes back on g2, where their bishop had "
                        "just taken your rook.")
        assert "take back" in lesson and "free" not in said

    def test_nothing_paid_is_still_free(self):
        said, _ = _free(self.G2, "Qe3", "Kxg2", "missed",
                        ["Kxg2", "g6", "Qd5", "Kg7", "Qd4+"], user=True)
        assert "free piece" in said

    def test_the_plain_capture_line_says_back(self):
        card = "Your opponent takes the bishop — a free piece. They missed Kd8 here."
        assert say_took_back(card, "Kxe6", ("e6", "knight")) == (
            "Your opponent takes back on e6. They missed Kd8 here.")
        assert say_took_back(card, "Kxe6", ("d5", "knight")) is None
        assert say_took_back(card, "Kxe6", None) is None

    def test_what_a_move_takes(self):
        board = chess.Board(self.F7)
        assert just_taken_by(board, board.parse_san("Nxf7")) == ("f7", "pawn")
        assert just_taken_by(board, board.parse_san("Nf3")) is None


class TestWhoCoversTheSquare:
    # h3 Qd4: the queen on d1 guards d4, not Bxf7+.
    FEN = "3q2k1/5ppp/8/8/2B5/2N5/PP4PP/3Q3K w - - 0 1"

    def test_the_better_move_gets_no_credit_for_an_old_guard(self):
        shape = _confirm_own_alignment(chess.Board(self.FEN), chess.WHITE, "h3", "Bxf7+",
                                       ["Qd4", "Bxf7+"])
        assert shape and shape["entry_square"] == "d4"
        assert shape["best_move_guards_entry"] is False

    def test_a_move_that_really_covers_it_does(self):
        # Without the queen nothing guards d4; Ne2 does.
        fen = "3q2k1/5ppp/8/8/2B5/2N5/PP4PP/7K w - - 0 1"
        board = chess.Board(fen)
        assert not board.attackers(chess.WHITE, chess.D4)
        shape = _confirm_own_alignment(board, chess.WHITE, "h3", "Ne2", ["Qd4"])
        assert shape["best_move_guards_entry"] is True


class TestAMateOnTheBoardIsSaid:
    FEN = "6k1/5ppp/8/8/8/8/5PPP/3RR1K1 w - - 0 1"       # Rd8 and Re8 both mate

    @pytest.mark.parametrize("after,colour,says", [
        (2, "white", True), (-2, "white", False), (None, "white", False), (2, "black", False)])
    def test_it_needs_a_mate_that_is_still_ours(self, after, colour, says):
        said = still_mates_but_missed_one(
            fen_before=self.FEN, played_san="h3", best_san="Re8#",
            mate_info={"before": 1, "after": after}, user_color=colour)
        assert bool(said) is says
        if says:
            assert said[0].startswith("h3 still wins, but Re8 was checkmate at once. ")
            assert said[1]

    def test_playing_a_mate_is_not_missing_one(self):
        assert still_mates_but_missed_one(
            fen_before=self.FEN, played_san="Rd8#", best_san="Re8#",
            mate_info={"before": 1, "after": 1}, user_color="white") is None


class TestTheReasonStepDoesNotCrash:
    def test_the_better_move_took_what_their_reply_takes(self):
        # Ne4 takes the knight off c3, so Bxc3 is legal there but takes nothing.
        said = reword(
            "h3 lets Bxc3 take your knight on c3. Ne4 was better \u2014 it attacks the pawn on d6.",
            fen_before="6k1/5pbp/3p2p1/8/8/2N5/5PPP/6K1 w - - 0 1", played_san="h3",
            best_san="Ne4", pv_after_played=["Bxc3", "g3", "Kg7"],
            pv_after_best=["d5", "Nd6", "Be5"])
        assert said is None or "Ne4 was better" in said["caption"]


_ATTACK = (" was better \u2014 it sacrifices your {} to open up a strong attack \u2014 "
           "the attack is worth more than the pawn here.")


class TestASacrificeIsGivenAndNotWonBack:
    def _said(self, fen, best, piece, line):
        text = "h3 was a mistake. " + best + _ATTACK.format(piece)
        return _settle_sacrifice(text, fen_before=fen, played_san="h3", best_san=best,
                                 pv_after_played=[], pv_after_best=line)[0]

    # White's rook can take a pawn that the e5 pawn guards.
    FEN = "r3k2r/pp3p2/8/4p3/3p4/8/PP3P1P/1K1R4 w kq - 0 1"

    def test_a_line_that_does_not_take_it_says_so(self):
        assert self._said(self.FEN, "Rxd4", "rook", ["O-O", "Rd2"]) == (
            "h3 was a mistake. Rxd4 was better \u2014 it takes the pawn on d4, and their best "
            "reply is O-O, not taking your rook.")

    def test_no_stored_line_means_no_claim_about_an_attack(self):
        assert self._said(self.FEN, "Rxd4", "rook", []) == (
            "h3 was a mistake. Rxd4 was better \u2014 it takes the pawn on d4.")

    def test_a_piece_that_is_lost_for_good_is_still_a_sacrifice(self):
        assert "it sacrifices your rook" in self._said(
            self.FEN, "Rxd4", "rook", ["exd4", "f4", "O-O", "Kc2"])

    def test_a_piece_that_comes_back_names_the_move_that_wins_it(self):
        # Nxe4 dxe4 Bxh8: the knight goes, a rook comes back.
        fen = "4k2r/8/8/3p4/4p3/2N5/1B5P/1K6 w k - 0 1"
        assert self._said(fen, "Nxe4", "knight", ["dxe4", "Bxh8", "Kd7"]) == (
            "h3 was a mistake. Nxe4 was better \u2014 you give up your knight, but it comes back: "
            "after dxe4, Bxh8 takes the rook on h8.")


def test_the_best_move_is_never_called_a_mistake():
    assert best_move_is_no_mistake("Kc8 was a small mistake. Look at f7.", "Kc8") == (
        "Kc8 was the best move here.")
    assert best_move_is_no_mistake("Kd8 was a small mistake.", "Kc8") == "Kd8 was a small mistake."
    assert best_move_is_no_mistake(None, "Kc8") is None


class TestAGoodGradeNeverSaysMistake:
    @pytest.mark.parametrize("before,after", [
        ("a5 was a small mistake. b4 was better \u2014 it drives the bishop back to a7.",
         "You played a5; b4 was stronger \u2014 it drives the bishop back to a7."),
        ("a5 was a mistake \u2014 you moved the pawn that was guarding your knight, and Bxb4 wins "
         "it. b4 was better.",
         "You moved the pawn that was guarding your knight, and Bxb4 wins it. b4 was better."),
        ("a5 is an inaccuracy \u2014 it drops the pawn after Bxa5. b4 was better.",
         "a5 drops the pawn after Bxa5. b4 was better."),
        ("a5 was a small mistake. It loses to Bxa5. After c3, Bb6 goes home.",
         "a5 loses to Bxa5. After c3, Bb6 goes home."),
        ("Your rook was better on a1. a5 was a small mistake. b4 was better.",
         "Your rook was better on a1. You played a5; b4 was stronger."),
        ("a5 was a small mistake. It lets Bxa5 take your pawn on a5. b4 was better.",
         "a5 lets Bxa5 take your pawn on a5. b4 was better."),
        ("a5 was a small mistake. You still have 2 pieces waiting at home.",
         "You still have 2 pieces waiting at home."),
        ("a5 was a small mistake.", "You played a5; b4 was stronger."),
    ])
    def test_the_words_follow_the_grade(self, before, after):
        assert no_mistake_on_a_good_move(before, "a5", "b4") == after

    def test_other_words_are_left_alone(self):
        assert no_mistake_on_a_good_move("You played a5; b4 was stronger.", "a5", "b4") is None
        assert no_mistake_on_a_good_move("Ra5 was a mistake. b4 was better.", "a5", "b4") is None


def test_an_opening_card_that_lost_its_note_is_not_silent():
    facts = {}
    inject_curriculum_deviation_facts(
        facts, move_history_san_excl_current=["d4"], move_san="b6", user_color="black",
        is_user=True, cp_loss=74, full_move_number=1, fen_before=D4, best_move="d5")
    assert facts == {"curriculum_note_left_out": True}


def test_taking_back_says_who_takes_what():
    # Bxd8 is the only way to take back, and then the other bishop takes on d8.
    fen = "3r2k1/4bppp/8/6B1/8/8/3Q1PPP/6K1 w - - 0 1"
    board = chess.Board(fen)
    said = _recommended_move_why(board, board.parse_san("Qxd8+"), mover_is_user=True)
    assert said == ("takes their rook on d8, and if their bishop takes back, you can "
                    "take it too")
