"""Fixes from the re-rate of 18 Dec evening (chessguru_tasks\\WATCH\\luna_rating.md, "Re-rate after
the fixes"). Luna rewrote 120 stops through the new checks; these are the faults still shown, or
the true lessons still held. Positions are hand-built and checked on a real board.
"""
import chess

from services.watch_session import writer as w
from services.watch_session.false_claims import false_claims


def _checks(ps):
    return sorted({p["check"] for p in ps})


# --- fix 1: the two false claims still shown --------------------------------------------------

# White to move. The king walks f1, e1; Black's king answers f8, e8.
KINGS = "6k1/8/8/8/8/8/8/6K1 w - - 0 1"


def _kings_stop():
    return {"fen": KINGS, "is_user": True, "kinds": ["played_vs_stronger"],
            "branches": [{"label": "stronger", "san": "Kf1", "line_san": ["Kf1", "Kf8", "Ke1", "Ke8"],
                          "cp_at_end_for_mover": 0, "happened": False}]}


def _say(text):
    return {"beats": [{"say": text, "board": "stronger", "upto": 4}], "remember": ""}


def test_a_move_carried_on_by_and_then_belongs_to_the_same_side():
    # Shape of "You would answer with Be4+, giving check, and then play Kg3" (Kg3 was theirs).
    assert _checks(w.who_problems(_say("You would answer with Ke1, giving room, and then play Ke8."),
                                  _kings_stop())) == ["wrong_side_for_move"]


def test_a_new_subject_after_and_is_not_carried():
    assert w.who_problems(_say("You would answer with Ke1, and they would play Ke8."), _kings_stop()) == []
    assert w.who_problems(_say("You would answer with Ke1, and they then play Ke8."), _kings_stop()) == []
    assert w.who_problems(_say("You play Kf1 and then play Ke1."), _kings_stop()) == []


# Black to move. a6, then the white bishop goes to c5, the d7 knight takes it, and the b4 pawn takes back.
BISHOP_FOR_KNIGHT = "6k1/p2n4/8/8/1P6/4B3/8/6K1 b - - 0 1"
# The same, with no b4 pawn: the bishop on c5 is simply lost.
BISHOP_LOST = "6k1/p2n4/8/8/8/4B3/8/6K1 b - - 0 1"


def _bishop_stop(fen, line):
    return {"fen": fen, "is_user": False,
            "branches": [{"label": "played", "san": line[0], "line_san": line, "cp_at_end_for_mover": -300}]}


def _left(stop, text):
    return _checks(false_claims({"beats": [{"say": text, "board": "played", "upto": 4}], "remember": ""}, stop))


def test_a_piece_said_to_be_left_to_be_taken_when_it_was_traded_is_held():
    # Shape of "Nxc5 took your bishop, and your bxc5 took their knight. Your bishop was left where it
    # could be taken" (S04 move 15): a bishop for a knight is a trade, not a piece left.
    stop = _bishop_stop(BISHOP_FOR_KNIGHT, ["a6", "Bc5", "Nxc5", "bxc5"])
    assert chess.Board(BISHOP_FOR_KNIGHT).is_valid()
    assert _left(stop, "Nxc5 took your bishop, and your bxc5 took their knight. "
                       "Your bishop was left where it could be taken.") == ["trade_told_as_lost"]


def test_a_piece_really_left_to_be_taken_passes():
    stop = _bishop_stop(BISHOP_LOST, ["a6", "Bc5", "Nxc5"])
    assert _left(stop, "Nxc5 took your bishop. Your bishop was left where it could be taken.") == []
