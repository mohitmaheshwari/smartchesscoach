"""The side check reads "opponent’s" (curly) and "was"/"is" sentences.

2026-12-22. Eight chat replies gave the student's own best move to the
opponent, and the check said nothing. Two holes:
  1. every pattern spelled "opponent's" with the straight apostrophe, and the
     model writes ’ by default;
  2. "your opponent's strongest move was Nf6" has no verb the check knew.
Four of the eight named a pawn move ("...was c5"). A bare "c5" is skipped as a
square unless the verb plays it, so after "was"/"is" it now counts as a move
when the subject names a move ("strongest move", "best reply", "choice").

The positions are hand-built in the same shape as the real cases: the student
is to move, and the sentence hands the student's best move to the opponent.

Run: python -m pytest backend/tests/test_move_side_was_is.py
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.narrator_claim_verifier import _check_move_side, verify_position_text  # noqa: E402

# 1.e4 e5 2.Nf3, Black to move. The student is Black and played Nc6; Nf6 was
# the engine's pick. Every move named below is Black's, never White's.
FEN = "rnbqkbnr/pppp1ppp/8/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq - 1 2"


def facts(**kw):
    out = {"fen_before": FEN, "user_color": "black",
           "evidence_lines": [["Nc6"], ["Nf6"]], "moves_played": None}
    out.update(kw)
    return out


def checks(text, **kw):
    return [p["check"] for p in _check_move_side(text, facts(**kw))]


@pytest.mark.parametrize("apostrophe", ["\u2019", "'", "\u2018"])
def test_either_apostrophe_is_read(apostrophe):
    assert checks(f"Your opponent{apostrophe}s knight can play Nf6.") == ["move_wrong_side"]


@pytest.mark.parametrize("sentence", [
    "Your opponent\u2019s strongest move was Nf6.",                 # like case 110, 84
    "Your opponent\u2019s strongest choice was Nf6, so this move works in "
    "the sense that it holds up against the best reply.",          # like case 96
    "Your opponent's best reply is Nf6.",
])
def test_was_and_is_give_a_move_to_a_side(sentence):
    assert checks(sentence) == ["move_wrong_side"]


@pytest.mark.parametrize("sentence", [
    "Your opponent\u2019s strongest move was d6.",                  # like cases 15, 66, 86
    "Their best reply is d5.",
])
def test_a_pawn_move_after_was_counts_when_the_subject_names_a_move(sentence):
    assert checks(sentence) == ["move_wrong_side"]


@pytest.mark.parametrize("sentence", [
    "Their weak point is f7.",
    "Your opponent\u2019s target was f2.",
    "Your opponent's knight is on f3.",
    "White's plan is d4.",
    # The subject names a move, but the square comes after a preposition.
    "Your opponent\u2019s strongest move was to take on f3.",
    "Their best reply is to bring the knight back to f3.",
])
def test_a_square_after_was_or_is_stays_a_square(sentence):
    assert checks(sentence) == []


@pytest.mark.parametrize("sentence", [
    "Your strongest move was Nf6.",
    "Your opponent\u2019s best reply is Nxe5.",      # after Nc6, White may take e5
    "Your opponent\u2019s strongest reply was Bb5.",
])
def test_true_sentences_pass(sentence):
    assert checks(sentence) == []


def test_a_clause_ends_where_the_other_side_is_named():
    # The student's Nc6 is followed by White's d4 in the line; "they" starts
    # a new owner, so d4 is White's and the sentence is true.
    assert checks("Nc6 lets the centre open: they answer with d4.",
                  evidence_lines=[["Nc6", "d4"], ["Nf6"]]) == []


def test_last_move_was_is_checked_against_the_game():
    played = {"white": ["e4", "Nf3"], "black": ["e5", "Nc6"]}
    assert checks("Your last move was Nc6.", moves_played=played) == []
    assert checks("Your last move was Nf6.", moves_played=played) == ["move_not_played"]


def test_the_chat_entry_point_reads_curly_quotes_too():
    found = verify_position_text("Your opponent\u2019s strongest move was Nf6.", facts())
    assert [p["check"] for p in found] == ["move_wrong_side"]
