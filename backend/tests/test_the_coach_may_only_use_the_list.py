"""The closed fact list, and the cut that holds the coach to it.

docs/chat_closed_fact_list_scope.md, signed 22 December. The board writes down
every fact first; the coach writes English about those facts; anything in the
answer that is not on the list is cut before any check reads it.

The cases below are the four false sentences that got through four rounds of
per-fault checks, plus the things that must keep working: a true sentence is
never cut, and a position always has a list worth writing about.
"""
import os
import sys

import chess
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.coach_chat import (                          # noqa: E402
    ChatPosition,
    build_fact_list,
    cut_to_the_list,
)
from services.coaching_moment_facts import MomentFacts, MoveOption  # noqa: E402

START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
ITALIAN = "r1bqkb1r/pppp1ppp/2n2n2/4N3/2B1P3/8/PPPP1PPP/RNBQK2R w KQkq - 0 5"


def _facts(fen, played, line=(), *, best=None):
    board = chess.Board(fen)
    replies = tuple(board.san(m) for m in chess.Board(fen).legal_moves)
    options = [MoveOption(san=played, eval_cp=0,
                          line_san=tuple([played] + list(line)),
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


# ------------------------------------------------------------ building the list
def test_the_list_holds_the_moves_that_were_looked_at():
    facts = _facts(ITALIAN, "Nxf7", ["Nxe4", "Nxe4"], best="Nf3")
    flist = build_fact_list(facts, ChatPosition(ITALIAN, True))
    assert "Nxf7" in flist.moves
    assert "Nf3" in flist.moves
    assert "Nxe4" in flist.moves


def test_a_stored_line_with_an_illegal_move_stops_there():
    # Kxf7 is not legal after Nxf7 here: the bishop on c4 guards f7. A stored
    # line that claims it must not put it on the list, and this is exactly the
    # sentence that reached two students on 22 December.
    board = chess.Board(ITALIAN)
    board.push_san("Nxf7")
    assert "Kxf7" not in {board.san(m) for m in board.legal_moves}
    facts = _facts(ITALIAN, "Nxf7", ["Kxf7", "Bxf7"])
    flist = build_fact_list(facts, ChatPosition(ITALIAN, True))
    assert "Nxf7" in flist.moves
    assert "Kxf7" not in flist.moves
    assert "Bxf7" not in flist.moves          # everything after the break, too


def test_the_list_holds_the_squares_those_moves_touch():
    facts = _facts(ITALIAN, "Nxf7")
    flist = build_fact_list(facts, ChatPosition(ITALIAN, True))
    assert "e5" in flist.squares      # where the knight came from
    assert "f7" in flist.squares      # where it landed


def test_the_list_holds_a_count_at_every_step():
    facts = _facts(ITALIAN, "Nxf7", ["Nxe4"])
    flist = build_fact_list(facts, ChatPosition(ITALIAN, True))
    assert len(flist.counts) >= 2


def test_a_mate_in_the_line_is_on_the_list():
    fen = "6k1/5ppp/3b4/8/8/7q/5PPP/R4RK1 w - - 0 1"
    facts = _facts(fen, "Rab1", ["Qxh2#"])
    flist = build_fact_list(facts, ChatPosition(fen, True))
    assert "Qxh2" in flist.mates


def test_no_position_comes_out_with_an_empty_list():
    # Measured over 110 real positions: the thinnest carried 18 facts. A bare
    # opening move is about as thin as it gets, and it is still not empty.
    facts = _facts(START, "e4")
    flist = build_fact_list(facts, ChatPosition(START, True))
    assert flist
    assert len(flist.moves) >= 1 and len(flist.squares) >= 2


def test_the_list_works_with_no_engine_facts_at_all():
    # A live game before any search: the board alone still gives squares.
    flist = build_fact_list(None, ChatPosition(ITALIAN, True))
    assert flist.squares
    assert not flist.counts


# ----------------------------------------------------------------- the cut
def test_a_move_nobody_looked_at_is_cut():
    facts = _facts(ITALIAN, "Nxf7", best="Nf3")
    flist = build_fact_list(facts, ChatPosition(ITALIAN, True))
    kept, cut = cut_to_the_list(
        "Nxf7 takes the pawn. Rb3+ would have forked them.", flist)
    assert "Rb3+" not in kept
    assert "Nxf7 takes the pawn." in kept
    assert [v["check"] for v in cut] == ["move_is_not_on_the_list"]


def test_a_true_sentence_is_never_cut():
    facts = _facts(ITALIAN, "Nxf7", best="Nf3")
    flist = build_fact_list(facts, ChatPosition(ITALIAN, True))
    said = "Nxf7 takes the pawn on f7. Nf3 was the stronger move."
    kept, cut = cut_to_the_list(said, flist)
    assert kept == said
    assert cut == []


def test_a_square_nothing_stands_on_is_cut():
    # h4 is empty in the Italian and no move we looked at goes there.
    facts = _facts(ITALIAN, "Nxf7")
    flist = build_fact_list(facts, ChatPosition(ITALIAN, True))
    assert "h4" not in flist.squares
    kept, cut = cut_to_the_list("Your knight is strong on h4.", flist)
    assert kept == ""
    assert [v["check"] for v in cut] == ["square_is_not_on_the_list"]


def test_a_square_with_a_piece_on_it_may_be_pointed_at():
    # He may talk about a piece that is standing there, even if no line moves
    # it. What is CLAIMED about that piece is still the checks' business.
    facts = _facts(ITALIAN, "Nxf7")
    flist = build_fact_list(facts, ChatPosition(ITALIAN, True))
    assert "c6" in flist.squares
    kept, _ = cut_to_the_list("Their knight on c6 is doing a job.", flist)
    assert "c6" in kept


def test_a_count_no_line_reaches_is_cut():
    # Nxf7 wins a pawn, so he is one or two pawns UP. Nothing in the line
    # leaves him three pawns down, and the direction is the whole point: an
    # earlier draft compared only the size and let this through.
    facts = _facts(ITALIAN, "Nxf7")
    flist = build_fact_list(facts, ChatPosition(ITALIAN, True))
    assert flist.counts == frozenset({1, 2})
    kept, cut = cut_to_the_list("After that you are three pawns down.", flist)
    assert kept == ""
    assert [v["check"] for v in cut] == ["amount_is_not_on_the_list"]


def test_the_same_amount_the_other_way_round_is_kept():
    facts = _facts(ITALIAN, "Nxf7")
    flist = build_fact_list(facts, ChatPosition(ITALIAN, True))
    kept, cut = cut_to_the_list("After that you are two pawns up.", flist)
    assert "two pawns up" in kept
    assert cut == []


def test_everything_off_the_list_leaves_nothing():
    facts = _facts(ITALIAN, "Nxf7")
    flist = build_fact_list(facts, ChatPosition(ITALIAN, True))
    kept, cut = cut_to_the_list("Rb3+ forks them and Qa8 mates next.", flist)
    assert kept == ""
    assert cut


def test_an_empty_list_cuts_nothing():
    # No board at all: the cut must not swallow an answer it cannot judge.
    said = "I don't know that yet."
    kept, cut = cut_to_the_list(said, build_fact_list(None, None))
    assert kept == said and cut == []


# ------------------------------------- the four sentences that got through
@pytest.mark.parametrize("fen,played,said", [
    # the king cannot take back on f7, in both games it was said about
    ("rnbqk2r/1p1p1ppp/p1pb1n2/4N3/2BP4/4P3/PPP2PPP/RNBQK2R w KQkq - 1 7",
     "Nxf7", "Your opponent's king can take back with Kxf7."),
    ("r1bqk2r/ppp2ppp/3p1n2/4N3/1bBnP3/2NP4/PPP2PPP/R1BQK2R w KQkq - 0 7",
     "Nxf7", "Your opponent's king can take back with Kxf7."),
])
def test_the_illegal_recapture_is_not_even_on_the_list(fen, played, said):
    facts = _facts(fen, played)
    flist = build_fact_list(facts, ChatPosition(fen, True))
    assert "Kxf7" not in flist.moves
    kept, cut = cut_to_the_list(said, flist)
    assert kept == ""
    assert [v["check"] for v in cut] == ["move_is_not_on_the_list"]
