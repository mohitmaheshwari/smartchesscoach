"""A move in a sentence belongs to a side, and that side must be able to play it.

2026-12-09. A real reply told a student "your opponent can play Bxf3" where
Bxf3 was the student's own move: legal for the other side one ply earlier. The
conversation's move whitelist knows which move names are in evidence and not
whose they are, so it passed.

Run: python -m pytest backend/tests/test_move_side_claim.py
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.coaching_conversation import (  # noqa: E402
    verified_move_vocabulary,
    verify_act_text,
)
from services.coaching_moment_facts import MomentFacts, MoveOption  # noqa: E402
from services.coaching_moment_facts import legal_replies_after  # noqa: E402
from services.narrator_claim_verifier import _check_move_side, verify_caption  # noqa: E402

import chess  # noqa: E402

# The student is Black and has just taken dxe5; Bxf3 first was better. Bxf3 is
# Black's move. White, to play after dxe5, has no Bxf3 anywhere on the board.
FEN = "rn1qkbnr/ppp2ppp/3p4/4P3/4P1b1/5N2/PPP2PPP/RNBQKB1R b KQkq - 0 4"


def facts():
    board = chess.Board(FEN)

    def option(san, cp, line, **kw):
        return MoveOption(san=san, eval_cp=cp, line_san=tuple(line),
                          legal_replies=legal_replies_after(board, san), **kw)

    return MomentFacts(
        fen_before=FEN, played_san="dxe5", mover_is_white=False, move_number=4,
        options=(option("Bxf3", -40, ["Bxf3", "Qxf3", "dxe5"], is_engine_best=True),
                 option("dxe5", -130, ["dxe5", "Qxd8+", "Kxd8", "Nxe5"],
                        is_played=True)),
        engine={"depth": 14}, stored={})


def side_violations(text):
    return [v for v in verify_act_text({"text": text}, facts())
            if v["check"] == "move_wrong_side"]


def test_the_real_defect_is_refused():
    # the whitelist alone still lets the name through, which is the whole bug
    assert "Bxf3" in verified_move_vocabulary(facts())
    found = side_violations("If you leave it there, your opponent can play Bxf3.")
    assert len(found) == 1
    assert "the student's move" in found[0]["detail"]


@pytest.mark.parametrize("text", [
    "After dxe5 your opponent can simply take with Bxf3.",
    "They threaten to play Bxf3 here.",
    "White can now play Bxf3 and you are worse.",
    "Your opponent's reply Bxf3 was the problem.",
    "Your opponent could answer with Qxd8+ or Bxf3.",
    "You could have played Qxd8+ here.",
    "Black can play Qxd8+ now.",
])
def test_a_move_given_to_the_wrong_side_is_refused(text):
    assert side_violations(text), text


@pytest.mark.parametrize("text", [
    "You could have played Bxf3 first.",
    "Your move dxe5 let the queens come off.",
    "After dxe5 your opponent can play Qxd8+.",
    "Your opponent's Qxd8+ is the answer to that.",
    "Bxf3 was stronger because it takes the knight on f3.",
    "Before you took on e5, what did you think your opponent would play?",
    # the nearest subject is the student's own piece, not the opponent
    "When they come for the pawn, your Bxf3 takes the defender.",
    "This stops your opponent, so Bxf3 was the move to look for.",
    # a square is not a move
    "Your opponent has e5 covered.",
    "Black plays Bxf3 first and only then takes back.",
])
def test_a_true_sentence_is_left_alone(text):
    assert side_violations(text) == [], text


def test_the_position_named_by_after_is_the_position_checked():
    # Qxf3 answers Bxf3. It is not an answer to dxe5, where the bishop still
    # stands on g4 and f3 still holds White's own knight.
    assert side_violations("After Bxf3 your opponent will play Qxf3.") == []
    assert side_violations("After dxe5 your opponent will play Qxf3.")


def test_a_capture_must_be_a_capture():
    # python-chess reads "Bxe2" as a quiet Be2; a sentence that says takes may not
    assert side_violations("Your opponent can play Bxe2.")
    assert side_violations("After dxe5 your opponent can play Be2.") == []


def test_history_may_be_said_in_the_past_and_not_promised():
    packet = {"fen_before": FEN, "move_san": "dxe5", "best_move_san": "Bxf3",
              "user_color": "black", "evidence_lines": [["dxe5"], ["Bxf3"]],
              "moves_played": {"white": ["Nf3", "Bb5+"], "black": ["Bg4"]}}
    assert _check_move_side("Earlier your opponent played Bb5+.", packet) == []
    assert _check_move_side("You played Bg4 to pin it.", packet) == []
    # Nf3 is in White's past; the knight already stands there.
    assert _check_move_side("Your opponent can play Nf3 next.", packet)


def test_a_caller_that_does_not_declare_its_evidence_is_unchanged():
    packet = {"fen_before": FEN, "move_san": "dxe5", "best_move_san": "Bxf3"}
    text = "Your opponent can play Bxf3."
    assert _check_move_side(text, packet) == []
    assert not [v for v in verify_caption(text, packet)
                if v["check"] == "move_wrong_side"]
