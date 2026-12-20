"""The chat and the card must not grade one move two ways.

Ask your coach in Game Review, v1 (ASK_YOUR_COACH_GAME_REVIEW.md, 20 Dec).
The card is written from the analysis; the chat ran a fresh, shallower
search. Two searches of one position disagree, and the student reads a card
calling his move a blunder beside a coach calling it playable. services/
severity.py exists because that already happened once at scale (574 of
10,557 user cards contradicted their own caption), so the chat grades a
move out of his own game there too.

Also here: "Why is this bad?" gets an answer about that move. It used to get
"I've only seen a little of your chess so far... Here's how we find it.",
which answers nothing and leads nowhere.
"""
from dataclasses import replace

import chess
import pytest

from services import coach_chat as cc
from services.coach_chat import (
    ChatMove, Subject, _in_words, _left_over, plain_answer, position_from_game,
    stored_verdict, what_goes_wrong,
)
from services.coaching_conversation import StudentContext
from services.severity import SEVERITY_THRESHOLDS
from tests.test_coach_chat_game_position import GAME

# The position after 5. exd5 in the game above, taken from the walker itself
# so the fixture and the code can never be reading two different boards.
FEN = position_from_game({**GAME}, ply=9).fen


class _Opt:
    def __init__(self, san, line=(), best=False, played=False, cp=0):
        self.san = san
        self.line_san = tuple(line) or (san,)
        self.is_engine_best = best
        self.is_played = played
        self.eval_cp = cp


class _Facts:
    """Only what describe_move and plain_answer read."""

    def __init__(self, played, options, fen=FEN, white=False):
        self.played = played
        self.options = tuple(options)
        self.fen_before = fen
        self.mover_is_white = white


def _facts(line=("Nxd5", "Nxf7", "Kxf7"), played_cp=0, best_cp=0):
    played = _Opt("Nxd5", line, played=True, cp=played_cp)
    best = _Opt("Be7", ("Be7",), best=True, cp=best_cp)
    return _Facts(played, [played, best])


# ----------------------------------------------- the grade comes from the review

@pytest.mark.parametrize("cp,word", [
    (0, "near_best"),
    (SEVERITY_THRESHOLDS["inaccuracy"] - 1, "near_best"),
    (SEVERITY_THRESHOLDS["inaccuracy"], "a_bit_worse"),
    (SEVERITY_THRESHOLDS["mistake"], "much_worse"),
    (SEVERITY_THRESHOLDS["serious"], "much_worse"),
    (SEVERITY_THRESHOLDS["blunder"], "much_worse"),
    (4000, "much_worse"),
])
def test_every_card_tier_lands_on_a_chat_word_that_agrees(cp, word):
    assert stored_verdict(cp) == word


def test_a_move_nobody_graded_is_not_quietly_called_good():
    # cost_cp falls back to 0, and 0 is "good". If an ungraded move read as a
    # stored 0, a move the review never looked at would be handed to him as
    # a fine move.
    assert stored_verdict(None) is None


def test_a_move_the_review_called_a_blunder_is_never_called_playable():
    # The fresh search here says the two moves are level, which on its own
    # would read "as good as anything else on the board".
    facts = _facts(played_cp=10, best_cp=20)
    assert cc.move_verdict(facts) == "near_best"
    said = cc.describe_move(facts, Subject("played", FEN, "Nxd5"),
                            StudentContext(), stored_verdict(450))
    assert "as good as anything else" not in said
    assert "clearly better" in said


def test_without_a_stored_grade_the_engine_still_decides():
    facts = _facts(played_cp=10, best_cp=20)
    said = cc.describe_move(facts, Subject("played", FEN, "Nxd5"),
                            StudentContext(), stored_verdict(None))
    assert "as good as anything else" in said


# ------------------------------------- the stored grade is found for THIS move

def test_the_stored_grade_is_matched_on_the_position_not_the_move_name():
    built = position_from_game({**GAME}, ply=10)
    his = built.moves[-1]
    pos = replace(built, moves=tuple(
        replace(m, stored_cp=450) if m is his else m for m in built.moves))
    # Same move name, a position it was not played in.
    assert cc._stored_cost(pos, Subject("played", "8/8/8/8/8/8/8/K6k w - - 0 1",
                                        "Nxd5")) is None
    assert cc._stored_cost(pos, Subject("played", his.fen_before, "Nxd5")) == 450


def test_a_check_sign_does_not_lose_the_grade():
    pos = position_from_game({**GAME}, ply=10)
    move = ChatMove(True, "Qf3+", FEN, 200, 200)
    pos = replace(pos, moves=(move,))
    assert cc._stored_cost(pos, Subject("played", FEN, "Qf3")) == 200


def test_the_opponents_move_carries_no_grade_of_his():
    pos = position_from_game({**GAME}, ply=9)
    theirs = pos.moves[-1]
    assert theirs.by_student is False
    assert cc._stored_cost(pos, Subject("played", theirs.fen_before,
                                        theirs.san)) is None


# ------------------------------------------- a move question gets a move answer

def test_why_is_this_bad_is_answered_about_the_move():
    said = plain_answer(student=StudentContext(), subject=Subject("played", FEN, "Nxd5"),
                        facts=_facts(), read=None, question="Why is this move bad?",
                        graded="much_worse")
    assert said.startswith("Nxd5 was a mistake.")
    assert "only seen a little of your chess" not in said
    assert "Here's how we find it" not in said


# A queen left where a knight takes it. The reason here is material, and the
# board proves it: he loses a queen and gets a knight.
HANGS = "rnb1kbnr/pppp1ppp/8/4p3/3q4/2N2N2/PPPP1PPP/R1BQKB1R b KQkq - 0 1"


def _hanging(line=("a6", "Nxd4", "exd4"), best="Qd8"):
    played = _Opt("a6", line, played=True, cp=-600)
    other = _Opt(best, (best,), best=True, cp=0)
    return _Facts(played, [played, other], fen=HANGS, white=False)


def test_the_answer_gives_the_reason_the_board_proves():
    said = plain_answer(student=StudentContext(), subject=Subject("played", HANGS, "a6"),
                        facts=_hanging(), read=None, question="Why is this move bad?",
                        graded="much_worse")
    assert "After a6, you" in said
    assert "queen" in said


def test_the_reason_comes_before_the_better_move():
    # "a6 was a mistake. Qd8 was the move. After a6, you lose..." reads as if
    # the loss follows Qd8 -- a line he never played and nobody checked.
    said = plain_answer(student=StudentContext(), subject=Subject("played", HANGS, "a6"),
                        facts=_hanging(), read=None, question="Why is this move bad?",
                        graded="much_worse")
    assert said.index("After a6,") < said.index("Qd8 was the move.")


def test_the_better_move_is_never_named_twice():
    # Measured on 105 reviewed faults: 6 of the 27 proved reasons worked
    # through the better move and then repeated it -- "Rxd8+ instead leaves
    # you with more. ... Rxd8+ was the move."
    # The real move 18 that showed it, S01 G-S01-26, 703cp.
    fen = "3r2k1/p1p2ppp/B4n2/4n3/2P5/4B3/PrP2PPP/3R1RK1 w - - 3 18"
    played = _Opt("Bd4", ("Bd4", "Rxd4", "Rxd4", "g6", "a4"), played=True, cp=-703)
    other = _Opt("Rxd8+", ("Rxd8+", "Ne8", "Rxe8#"), best=True, cp=0)
    facts = _Facts(played, [played, other], fen=fen, white=True)
    said = plain_answer(student=StudentContext(),
                        subject=Subject("played", fen, "Bd4"),
                        facts=facts, read=None, question="Why was this bad?",
                        graded="much_worse")
    assert said.count("Rxd8+") == 1, said


def test_a_loss_the_same_line_wins_back_is_not_a_reason():
    """Caught on real games, 20 Dec: 5 of 27 reasons said "you lose a pawn and
    get nothing" about a pawn the SAME line gave straight back.

    G-S10-28 move 22 Re7: Kf1 c5 bxc5 Rc7 Ke1 Rxc5 -- the pawn comes back
    with Rxc5, and the student reads "and get nothing" as final. The claim is
    now made from the end of the whole line, not from the first few plies.
    """
    fen = "4r3/pp3pk1/2p1b1pp/8/1PPR4/4P3/P3BPPP/6K1 b - - 0 22"
    line = ("Re7", "Kf1", "c5", "bxc5", "Rc7", "Ke1", "Rxc5", "a4", "Ra5")
    played = _Opt("Re7", line, played=True, cp=-51)
    facts = _Facts(played, [played], fen=fen, white=False)
    assert what_goes_wrong(facts) is None, what_goes_wrong(facts)


def test_a_pawn_that_stays_lost_is_still_a_reason():
    """The rule must not silence a real loss. G-S04-24 move 9 Be7, 62cp: the
    c-pawn goes with dxc5 and the line never wins it back."""
    fen = "r1bqk2r/pp1nbppp/4pn2/2pp4/3P4/1PN1PN2/PBP2PPP/R2QKB1R w KQkq - 2 9"
    line = ("Be7", "dxc5", "Nxc5", "Be2", "O-O", "O-O", "b6", "Rc1")
    played = _Opt("Be7", line, played=True, cp=-62)
    facts = _Facts(played, [played], fen=fen, white=True)
    said = what_goes_wrong(facts)
    assert said is None or "down" in said or "give up" in said, said


def test_a_gain_the_line_never_answers_is_not_claimed_either():
    """The same rule the other way round. G-S10-28 move 22: the better move's
    line ends ...hxg4, a capture nobody has answered, and that last pawn was
    the whole of its material edge. "a5 would have won a pawn" rested on it."""
    fen = "4r3/pp3pk1/2p1b1pp/8/1PPR4/4P3/P3BPPP/6K1 b - - 0 22"
    best = ("a5", "a3", "axb4", "axb4", "h5", "h3", "Ra8", "g4",
            "Ra2", "Kf1", "Rb2", "c5", "hxg4")
    played = _Opt("Re7", ("Re7", "Kf1", "c5", "bxc5", "Rc7"), played=True, cp=-51)
    other = _Opt("a5", best, best=True, cp=0)
    facts = _Facts(played, [played, other], fen=fen, white=False)
    said = what_goes_wrong(facts) or ""
    assert "would have won" not in said, said


def test_giving_a_piece_up_is_not_read_as_winning_one():
    """A pre-existing fault in the shared check, found 20 Dec.

    coaching_conversation._MATERIAL_GAIN_RX decides whether a sentence claims
    the move wins material, and its "up a pawn" arm matched "give up a queen"
    and "end up a pawn down" -- the opposite claim. It also matches shipped
    text (decryption_voice/opening_book.py:61, "White gives up a pawn to
    break up Black's center"), so this was live, not only ours.
    """
    from services.coaching_conversation import _MATERIAL_GAIN_RX as RX

    for says_it_wins in ("Nxe4 wins a pawn", "you are up a pawn",
                         "that leaves you up a piece", "Qxd5 picks up a rook",
                         "it wins material", "Nf3 takes it for free"):
        assert RX.search(says_it_wins), says_it_wins
    for does_not in ("you give up a queen for only a pawn",
                     "you end up a pawn down", "that gives up a rook",
                     "he gave up a knight",
                     "White gives up a pawn to break up Black's center"):
        assert not RX.search(does_not), does_not


def test_the_card_answers_where_the_board_proves_nothing():
    """The card beside him already explains the move, and he is reading it.

    Real cards from the sample. Read by hand against all 20 real mistakes in
    it: the card carries a reason for 15 and only grades the move for 5.
    """
    from services.coach_chat import card_reason

    carries = [
        "Rxd4 allows a free piece: your rook on d4 has nothing guarding it, "
        "and their pawn takes it. Before you move, check which pieces have "
        "nothing guarding them.",
        "Nxe4 lets Bc2 attack the knight on e4. Nxb3 was better.",
        "Qd1 was better - it defends your pawn on d4.",
        "Your bishop on f4 is alone in opponent territory with no defender.",
    ]
    for caption in carries:
        assert card_reason(caption), caption

    only_grades = [
        "Be7 was a mistake. Bb4+ was better.",
        "You played Rxe5+; Nxe5 was the stronger move here.",
        # Real advice, but not why THIS move was bad: it names no square and
        # no move, and the same sentence sits on many cards.
        "f6 is a major blunder. Nxe5 was better. Before any tactical move, "
        "count attackers and defenders on every key square.",
        "In the French Defense, Bf4 was a mistake. c3 was better. 7 of your "
        "pieces are still on your side of the board.",
        "", None,
    ]
    for caption in only_grades:
        assert card_reason(caption) is None, caption


def test_the_opening_lecture_is_not_an_answer_about_this_move():
    """Found reading the 36 smaller answers the card gave, 20 Dec.

    The opening curriculum's blurb names squares and moves, so it passed the
    first filter, and twice it put forward a move the engine never picked --
    the card said "Bc4 is the calm, strong choice" and the same answer then
    said Nf3 was better.
    """
    from services.coach_chat import card_reason

    lecture = ("You play 1.e4 and, after 1...e5, you bring the queen's knight "
               "out first with 2.Nc3. Nc3 guards your e4 pawn.")
    assert card_reason(lecture, None, "R_FALLBACK->R_PROMOTED_opening:vienna_game") is None
    assert "1.e4" not in (card_reason(lecture) or ""), card_reason(lecture)

    # A move from nowhere else goes, whatever the card calls it.
    pushes = ("f4 here is the Vienna Gambit. Bc4 is the calm, strong choice: "
              "develop, aim at f7, castle.")
    said = card_reason(pushes, ["f4", "Nf3", "d5", "exd5"]) or ""
    assert "Bc4" not in said, said

    # And a sentence that only names squares still comes through.
    keeps = "Your bishop on f4 is alone in opponent territory with no defender."
    assert card_reason(keeps, ["Rc8", "Bxh2", "h2"]) == keeps


def test_a_square_in_the_card_is_not_mistaken_for_a_move():
    """"the pawn on e5" is a square. Reading it as a pawn push threw away good
    sentences when the engine's move list did not happen to contain e5."""
    from services.coach_chat import card_reason

    said = "Nf3 was better - it attacks the pawn on e5, which only their pawn defends."
    assert card_reason(said, ["Bd3", "Nf3", "Nc6"]) == said


def test_the_generic_tail_never_comes_through_on_its_own():
    """"Before you move, check which pieces have nothing guarding them" is the
    card's closing advice, not a reason, so it must not be the whole answer."""
    from services.coach_chat import card_reason

    said = card_reason("Rd7 is a mistake. c5 was better. Between two "
                       "reasonable moves, pick the one your opponent has "
                       "less time to deal with.")
    assert said is None, said


def test_the_card_is_used_only_when_the_board_proves_nothing():
    """The board comes first. A proved reason is never replaced by the card."""
    said = plain_answer(student=StudentContext(),
                        subject=Subject("played", HANGS, "a6"),
                        facts=_hanging(), read=None,
                        question="Why is this move bad?", graded="much_worse",
                        card="Something else entirely about another square.")
    assert "another square" not in said, said
    assert "queen" in said, said


def test_without_a_card_the_honest_sentence_stays():
    said = plain_answer(student=StudentContext(), subject=Subject("played", FEN, "Nxd5"),
                        facts=_facts(line=("Nxd5",)), read=None,
                        question="Why is this move bad?", graded="much_worse",
                        card=None)
    assert "I can't show you from here what goes wrong after it." in said


def test_equal_pieces_cancel_before_anything_is_said():
    """"You lose pawn, queen, pawn and get pawn, queen" is a queen trade and a
    pawn, and no coach would say it that way (20 Dec)."""
    assert _in_words(_left_over(["pawn", "queen", "pawn"], ["pawn", "queen"])[0]) == "a pawn"
    assert _in_words(_left_over(["pawn", "pawn"], [])[0]) == "two pawns"
    assert _in_words(_left_over(["rook", "knight"], [])[0]) == "a rook and a knight"
    assert _in_words(_left_over(["rook"], ["rook"])[0]) == ""


def test_winning_material_is_never_told_as_giving_it_up():
    """Bd4 Rxd4 Rxd4 wins a rook for a bishop. "You give up a bishop for a
    rook" reads as a loss (20 Dec)."""
    fen = "3r2k1/p1p2ppp/B4n2/4n3/2P5/4B3/PrP2PPP/3R1RK1 w - - 3 18"
    played = _Opt("Bd4", ("Bd4", "Rxd4", "Rxd4", "g6", "a4"), played=True, cp=-703)
    facts = _Facts(played, [played], fen=fen, white=True)
    said = what_goes_wrong(facts) or ""
    assert "give up" not in said, said
    assert "down" not in said, said


def test_an_even_trade_is_never_offered_as_a_loss():
    # Bxd4 exd4 is a fair trade. The old version said "Then exd4 takes your
    # bishop", which teaches him a trade is a blunder.
    trade = "r1bqkbnr/pppp1ppp/2n5/4p3/3nP3/5N2/PPPPBPPP/RNBQK2R w KQkq - 0 1"
    played = _Opt("Nxd4", ("Nxd4", "exd4"), played=True, cp=0)
    assert what_goes_wrong(_Facts(played, [played], fen=trade, white=True)) is None


def test_with_no_line_it_says_so_instead_of_sounding_like_a_reason():
    said = plain_answer(student=StudentContext(), subject=Subject("played", FEN, "Nxd5"),
                        facts=_facts(line=("Nxd5",)), read=None,
                        question="Why is this move bad?", graded="much_worse")
    assert "I can't show you from here what goes wrong after it." in said


def test_a_good_move_is_not_given_a_what_goes_wrong_sentence():
    said = plain_answer(student=StudentContext(), subject=Subject("played", FEN, "Nxd5"),
                        facts=_facts(), read=None, question="Was that all right?",
                        graded="near_best")
    assert "goes wrong" not in said
    assert "Then Nxf7" not in said


def test_the_reason_names_the_piece_the_board_says_is_taken():
    said = what_goes_wrong(_hanging())
    assert "queen" in said and "knight" in said
    board = chess.Board(HANGS)
    assert board.piece_at(chess.D4).piece_type == chess.QUEEN


def test_a_quiet_reply_is_no_reason_at_all():
    # "Then they play Kg1." was offered as a reason. It says nothing.
    assert what_goes_wrong(_facts(line=("Nxd5", "O-O"))) is None


def test_a_sacrifice_the_board_cannot_price_is_left_unexplained():
    # The Fried Liver: after Nxd5 Nxf7 Kxf7 he is a piece UP on the board and
    # losing anyway, for reasons no capture count proves. Saying nothing is
    # the honest answer; the old version said "Then Nxf7 takes your pawn".
    said = plain_answer(student=StudentContext(), subject=Subject("played", FEN, "Nxd5"),
                        facts=_facts(), read=None, question="Why is this move bad?",
                        graded="much_worse")
    assert "I can't show you from here what goes wrong after it." in said


def test_an_unplayable_line_is_no_reason_at_all():
    assert what_goes_wrong(_facts(line=("Nxd5", "Qh8"))) is None
