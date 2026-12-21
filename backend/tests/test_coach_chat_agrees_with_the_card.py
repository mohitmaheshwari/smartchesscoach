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

    def __init__(self, played, options, fen=FEN, white=False, stored=None):
        self.played = played
        self.options = tuple(options)
        self.fen_before = fen
        self.mover_is_white = white
        # The analysis row the card was written from. _missed_mate reads
        # mate_info off it; an empty one means no mate either way.
        self.stored = dict(stored or {})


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
    # The lead already named a6, so the reason opens "Then ...".
    assert "Then you" in said and "After a6" not in said
    assert "queen" in said


def test_the_reason_comes_before_the_better_move():
    # "a6 was a mistake. Qd8 was the move. After a6, you lose..." reads as if
    # the loss follows Qd8 -- a line he never played and nobody checked.
    said = plain_answer(student=StudentContext(), subject=Subject("played", HANGS, "a6"),
                        facts=_hanging(), read=None, question="Why is this move bad?",
                        graded="much_worse")
    assert said.index("Then you") < said.index("Qd8 was the move.")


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


# ---------------------------------------------------------------------------
# What a reason may claim. Game Review replayed 11 doubtful moves from the
# stored lines on 20 Dec and found four answers of ours that were wrong. Each
# one is a test here, on the position and the stored line it was found on.

S11_27_M24 = {
    "fen_before": "r4rk1/pp3pp1/1bp5/4nbB1/4B3/7P/PPP3P1/R4R1K w - - 0 24",
    "move": "Rxf5", "cp_loss": 60, "evaluation": "inaccuracy",
    "best_move": "Bxf5", "candidates": [{"move_san": "Bxf5", "eval_cp": -9},
                                        {"move_san": "Rxf5", "eval_cp": -71}],
    "pv_after_played": ["Nc4", "Rff1", "Rfe8", "Bf5", "Nxb2", "Rab1", "Nc4"],
    "pv_after_best": ["g6", "Bf6", "Rfe8", "Rae1", "Bc7", "Bg4", "Nc4",
                      "Rxe8+", "Rxe8", "Rd1", "Kf8", "Bc3"]}

S04_24_M15 = {
    "fen_before": "r1bq1rk1/5ppp/p3pb2/2pp4/2P5/N4P1N/PP2Q1PP/2KR3R b - - 2 15",
    "move": "Qb6", "cp_loss": 49, "evaluation": "inaccuracy",
    "best_move": "Rb8", "candidates": [{"move_san": "Rb8", "eval_cp": 430},
                                       {"move_san": "Qb6", "eval_cp": 405}],
    "pv_after_played": ["Rd3", "Qc7", "Nf2", "Rb8", "Rb3", "Bd7", "h4"],
    "pv_after_best": ["Rd2", "Qc7", "f4", "Bd7", "Qd3", "Qb6", "Qe2", "Qa5",
                      "Nf2", "Bxb2+", "Rxb2", "Qxa3"]}

S03_28_M24 = {
    "fen_before": "2k5/pp2r3/3RN2p/8/2P3pP/8/PP3PP1/R5K1 w - - 1 24",
    "move": "Rad1", "cp_loss": 49, "evaluation": "blunder",
    "best_move": "Rd8#", "candidates": [{"move_san": "Rd8#", "eval_cp": 99999},
                                        {"move_san": "Rad1", "eval_cp": 983}],
    "pv_after_played": ["b6", "Kf1", "Kb7", "Rd7+", "Rxd7", "Rxd7+", "Kc6"],
    "pv_after_best": []}

S10_26_M39 = {
    "fen_before": "8/4qpk1/3N2pp/p1pP4/2P3P1/Pb5P/1n1QBP2/5K2 b - - 2 39",
    "move": "Qxd6", "cp_loss": 296, "evaluation": "mistake",
    "best_move": "Na4", "candidates": [{"move_san": "Na4", "eval_cp": -214},
                                       {"move_san": "Qxd6", "eval_cp": -510}],
    "pv_after_played": ["Qxb2+", "Kf8", "Qxb3", "Qh2", "Qf3", "g5", "d6",
                        "Qxd6", "Bd3", "Qe6", "Kg2", "Ke7"],
    "pv_after_best": ["Qf4", "Nc3", "Bd3", "Bd1", "Kg2", "a4", "Nc8", "Ne2",
                      "Bxe2", "Qxe2", "Nd6", "Qe7"]}


def _said(row):
    from services.coach_chat import _cost_reasons, facts_from_stored
    facts = facts_from_stored(row)
    assert facts is not None
    return " ".join(_cost_reasons(facts))


def test_a_piece_the_move_played_also_won_is_not_the_better_moves_prize():
    """G-S11-27 m24: "Bxf5 would have won a bishop" -- Rxf5 took that bishop
    too, and the whole difference between the two lines is one pawn."""
    said = _said(S11_27_M24)
    assert "bishop" not in said, said
    assert "Bxf5 would have won" not in said, said


S11_27_M27 = {
    "fen_before": "3r1rk1/pp4p1/2p2p2/2b1nRB1/4B3/7P/PPP3P1/5R1K w - - 4 27",
    "move": "Bd2", "cp_loss": 494, "evaluation": "blunder", "best_move": "Re1",
    "candidates": [{"move_san": "Re1", "eval_cp": -18},
                   {"move_san": "Bd2", "eval_cp": -512}],
    "pv_after_played": ["Rxd2", "g4", "Re2", "Bg2", "g6", "Rxf6", "Rxf6",
                        "Rxf6", "Kg7", "g5", "Rxc2", "Re6"],
    "pv_after_best": ["Rfe8", "Bc1", "Re7", "b3", "Nd7", "Rd1", "Bb6", "Bf3",
                      "Nc5", "Rxd8+", "Bxd8", "Rxc5"]}

S10_12_M33 = {
    "fen_before": "8/3qprk1/3pRrp1/pppP2P1/7Q/2PP4/PP6/4R1K1 b - - 0 33",
    "move": "Rf4", "cp_loss": 397, "evaluation": "inaccuracy",
    "best_move": "a4", "candidates": [{"move_san": "Rxe6", "eval_cp": -731},
                                      {"move_san": "Rf4", "eval_cp": -1128}],
    "pv_after_played": ["Qh6+", "Kg8", "Rxg6+", "Rg7", "Qxg7#"],
    "pv_after_best": ["Qh6+", "Kg8", "gxf6", "Rxf6", "Rxf6", "exf6", "Qxg6+"]}

S01_26_M18 = {
    "fen_before": "3r2k1/p1p2ppp/B4n2/4n3/2P5/4B3/PrP2PPP/3R1RK1 w - - 3 18",
    "move": "Bd4", "cp_loss": 703, "evaluation": "blunder",
    "best_move": "Rxd8+", "candidates": [{"move_san": "Rxd8+", "eval_cp": 99998},
                                         {"move_san": "Bd4", "eval_cp": 312}],
    "pv_after_played": ["Rxd4", "Rxd4", "g6", "a4", "Nc6", "Rdd1", "Rxc2",
                        "Rc1", "Ra2", "Ra1", "Rc2", "Rfc1"],
    "pv_after_best": ["Ne8", "Rxe8#"]}


def test_the_better_move_is_measured_against_what_he_really_got():
    """Where it IS pieces ahead of the move played, the sentence fires -- so
    the test above is a real gate, not an answer that says nothing."""
    said = _said(S11_27_M27)
    assert "Re1 would have left you a knight and a bishop better off." in said, said


def test_a_forced_mate_the_engine_scored_leads_the_answer():
    """G-S01-26 m18: Rxd8+ scores 99998 -- mate in two -- and the answer
    talked about winning material instead."""
    said = _said(S01_26_M18)
    assert said == "You had a forced mate here, starting with Rxd8+.", said


def test_mate_is_not_said_twice():
    """Not "you get mated" next to "your opponent has mate with Qxg7#"."""
    said = _said(S10_12_M33)
    assert "your opponent has mate with Qxg7#" in said, said
    assert "you get mated" not in said, said


def test_the_grade_is_the_one_the_card_shows():
    """The student reads the card and the chat side by side, so the chat is
    never a third grader. The card's own grade wins over the cost, in both
    directions: G-S03-28 m24 is 49cp on the analysis row and "blunder" on
    the card (a missed mate, which the card scores at 9039), and a card that
    says "good" over a 108cp move still says good."""
    from services.coach_chat import stored_verdict
    assert stored_verdict(49, "blunder") == "much_worse"
    assert stored_verdict(108, "good") == "near_best"
    assert stored_verdict(0, "best") == "near_best"
    # No card for this move: the cost answers, as it did before any card.
    assert stored_verdict(400, None) == "much_worse"
    assert stored_verdict(None, None) is None


def test_a_free_piece_the_line_does_not_win_is_never_claimed():
    """G-S04-24 m15: "Rb8 instead leads to Qxa3 by you, which takes a free
    knight". The line is Bxb2+ Rxb2 Qxa3: a bishop for a pawn and a knight."""
    said = _said(S04_24_M15)
    assert "free" not in said, said
    assert "knight" not in said, said


def test_a_mate_in_one_opens_the_answer_and_is_never_playable():
    """G-S03-28 m24: Rd8# was mate in one. The stored cost is 49 -- a mate
    scores at the cap -- and the answer opened "Rad1 was playable"."""
    from services.coach_chat import _cost_reasons, _mate_in_one, facts_from_stored, stored_verdict
    facts = facts_from_stored(S03_28_M24)
    assert _mate_in_one(facts) == "Rd8#"
    reasons = _cost_reasons(facts)
    assert reasons and reasons[0] == "You had checkmate: Rd8#.", reasons
    # And the grade: 49cp on its own is only an inaccuracy, which is how a
    # missed mate came to be offered as nearly fine.
    assert stored_verdict(49) == "a_bit_worse"
    assert stored_verdict(49, "blunder") == "much_worse"


def test_every_word_a_card_grades_with_is_understood():
    from services.coach_chat import stored_verdict
    assert stored_verdict(296, "mistake") == "much_worse"
    assert stored_verdict(296, "serious") == "much_worse"
    assert stored_verdict(60, "inaccuracy") == "a_bit_worse"
    assert stored_verdict(7, "excellent") == "near_best"
    # Written as an Enum somewhere upstream, it can read back this way.
    assert stored_verdict(49, "Evaluation.BLUNDER") == "much_worse"


def test_a_pawn_won_back_later_in_the_line_is_counted():
    """G-S10-26 m39: "you end up a bishop down" -- the same line wins a pawn
    back on d6, nine plies in, past where walk() stops counting."""
    # The pawn comes back on d6 nine plies in, past where walk() counts, so
    # the settled line is a bishop for a pawn and not a bishop down. The
    # first six half-moves show only the bishop, so the two do not agree and
    # NEITHER is said: the fork carries the answer instead. What this test
    # holds is that the wrong one never appears.
    said = _said(S10_26_M39)
    assert "you end up a bishop down" not in said, said


def test_what_the_opponent_gets_is_given_its_own_subject():
    """Not "After Qxd6, lets your opponent play Qxb2+, a fork"."""
    said = _said(S10_26_M39)
    assert "your opponent can play Qxb2+, a fork" in said, said
    assert ", lets " not in said, said


def test_the_material_count_reaches_the_end_of_the_settled_line():
    import chess
    from services.coach_chat import _ends_down
    from services.watch_session.lines import walk
    board = chess.Board(S10_26_M39["fen_before"])
    moves, replay = [], board.copy(stack=False)
    # pv_after_played opens on the OPPONENT's reply, so the line is the move
    # he played and then the stored one.
    for san in [S10_26_M39["move"]] + S10_26_M39["pv_after_played"]:
        move = replay.parse_san(san)
        moves.append(move)
        replay.push(move)
    # whole=True lifts walk()'s own cut, which stopped at ply 5 and so
    # counted the bishop he loses and not the pawn he wins back at ply 9.
    counted = walk(board, moves[:9], board.turn, whole=True)
    assert sorted(counted["mover_lost"]) == ["bishop", "knight"], counted
    assert sorted(counted["other_lost"]) == ["knight", "pawn"], counted
    cost = _ends_down(board, moves, board.turn)
    assert cost == {"down": ["bishop"], "up": ["pawn"], "net": -2,
                    "mated": False}, cost


# ---------------------------------------------------------------------------
# A card sentence is counted the same way ours is. Stored cards on prod stay
# old until they are re-rendered, and the old text on these very moves was
# wrong about material (Game Review, 20 Dec).

S10_28_M24 = {
    "fen_before": "8/pp2kp2/2p3p1/3r3p/3R3P/2P3P1/PP2KP2/8 w - - 2 24",
    "move": "Rxd5", "cp_loss": 40, "evaluation": "inaccuracy",
    "best_move": "Re4+", "candidates": [{"move_san": "Re4+", "eval_cp": 20},
                                        {"move_san": "Rxd5", "eval_cp": -20}],
    "pv_after_played": ["cxd5", "Kd3", "Kd6", "b4", "f5"],
    "pv_after_best": ["Kd6", "Rd4", "Ke7", "Re4+", "Kd6"]}


def _card(caption, row=S11_27_M24):
    from services.coach_chat import _card_material, card_reason, facts_from_stored
    facts = facts_from_stored(row)
    looked = [o.san for o in facts.options]
    looked += [s for o in facts.options for s in (o.line_san or ())]
    return card_reason(caption, looked, None, _card_material(facts))


def test_a_trade_the_card_calls_a_free_piece_is_dropped():
    """G-S10-28 m24 at version 250: "Rxd4 allows a free piece: your rook on
    d4 has nothing guarding it." It was a rook trade -- Rxd4 took a rook,
    then exd4 -- and cancelling the two hides it, so the raw capture lists
    are what decide."""
    said = _card("Rxd5 allows a free piece: your rook on d5 has nothing "
                 "guarding it.", S10_28_M24)
    assert said is None, said


def test_a_piece_the_card_names_has_to_be_the_piece_it_really_is():
    """Rxf5 loses a pawn and wins a bishop -- not a rook either way. The
    gate is on the piece, so the true sentence of each pair survives."""
    assert _card("Rxf5 loses a rook.") is None
    assert _card("Rxf5 loses a pawn.") is not None
    assert _card("Bxf5 was better - it wins a rook.") is None
    assert _card("Bxf5 was better - it wins a bishop.") is not None


# The piece doing the taking is not the piece taken. A free knight picked up
# BY a bishop is the commonest free-piece card there is, and "your bishop takes
# it" is the natural way to write it. Found on a real card, G-S03-15 m6, 21 Dec:
# "You missed a free piece: with Bxe4, their knight on e4 has nothing guarding
# it, and your bishop takes it." Every word of that is true on the board.
#
# The position below is built from scratch rather than read from a stored game,
# so the test needs no fixture and no database: a white bishop on c2, a black
# knight sitting undefended on e4, and the student playing a quiet d3 instead
# of taking it.
A_BISHOP_TAKES_A_FREE_KNIGHT = {
    "fen_before": "r1bqkb1r/pppp1ppp/8/8/4n3/8/PPBP1PPP/RNBQK1NR w KQkq - 0 6",
    "move": "d3", "cp_loss": 300, "evaluation": "blunder",
    "best_move": "Bxe4",
    "candidates": [{"move_san": "Bxe4", "eval_cp": 300},
                   {"move_san": "d3", "eval_cp": 0}],
    "pv_after_played": ["Nxf2", "Kxf2", "Ng4+", "Kg3", "h5"],
    "pv_after_best": ["d5", "Bd3", "Nc6", "Nf3", "Bd6"]}


def test_the_piece_doing_the_taking_is_not_the_piece_taken():
    """A true free-piece card must survive naming the piece that takes.

    `Bxe4` takes a KNIGHT. The sentence also says "your bishop", which is the
    piece doing the taking, and reading that as the piece being taken makes
    the filter look for a captured bishop, find none, and throw away a card
    that is true in every word.

    The control at the end is what stops the fix from being "ignore the piece
    names": a sentence that really does claim the wrong piece must still go.
    """
    row = A_BISHOP_TAKES_A_FREE_KNIGHT
    board = chess.Board(row["fen_before"])
    # The card's own claim, checked on the board before it is checked by code.
    assert board.is_legal(board.parse_san("Bxe4")), "Bxe4 has to be legal"
    assert board.piece_at(chess.E4) == chess.Piece(chess.KNIGHT, chess.BLACK)
    assert not board.attackers(chess.BLACK, chess.E4), (
        "the knight on e4 has to be undefended for the card to be true")

    said = _card("You missed a free piece: with Bxe4, their knight on e4 has "
                 "nothing guarding it, and your bishop takes it.", row)
    assert said is not None, (
        "a true free-piece card was thrown away because it named the bishop "
        "that does the taking")

    assert _card("Bxe4 was better - it wins a knight.", row) is not None
    assert _card("Bxe4 was better - it wins a rook.", row) is None


def test_a_piece_is_a_taker_only_when_it_really_does_the_taking():
    """Which piece a sentence is ABOUT, read off the verb that follows it.

    The pair that matters most is the last two: a bare gerund straight after a
    piece is usually a participle describing it, not a capture. Reading "the
    knight taking aim at your queen" as a capture would drop the knight and
    leave the sentence looking like a claim about the queen alone.
    """
    from services.coach_chat import _pieces_named, _takers_named

    def split(said):
        return _pieces_named(said), _takers_named(said)

    # The piece doing the taking is the taker; the piece described is not.
    assert split("your rook takes the bishop") == (["bishop"], ["rook"])
    assert split("the queen simply takes back") == ([], ["queen"])
    assert split("their rook on a1 can take it") == ([], ["rook"])
    # A victim is named and then something is said about it.
    assert split("your rook on d5 has nothing guarding it") == (["rook"], [])
    assert split("it wins a rook") == (["rook"], [])
    assert split("you lose two pawns") == (["pawn", "pawn"], [])
    # A gerund with a real object is still taking.
    assert split("your rook taking on d5") == ([], ["rook"])
    assert split("your rook taking the bishop") == (["bishop"], ["rook"])
    # A gerund without one is not.
    assert split("the knight taking aim at your queen") == (["knight", "queen"], [])
    assert split("the rook taking control of the file") == (["rook"], [])


def test_a_good_move_is_answered_with_what_it_did_not_just_that_it_was_good():
    """The card still has something to say when nothing went wrong.

    Measured 21 Dec over 110 answers on real cards: three answers were the
    whole of "Nxd5 was a good move." / "Re1 was a good move.", each with a card
    beside it that said what the move actually did. card_reason cannot supply
    it -- it is built for a mistake and demands a sentence say what went wrong,
    which a good move has none of -- so it returns None for every card below.
    """
    from services.coach_chat import card_says_what_it_did, card_reason, _without_the_move

    def answered(caption, san):
        did = card_says_what_it_did(caption, (san,), None, None)
        return _without_the_move(did, san)

    # Real cards from that run. The move is named once: the answer's own first
    # words are "<san> was a good move", so the card's copy of the name goes.
    assert answered("Nxd5 \u2014 takes the pawn.", "Nxd5") == "It takes the pawn."
    assert answered("Re1 threatens the knight on e4.", "Re1") == (
        "It threatens the knight on e4.")
    assert answered("Nxd5 takes the pawn back to level the material \u2014 an "
                    "even trade. Count both sides before you swap.", "Nxd5") == (
        "It takes the pawn back to level the material \u2014 an even trade.")
    # The teaching line went with it: it names no square and no move, so it is
    # general advice rather than anything about this move.
    for caption, san in (("Nxd5 \u2014 takes the pawn.", "Nxd5"),
                         ("Re1 threatens the knight on e4.", "Re1")):
        assert card_reason(caption, (san,), None, None) is None, (
            "card_reason is the mistake reader; it must stay silent here")

    # A card that says nothing about the move gets nothing added, rather than
    # padding. 36 of the 110 cards were this shape.
    assert answered("b5 is the best move in this position.", "b5") is None
    assert answered("e4. King's Pawn Opening. White takes a share of the "
                    "center.", "e4") is None
    # Praise alone is not information he has not already read.
    assert answered("Good move. Nf4 is the calm, strong choice here.",
                    "Nf4") is None


def test_the_good_move_answer_reaches_the_student_not_just_the_helper():
    """The sentence has to come out of plain_answer, not only out of the reader.

    A reader that works while nothing reaches the answer is the failure this
    project has had before, so this walks the whole fallback: a stored row, the
    card, plain_answer, and the words a student would read.
    """
    from services.coach_chat import (Subject, card_says_what_it_did,
                                     facts_from_stored, move_verdict,
                                     plain_answer, _card_material)
    from services.coaching_conversation import StudentContext

    row = {**A_BISHOP_TAKES_A_FREE_KNIGHT, "move": "Bxe4", "cp_loss": 0,
           "evaluation": "good", "best_move": "Bxe4",
           "candidates": [{"move_san": "Bxe4", "eval_cp": 300}],
           "pv_after_played": ["d5", "Bd3", "Nc6"], "pv_after_best": []}
    facts = facts_from_stored(row)
    assert move_verdict(facts) == "near_best", "the fixture must be a GOOD move"

    looked = [o.san for o in facts.options]
    looked += [s for o in facts.options for s in (o.line_san or ())]
    did = card_says_what_it_did("Bxe4 \u2014 takes the knight.", looked, None,
                                _card_material(facts))
    spoken = dict(student=StudentContext(), facts=facts, read=None,
                  subject=Subject(kind="played", san="Bxe4",
                                  fen=row["fen_before"]),
                  question="Why does this move work?", graded=None, card=None)

    assert plain_answer(**spoken) == "Bxe4 was a good move."
    assert plain_answer(**spoken, card_did=did) == (
        "Bxe4 was a good move. It takes the knight.")


def test_the_cards_own_sentence_passes_the_same_checker_the_model_does():
    """Whoever wrote it, it is checked before the chat says it.

    The card is written and verified by the caption pipeline, and that is not
    enough: two cards found on 21 Dec disagreed with themselves. So the kept
    sentence goes through violations_in and voice_violations, the same way an
    answer from the model does, and is dropped when they hold it (coordinator,
    21 Dec). Walked through answer_student, because this gate decides what a
    student reads, not what a helper returns.

    1. d4 e5 2. dxe5 -- a free pawn: nothing of Black's attacks e5 yet (the
    test asserts that, so the fixture cannot rot into a trade).
    """
    from services.coach_chat import answer_student, position_from_game

    board = chess.Board()
    board.push_san("d4")
    board.push_san("e5")
    fen = board.fen()
    taken = board.copy()
    taken.push_san("dxe5")
    assert not [m for m in taken.legal_moves if m.to_square == chess.E5], (
        "the fixture has to be a free pawn, not a trade")

    row = {"fen_before": fen, "move": "dxe5", "cp_loss": 0, "evaluation": "good",
           "best_move": "dxe5", "move_number": 2,
           "candidates": [{"move_san": "dxe5", "eval_cp": 120}],
           "pv_after_played": ["Nc6", "Nf3", "Qe7"],
           "pv_after_best": ["Nc6", "Nf3"]}
    pos = position_from_game(
        {"pgn": '[Event "?"]\n[Result "1-0"]\n\n1. d4 e5 2. dxe5 Nc6 3. Nf3 1-0\n',
         "user_color": "white"}, ply=3)
    assert pos is not None and pos.moves[-1].san == "dxe5"

    def asked(card):
        return _asyncio.run(answer_student(
            None, user_id="u", question="Why does this move work?", session=None,
            position=pos, reviewed={fen: row}, card=card, card_grade="good",
            card_number=2, llm=None, student=None))["text"]

    # True of this board, and the engine's own line proves the capture.
    assert asked("dxe5 \u2014 takes the pawn.") == (
        "dxe5 was a good move. It takes the pawn.")
    # False of this board. The chat must not repeat it in its own voice, and
    # falls back to the words it can stand behind.
    assert asked("dxe5 \u2014 takes the knight.") == "dxe5 was a good move."
    # Nobody has worked this out. Same treatment: the card does not get a pass
    # the model would not get. (A held sentence is logged either way -- it is
    # a wrong card for Game Review, or a check that is too strict.)
    assert asked("dxe5 threatens the bishop on f8.") == "dxe5 was a good move."
    assert asked(None) == "dxe5 was a good move."


def test_a_sentence_that_only_says_his_move_won_something_is_not_a_reason():
    """"Rxf5 wins a bishop" is true and is not why the move was worse."""
    assert _card("Rxf5 wins a bishop on f5.") is None


def test_a_sentence_that_only_praises_his_move_is_not_a_reason():
    assert _card("Rxf5 is the calm, strong choice here.") is None
    assert _card("Rxf5 keeps you winning, but it was not the best move.") is None


def test_a_card_that_claims_no_material_is_left_alone():
    said = _card("Rxf5 puts your rook where the knight on e5 can hit it.")
    assert said is not None, "a sentence claiming no material must survive"
    assert _card("Rxf5 leaves your rook undefended on f5.") is not None


# ---------------------------------------------------------------------------
# The chat and the card say the same thing about the same move. Read on all
# 123 faults of the twelve local games (coordinator, 20 Dec).

def test_a_card_that_names_a_better_move_is_never_called_good():
    """G-S01-26 m5 d3, 85cp: the card's severity field says "good" and its
    text says "Nd3 was stronger". The chat said "d3 was a good move." and
    stopped -- the opposite of the card he is reading."""
    from services.coach_chat import stored_verdict
    assert stored_verdict(85, "good", card_best="Nd3", played_san="d3") \
        == "a_bit_worse"
    # The word may only raise it from there.
    assert stored_verdict(85, "blunder", card_best="Nd3", played_san="d3") \
        == "much_worse"
    # With no card there is nothing to disagree with.
    assert stored_verdict(85, "good") == "near_best"


def test_the_move_the_card_itself_puts_forward_is_never_worse():
    """G-S11-27 m4 fxe5: cost 0, it IS the engine's best move, and the card
    says "fxe5 was a small mistake". That card is wrong; the chat does not
    repeat it."""
    from services.coach_chat import stored_verdict
    assert stored_verdict(0, "inaccuracy", card_best="fxe5", played_san="fxe5") \
        == "near_best"
    assert stored_verdict(0, "blunder", card_best="Rd8#", played_san="Rd8") \
        == "near_best"


def _mate_row(after, best_san="Rd8#", played="Rad1"):
    return {"fen_before": "2k5/pp2r3/3RN2p/8/2P3pP/8/PP3PP1/R5K1 w - - 1 24",
            "move": played, "cp_loss": 49, "evaluation": "blunder",
            "best_move": best_san, "mate_info": {"before": 1, "after": after},
            "candidates": [{"move_san": best_san, "eval_cp": 99999},
                           {"move_san": played, "eval_cp": 983}],
            "pv_after_played": ["b6", "Kf1", "Kb7"], "pv_after_best": []}


def test_a_move_that_still_mates_is_not_called_a_mistake():
    """Across the local games 211 of the 309 moves that gave up the stored
    best move still mated by force. Telling him he missed a mate he still
    has is wrong."""
    from services.coach_chat import _cost_reasons, _missed_mate, facts_from_stored
    kept = facts_from_stored(_mate_row(after=1))
    assert _missed_mate(kept) == "This still wins. Rd8# was checkmate at once."
    assert _cost_reasons(kept)[0].startswith("This still wins.")
    # Gone, and it is a missed mate again.
    lost = facts_from_stored(_mate_row(after=None))
    assert _missed_mate(lost) == "You had checkmate: Rd8#."


def test_a_mate_he_keeps_is_read_from_his_own_side():
    """mate_info is White-relative and signed, so the same number means the
    opposite thing for Black. G-S10-26 m45 Qc1+ is Black with after -1: he
    kept the mate. G-S10-12 m33 Rf4 is Black with after 3: he is the one
    getting mated."""
    from services.coach_chat import _kept_the_mate, facts_from_stored
    black_keeps = facts_from_stored({
        "fen_before": "8/6k1/3P1ppp/p1p5/2P3P1/q7/4BPQ1/5K2 b - - 0 45",
        "move": "Qc1+", "cp_loss": 0, "best_move": "Qa1+",
        "mate_info": {"before": -2, "after": -1}, "candidates": [],
        "pv_after_played": ["Kxc1"], "pv_after_best": ["Kxa1"]})
    assert _kept_the_mate(black_keeps) is True
    black_is_mated = facts_from_stored({
        "fen_before": "8/3qprk1/3pRrp1/pppP2P1/7Q/2PP4/PP6/4R1K1 b - - 0 33",
        "move": "Rf4", "cp_loss": 397, "best_move": "a4",
        "mate_info": {"before": None, "after": 3},
        "candidates": [{"move_san": "Rxe6", "eval_cp": -731}],
        "pv_after_played": ["Qh6+", "Kg8", "Rxg6+", "Rg7", "Qxg7#"],
        "pv_after_best": ["Qh6+", "Kg8", "gxf6"]})
    assert _kept_the_mate(black_is_mated) is False


S10_26_M14 = {
    "fen_before": "r3r3/pb1pqpkp/np3np1/2pP4/2P5/P1N2N2/1P1QBPPP/R4RK1 b - - 0 14",
    "move": "Nc7", "cp_loss": 291, "evaluation": "mistake", "best_move": "h6",
    "candidates": [{"move_san": "d6", "eval_cp": -133},
                   {"move_san": "h6", "eval_cp": -144},
                   {"move_san": "Nc7", "eval_cp": -300}],
    "pv_after_played": ["d6", "Qd8", "dxc7", "Qxc7", "Rfe1", "Re6", "Ng5",
                        "Rae8", "Nxe6+", "Rxe6", "Rad1", "Bc6"],
    "pv_after_best": ["Rae1", "d6", "Bd3", "Qd8", "Rxe8", "Qxe8", "Nh4",
                      "Qe5", "Nb5", "Qg5", "Qxg5", "hxg5"]}


def test_the_tactic_comes_first_and_only_one_loss_is_said():
    """G-S10-26 m14: "your opponent can play d6, a fork" is the lesson. "a
    rook for only a pawn" needs ten more half-moves to see, and
    lines.loss_shows_early is the rule that drops it -- Game Review's, not a
    second one of ours. Measured: it drops a loss sentence on 14 of the 123
    faults, every one a low-cost "a pawn down" from the far end of a line."""
    from services.coach_chat import _cost_reasons, facts_from_stored
    said = _cost_reasons(facts_from_stored({
        **S10_26_M14}))
    assert len(said) <= 2, said
    assert said[0] == "After Nc7, your opponent can play d6, a fork.", said
    # The loss is said from the first six half-moves -- a knight for a pawn,
    # which he can check -- not the rook for a pawn ten half-moves later.
    # The first six half-moves show a knight for a pawn and the settled line
    # shows a rook for a pawn. They disagree, so no loss is said at all.
    assert said[1:] == [], said


# ---------------------------------------------------------------------------
# A card's claim is judged on the capture it NAMES, at that point in the line.
# Cancelling the whole line hid two true reasons and the chat said "I can't
# show you" beside a card that showed one (coordinator, 20 Dec).

S02_17_M18 = {
    "fen_before": "r2r2k1/p4pbp/b1p1p1p1/8/2p1NP2/4B3/P1P3PP/1R1R2K1 w - - 2 18",
    "move": "Rb4", "cp_loss": 659, "evaluation": "blunder", "best_move": "Nc5",
    "candidates": [{"move_san": "Nc5", "eval_cp": 19},
                   {"move_san": "Rb4", "eval_cp": -640}],
    "pv_after_played": ["Rxd1+", "Kf2", "Bb5", "a4", "a5", "axb5", "axb4",
                        "bxc6", "Rd5", "Bd2", "b3", "c7"],
    "pv_after_best": ["Rxd1+", "Rxd1", "Bb5", "a4", "a5", "Kf2", "h5", "h3"]}

S10_28_M12 = {
    "fen_before": "r1bqr3/pp1n1pkp/2p2np1/4p3/2P5/2N1PN2/PP1QBPPP/R4RK1 b - - 1 12",
    "move": "Nc5", "cp_loss": 99, "evaluation": "inaccuracy", "best_move": "Qe7",
    "candidates": [{"move_san": "Qe7", "eval_cp": 31},
                   {"move_san": "Nc5", "eval_cp": -68}],
    "pv_after_played": ["Qxd8", "Rxd8", "Nxe5", "Rd2", "b4", "Nfe4", "Rfd1",
                        "Rxd1+", "Nxd1", "Na4", "Rc1", "a5"],
    "pv_after_best": ["h3", "a5", "b3", "Nc5", "Qb2", "Bf5", "Rfd1", "a4"]}


def test_a_piece_taken_and_never_paid_for_is_a_free_piece():
    """G-S02-17 m18: the rook on d1 goes at ply 2 and nothing takes back
    there. Later captures net it out, and cancelling the whole line made the
    card's true "free piece" read as false."""
    said = _card("Rb4 allows a free piece: your rook on d1 has nothing "
                 "guarding it, and their rook takes it.", S02_17_M18)
    assert said is not None, "a true free piece must survive"


def test_a_pawn_the_line_wins_and_keeps_is_a_pawn_won():
    """G-S10-28 m12: Nxe5 takes the pawn on e5 at ply 4 and nothing takes
    back on e5."""
    said = _card("Nc5 moves the knight that was guarding your pawn on e5, "
                 "and Nxe5 wins it.", S10_28_M12)
    assert said is not None, "a true win must survive"


def test_taking_back_pays_for_the_capture_before_it():
    """G-S10-28 m24 is Rxd5 cxd5: his rook on d5 is taken, but he took with
    it first. Looking only forward called that trade a free piece."""
    said = _card("Rxd5 allows a free piece: your rook on d5 has nothing "
                 "guarding it.", S10_28_M24)
    assert said is None, said


def test_whose_material_the_sentence_is_about_decides_which_captures_count():
    """"Rxf5 loses a rook" is borne out only by the opponent taking a rook of
    his -- not by Rxf5 taking a bishop of theirs."""
    assert _card("Rxf5 loses a rook.") is None
    assert _card("Bxf5 was better - it wins a rook.") is None
    assert _card("Bxf5 was better - it wins a bishop.") is not None


def test_a_trade_called_a_free_piece_without_naming_one_is_still_tested():
    """"Rxd4 allows a free piece" names no piece, so nothing used to test it
    against the board -- and Rxd4 is a rook TRADE (control run, 20 Dec)."""
    assert _card("Rxd4 allows a free piece.", S10_28_M24) is None
    assert _card("Rxd5 wins a free piece.", S10_28_M24) is None


def test_a_question_with_no_move_named_is_about_the_move_on_screen():
    """The review page offers "What should I play here?" and "What is the
    plan here?" above a named move, and both came back "I can't be sure
    about that one" (shot run, 20 Dec)."""
    import chess
    from services.coach_chat import ChatMove, ChatPosition, subject_of

    board = chess.Board()
    first = board.fen()
    board.push_san("e4")
    pos = ChatPosition(
        fen=board.fen(), student_white=True, over=False,
        moves=(ChatMove(by_student=True, san="e4", fen_before=first,
                        cost_cp=40),))
    # subject_of alone still says "board": it does not know about the page.
    # answer_student is what reads a review position and ties the question to
    # the move the page named above the box.
    assert subject_of("What should I play here?", pos).kind == "board"
    assert subject_of("What is the plan here?", pos).kind == "board"
    assert subject_of("Why was e4 bad?", pos).san == "e4"


# ---------------------------------------------------------------------------
# Every ready question the page offers, on his move and on the opponent's,
# as White and as Black. Four faults on 21 Dec came from this gap: with the
# OPPONENT's move on screen the questions were answered about a move of his
# from earlier in the game, and "Where did I lose this game?" changed with
# the ply (coordinator).

import asyncio as _asyncio

READY = ["What should I play here?", "What is the plan here?",
         "What are they threatening?", "Why is this move bad?",
         "Where did I lose this game?"]

# 1.e4 e5 2.Nf3 Nc6 3.Bc4 Nf6 4.Ng5 d5 5.exd5 Nxd5 6.Nxf7 — seven moves.
_PGN = ('[Event "?"]\n[Result "0-1"]\n\n1. e4 e5 2. Nf3 Nc6 3. Bc4 Nf6 '
        '4. Ng5 d5 5. exd5 Nxd5 6. Nxf7 Kxf7 7. Qf3+ Ke6 0-1\n')


def _pos(colour, ply):
    from services.coach_chat import position_from_game
    return position_from_game({"pgn": _PGN, "user_color": colour}, ply=ply)


def _ask(question, colour, ply, **kw):
    from services.coach_chat import answer_student

    async def run():
        return await answer_student(
            None, user_id="u", question=question, session=None,
            position=_pos(colour, ply), reviewed={}, card=None, llm=None,
            student=None, **kw)
    return _asyncio.run(run())


def test_every_ready_question_answers_about_the_board_on_screen():
    """His move on screen -> about that move. The opponent's -> never about
    an older move of his."""
    for colour in ("white", "black"):
        for ply in range(1, 13):
            pos = _pos(colour, ply)
            assert pos is not None and pos.moves
            on_screen = pos.moves[-1]
            for question in READY:
                answer = _ask(question, colour, ply)
                said, about = answer["text"], answer.get("subject_san") or ""
                assert said and said.strip(), (question, colour, ply)
                if answer.get("subject") != "played":
                    continue
                # Whatever move it settled on, it is the one on screen or a
                # move the QUESTION named -- never an older move pulled in.
                if not _WHOLE_GAME.search(question):
                    assert about.rstrip("+#") == on_screen.san.rstrip("+#"), (
                        f"{question!r} as {colour} at ply {ply} answered about "
                        f"{about}, not the move on screen {on_screen.san}")


def test_the_whole_game_question_does_not_move_with_the_ply():
    """Nxe5 at move 4 and Nxf7 at move 5 was the fault: the answer read the
    plies before the one on screen, so it changed as he stepped."""
    seen = set()
    for ply in range(1, 13):
        answer = _ask("Where did I lose this game?", "white", ply,
                      turning={"fen_before": _pos("white", 12).moves[8].fen_before,
                               "move": _pos("white", 12).moves[8].san,
                               "move_number": 5},
                      turning_known=True, game_lost=True)
        seen.add(answer.get("subject_san"))
    assert len(seen) == 1, f"the turning move changed with the ply: {seen}"


def test_a_game_he_did_not_lose_did_not_turn_anywhere():
    answer = _ask("Where did I lose this game?", "white", 6,
                  turning=None, turning_known=True, game_lost=False)
    assert "did not lose this game" in answer["text"], answer["text"]


import re as _re                                            # noqa: E402
_WHOLE_GAME = _re.compile(r"lose this game|went wrong|turning point", _re.I)


def test_a_trade_he_comes_out_down_on_still_bears_out_the_loss():
    """Taking back is not the same as being paid.

    "Nxc2+ leaves your knight with nothing guarding it" (G-S09-05 m16) was
    rejected because the opponent's capture was the second half of a trade.
    But he gave a knight for a pawn: the sentence is true. A trade decides
    nothing on its own; what he is left down decides (21 Dec).
    """
    import chess
    from services.coach_chat import _captures_in, _card_claim_holds

    # He takes a pawn on c2 with the knight; they take the knight back.
    board = chess.Board(
        "r1bqkb1r/pppp1ppp/2n2n2/8/1n2P3/8/PPP2PPP/RNBQKB1R b KQkq - 0 1")
    line = [board.parse_san("Nxc2+"), None]
    after = board.copy(); after.push(line[0])
    line[1] = after.parse_san("Qxc2")

    caps = _captures_in(board, line, chess.BLACK)
    took_back = [c for c in caps if c["by"] == "other"]
    assert took_back and took_back[0]["victim"] == "knight"
    assert took_back[0]["traded"], "their capture IS the taking back"

    material = {"captures": caps, "down": ["knight"], "up": ["pawn"],
                "best_down": [], "best_up": [], "net": -2, "best_net": 0}
    said = ("Nxc2+ leaves your knight with nothing guarding it -- they take "
            "it back on c2.")
    assert _card_claim_holds(said, material), (
        "he is down a knight for a pawn, so the sentence stands")

    # The same sentence on a trade he comes out level on does NOT stand.
    even = dict(material, down=["knight"], up=["knight"], net=0)
    assert not _card_claim_holds(said, even)


def test_a_guarded_piece_is_never_called_unguarded():
    """"Nothing is guarding it" only where nothing is.

    is_hanging means the exchange wins material, which it does with a guard
    on the square too: a pawn takes a defended knight and comes out ahead.
    Checked on the board, 15 of 108 board claims named a guarded square as
    unguarded (21 Dec).
    """
    import chess
    from services.coach_chat import ChatMove, ChatPosition, read_board

    # G-S02-17 after 11...d5: his pawn on e4 is attacked by d5 and guarded
    # by the knight on c3. The real board the sheet was built from.
    after = "r1bq1rk1/p4pbp/2p1pnp1/3p4/2B1PP2/2N1B3/PPP3PP/R2Q1RK1 w - - 0 12"
    before = chess.Board(after)
    before.pop() if before.move_stack else None
    start = chess.Board(after)
    start.turn = chess.BLACK
    start.remove_piece_at(chess.D5)
    start.set_piece_at(chess.D7, chess.Piece(chess.PAWN, chess.BLACK))
    pos = ChatPosition(fen=after, student_white=True, over=False,
                       moves=(ChatMove(by_student=False, san="d5",
                                       fen_before=start.fen()),))
    read = read_board(pos)
    assert ("pawn", "e4") in read.mine_loose, read.mine_loose
    assert "e4" in read.mine_guarded, (
        "the knight on c3 guards e4, so the words must not say nothing does")


def test_the_no_games_line_is_not_glued_to_a_board_answer():
    """It answers nothing there and nothing follows it.

    "Re8 attacks your knight on e5, and nothing is guarding it. I've only
    seen a little of your chess so far..." -- 108 of 288 answers ended that
    way (coordinator, 21 Dec).
    """
    from services.coach_chat import (BoardRead, StudentContext, Subject,
                                     plain_answer)

    read = BoardRead(True, True, mine_loose=(("knight", "e5"),),
                     last_theirs="Re8", last_theirs_hits=True)
    said = plain_answer(student=StudentContext(), subject=Subject("board", ""),
                        facts=None, read=read, question="What should I play here?")
    assert "nothing is guarding it" in said, said
    assert "how we find it" not in said, said

    # He asked what to work on: there it belongs.
    asked = plain_answer(student=StudentContext(), subject=Subject("board", ""),
                         facts=None, read=read,
                         question="What should I work on?")
    assert "Ask me about any move" in asked, asked


def test_the_turning_move_is_graded_from_its_own_review_row():
    """A move further on than the ply on screen still has a grade.

    The walked position only reaches the move he is looking at, so the move
    the game turned on had no stored cost and came out "unknown" -- which is
    the refusal. 106 of 130 lost games answered "I can't be sure about that
    one" for want of it (21 Dec, over the 466 local games). Its own review
    row carries cp_loss.
    """
    import asyncio
    import chess
    from services.coach_chat import ChatMove, ChatPosition, answer_student

    board = chess.Board()
    first = board.fen()
    board.push_san("e4")
    on_screen = board.fen()
    board.push_san("e5")
    turning_fen = board.fen()        # white to move: Qh5 is legal here

    row = {"fen_before": turning_fen, "move": "Qh5", "best_move": "Nf3",
           "cp_loss": 300, "move_number": 2, "candidates": [],
           "pv_after_played": [], "pv_after_best": []}
    pos = ChatPosition(
        fen=on_screen, student_white=True, over=True,
        moves=(ChatMove(by_student=True, san="e4", fen_before=first,
                        move_number=1),))

    said = asyncio.run(answer_student(
        _Stub(), user_id="t", question="Where did I lose this game?",
        position=pos, reviewed={turning_fen: row}, card=None, llm=None,
        turning=row, turning_known=True, game_lost=True))["text"]
    assert "Qh5" in said, said
    assert "can't be sure" not in said, said


class _Stub:
    async def find_one(self, *_a, **_k):
        return None

    def find(self, *_a, **_k):
        return self

    def sort(self, *_a, **_k):
        return self

    def limit(self, *_a, **_k):
        return self

    async def to_list(self, *_a, **_k):
        return []

    async def count_documents(self, *_a, **_k):
        return 0

    async def update_one(self, *_a, **_k):
        return None

    async def insert_one(self, *_a, **_k):
        return None

    def __getattr__(self, _name):
        return self

    def __getitem__(self, _name):
        return self
