"""Three faults the 22 Dec rerun on real games put on the board.

110 answers, read by hand and board-checked. Each case below is one of them,
with the position it came from:

  #52, #75  "your opponent's king can take back" after Nxf7 -- Kxf7 is not
            legal, because the knight that landed there is defended. The coach
            told the student a move the other side cannot play.
  #12       "your bishop takes the rook on f7 ... even if the king takes the
            bishop back, it's an even trade" -- a rook for a bishop. He comes
            out two points ahead. The sentence argues against itself.
  #21       "your opponent has mate with Qxh2#" -- true, and held anyway. The
            chat's verifier packet carries no mate branches, so under
            strict_v2 every mate sentence is refused for want of evidence.
  #11 etc   A card sentence the checker held reached the student word for word,
            5 times in 28, because the fallback never went through the checker.
"""
import os
import sys

import chess
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.coach_chat import (                          # noqa: E402
    ChatPosition,
    _mate_is_on_the_board,
    _only_what_passes,
    _recapture_claim,
    chess_violations,
)
from services.coaching_moment_facts import MomentFacts, MoveOption  # noqa: E402


def _facts(fen, played, line, *, best=None):
    """A moment with one played move and the line the engine stored after it."""
    board = chess.Board(fen)
    replies = tuple(board.san(m) for m in chess.Board(fen).legal_moves)
    options = [MoveOption(san=played, eval_cp=0, line_san=tuple([played] + list(line)),
                          legal_replies=replies, is_played=True,
                          is_engine_best=best is None)]
    if best:
        options.append(MoveOption(san=best, eval_cp=0, line_san=(best,),
                                  legal_replies=replies, is_played=False,
                                  is_engine_best=True))
    return MomentFacts(fen_before=fen, played_san=played,
                       mover_is_white=board.turn == chess.WHITE,
                       move_number=board.fullmove_number,
                       options=tuple(options), engine={}, stored={})


# ------------------------------------------------- the king cannot take back
#
# Italian shape: the knight lands on f7 guarded by the bishop on c4, so the
# king on e8 may not take it. Checked with python-chess below, not by eye.
NO_RECAPTURE = "r1bqkb1r/pppp1Npp/2n2n2/8/2B1P3/8/PPPP1PPP/RNBQK2R b KQkq - 0 5"


def test_the_king_cannot_take_back_where_the_knight_is_guarded():
    board = chess.Board(NO_RECAPTURE)
    assert "Kxf7" not in {board.san(m) for m in board.legal_moves}


def test_a_recapture_that_is_not_legal_is_held():
    fen = "r1bqkb1r/pppp1ppp/2n2n2/4N3/2B1P3/8/PPPP1PPP/RNBQK2R w KQkq - 0 5"
    facts = _facts(fen, "Nxf7", [])
    said = ("Nxf7 works because you take the pawn, and your opponent's king "
            "can take your knight back, so it's an even trade.")
    held = _recapture_claim(said, facts)
    assert held is not None
    assert held["check"] == "recapture_is_not_legal"
    assert "f7" in held["detail"]


def test_the_whole_checker_holds_it_too():
    fen = "r1bqkb1r/pppp1ppp/2n2n2/4N3/2B1P3/8/PPPP1PPP/RNBQK2R w KQkq - 0 5"
    facts = _facts(fen, "Nxf7", [])
    said = ("Nxf7 works because you take the pawn, and your opponent's king "
            "can take your knight back, so it's an even trade.")
    checks = [v["check"] for v in chess_violations(
        said, facts=facts, read=None, pos=ChatPosition(fen, True))]
    assert "recapture_is_not_legal" in checks


# ------------------------------------------------- a rook won is not an even trade
def test_a_rook_for_a_bishop_is_not_called_an_even_trade():
    # The bishop takes a rook on f7 and the king takes the bishop: he is two
    # points up, not level.
    fen = "rnbqk1nr/pppp1rpp/8/2b1p3/2B1P3/8/PPPP1PPP/RNBQK1NR w KQkq - 0 1"
    board = chess.Board(fen)
    assert board.piece_at(chess.F7) is not None
    assert board.piece_at(chess.F7).piece_type == chess.ROOK
    facts = _facts(fen, "Bxf7+", [])
    said = ("Bxf7+ works because your bishop takes the rook on f7 with check, "
            "and even if your opponent's king takes the bishop back, it's an "
            "even trade.")
    held = _recapture_claim(said, facts)
    assert held is not None
    assert held["check"] == "trade_is_not_even"


def test_a_real_even_trade_still_passes():
    # Pawn takes pawn, pawn takes back: level, and the coach may say so.
    fen = "rnbqkbnr/ppp1pppp/8/3p4/4P3/8/PPPP1PPP/RNBQKBNR w KQkq d6 0 2"
    facts = _facts(fen, "exd5", [])
    said = "exd5 takes the pawn, and their queen can take back, so it's an even trade."
    assert _recapture_claim(said, facts) is None


def test_a_sentence_with_no_recapture_in_it_is_left_alone():
    fen = "rnbqkbnr/ppp1pppp/8/3p4/4P3/8/PPPP1PPP/RNBQKBNR w KQkq d6 0 2"
    facts = _facts(fen, "exd5", [])
    assert _recapture_claim("exd5 takes the pawn on d5.", facts) is None


# ------------------------------------------------------------ a real mate passes
#
# White's rook steps aside and the queen mates on h2, held there by the bishop
# on d6. Built and checked with python-chess, not by eye: the first try had the
# white king already in check, so the quiet move was not even legal.
MATE_FEN = "6k1/5ppp/3b4/8/8/7q/5PPP/R4RK1 w - - 0 1"


def test_the_mate_position_really_is_mate():
    board = chess.Board(MATE_FEN)
    assert board.is_valid() and not board.is_check()
    board.push_san("Rab1")
    board.push_san("Qxh2")
    assert board.is_checkmate()


def test_the_board_shows_the_mate_the_words_name():
    facts = _facts(MATE_FEN, "Rab1", ["Qxh2#"])
    assert _mate_is_on_the_board("Then your opponent has mate with Qxh2#.", facts)


def test_the_checker_no_longer_holds_a_mate_the_board_shows():
    facts = _facts(MATE_FEN, "Rab1", ["Qxh2#"])
    checks = [v["check"] for v in chess_violations(
        "Then your opponent has mate with Qxh2#.", facts=facts, read=None,
        pos=ChatPosition(MATE_FEN, True))]
    assert "mate_direction" not in checks


def test_a_mate_that_is_not_there_is_not_proved():
    facts = _facts(MATE_FEN, "Rab1", ["Qxh2#"])
    assert not _mate_is_on_the_board("Then they have mate with Qg3#.", facts)


def test_a_mate_claim_with_no_move_named_is_not_proved():
    facts = _facts(MATE_FEN, "Rab1", ["Qxh2#"])
    assert not _mate_is_on_the_board("Then your opponent has mate.", facts)


# ---------------------------------------------- the fallback faces the checker
def _Who():
    from services.coaching_conversation import StudentContext
    return StudentContext()


def test_the_fallback_drops_a_sentence_the_checker_holds():
    fen = "rnbqkbnr/ppp1pppp/8/3p4/4P3/8/PPPP1PPP/RNBQKBNR w KQkq d6 0 2"
    facts = _facts(fen, "exd5", [], best="Nf3")
    # The first sentence is fine; the second names a move nothing has checked.
    text = "exd5 was a good move. Rh8 is the move here — it protects e4."
    kept = _only_what_passes(text, question="Why does this move work?",
                             briefing="", facts=facts, read=None,
                             pos=ChatPosition(fen, True), reveal=True,
                             who=_Who())
    assert "exd5 was a good move." in kept
    assert "Rh8" not in kept


def test_the_fallback_keeps_a_clean_answer_whole():
    fen = "rnbqkbnr/ppp1pppp/8/3p4/4P3/8/PPPP1PPP/RNBQKBNR w KQkq d6 0 2"
    facts = _facts(fen, "exd5", [])
    text = "exd5 was a good move."
    kept = _only_what_passes(text, question="Why does this move work?",
                             briefing="", facts=facts, read=None,
                             pos=ChatPosition(fen, True), reveal=True,
                             who=_Who())
    assert kept == text


# ------------------------------------- the real answers, from the real games
#
# Position, move and the coach's own sentence, taken from the 22 Dec rerun. No
# student is named: a FEN and a sentence are all the regression needs.
FROM_THE_RUN = [
    # held: a rook won for a bishop is not even
    ("rnq3k1/5rp1/3P1B1p/ppp2b2/2B2N2/4P3/PP3PPP/R2QK2R w KQ - 0 18", "Bxf7+",
     "Bxf7+ works because your bishop takes the rook on f7 with check, and even "
     "if your opponent's king takes the bishop back, it's an even trade.",
     "trade_is_not_even"),
    # held: the king cannot take back on f7, the knight there is guarded
    ("rnbqk2r/1p1p1ppp/p1pb1n2/4N3/2BP4/4P3/PPP2PPP/RNBQK2R w KQkq - 1 7", "Nxf7",
     "Nxf7 works because you take the pawn, and your opponent's king can take "
     "your knight back, so it's an even trade.",
     "recapture_is_not_legal"),
    # held: the same fault in the other game it came from
    ("r1bqk2r/ppp2ppp/3p1n2/4N3/1bBnP3/2NP4/PPP2PPP/R1BQK2R w KQkq - 0 7", "Nxf7",
     "Nxf7 was as good as anything else on the board: you take the pawn, and "
     "your opponent's king can take back, making it an even trade.",
     "recapture_is_not_legal"),
    # passes: a true even trade, and it must stay passing
    ("rn1r2k1/pp3pbp/4b1p1/4p3/2B1Nn2/1P3N2/PBP2PPP/R4RK1 w - - 2 16", "Bxe6",
     "Bxe6 works because you take their bishop, and their knight and pawn can "
     "take back, so it's an even trade.",
     None),
]


@pytest.mark.parametrize("fen,played,said,expected", FROM_THE_RUN)
def test_the_answers_from_the_run(fen, played, said, expected):
    facts = _facts(fen, played, [])
    held = _recapture_claim(said, facts)
    if expected is None:
        assert held is None, held
    else:
        assert held is not None and held["check"] == expected


def test_the_claim_is_caught_with_the_move_in_the_sentence_before():
    """#75 kept the same false sentence through the 22 December rerun.

    "No, Nxf7 was as good as anything else on the board. You take the pawn, and
    your opponent's king can take back, so it's an even trade." The move sits
    in the first sentence and the false claim in the second, so the check -- run
    sentence by sentence -- found no move to attach the claim to and let it
    pass. #52, the same claim with the move named beside it, was caught. A
    check that a line break slips is not a check.
    """
    fen = ("r1bqk2r/ppp2ppp/3p1n2/4N3/1bBnP3/2NP4/PPP2PPP/R1BQK2R w KQkq - 0 7")
    facts = _facts(fen, "Nxf7", [])
    split = ("You take the pawn, and your opponent's king can take back, so "
             "it's an even trade.")
    held = _recapture_claim(split, facts)
    assert held is not None
    assert held["check"] == "recapture_is_not_legal"


def test_a_claim_about_some_other_named_move_is_still_left_alone():
    # The fallback must only apply when NO move is named. A sentence about a
    # different move keeps its own subject, or none.
    fen = "r1bqk2r/ppp2ppp/3p1n2/4N3/1bBnP3/2NP4/PPP2PPP/R1BQK2R w KQkq - 0 7"
    facts = _facts(fen, "Nxf7", [])
    said = "After Nc6 their king can take back, so it's an even trade."
    assert _recapture_claim(said, facts) is None


def test_the_rook_really_is_on_f7_in_that_position():
    # The fixture is only worth something if the piece taken is a rook.
    board = chess.Board(FROM_THE_RUN[0][0])
    assert board.piece_at(chess.F7).piece_type == chess.ROOK
    assert board.piece_at(chess.F7).color == chess.BLACK


@pytest.mark.parametrize("fen", [FROM_THE_RUN[1][0], FROM_THE_RUN[2][0]])
def test_the_king_truly_cannot_take_on_f7_in_those_two(fen):
    board = chess.Board(fen)
    board.push_san("Nxf7")
    assert "Kxf7" not in {board.san(m) for m in board.legal_moves}


def test_nothing_left_means_he_is_told_so():
    fen = "rnbqkbnr/ppp1pppp/8/3p4/4P3/8/PPPP1PPP/RNBQKBNR w KQkq d6 0 2"
    facts = _facts(fen, "exd5", [], best="Nf3")
    text = "Rh8 is the move here — it protects e4."
    kept = _only_what_passes(text, question="Why does this move work?",
                             briefing="", facts=facts, read=None,
                             pos=ChatPosition(fen, True), reveal=True,
                             who=_Who())
    assert kept == "I don't know that yet."
