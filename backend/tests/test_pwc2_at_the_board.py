"""The review's captions, as the coach may say them in a game (page 2)."""

import chess
import pytest

from services import unified_pwc_coaching_2 as coach

FEN = "3rnrk1/2p2pp1/1p1pq2p/p3nN2/4PB1P/1RP4Q/P4PP1/4R1K1 b - - 7 22"


def say(text, rule="R12_blunder"):
    out = coach._as_said_at_the_board(
        {"caption": text, "verified": True, "rule_name": rule},
        fen_before=FEN, uci="d8c8",
        eval_result={"best_move": "Nf6", "line_played": ["Bxe5"], "line_best": []})
    return out["caption"] if out["verified"] else None


def test_a_square_described_is_not_a_reason():
    assert say("Rc8 was a mistake. Nf6 was better — it puts your knight on a square where your "
               "queen on e6 defends it and no enemy pawn attacks it.") is None


def test_the_coach_is_not_they():
    assert say("Rc8 was a mistake. Nf6 was better — it stops their rook.") == (
        "Rc8 was a mistake. Nf6 was better — it stops my rook.")
    assert say("Rc8 was a mistake. Nf6 was better — it stops what they want.") is None
    assert say("Rc8 lets the enemy rook in.") is None


def test_a_caption_with_no_reason_left_never_means_silence():
    """The reason goes, and the coach's own plain words speak instead."""
    result = {"eval_before": 0.0, "eval_after": 5.0, "cp_loss": 500, "best_move": "Nf6",
              "line_played": ["Bxe5"], "line_best": ["Nf6"], "depth": 12, "move_quality": "blunder"}
    caption = coach._as_said_at_the_board(
        {"caption": "Rc8 was a mistake. Nf6 was better — it stops what they want.",
         "verified": True, "has_teaching_content": True, "rule_name": "R12_blunder"},
        fen_before=FEN, uci="d8c8", eval_result=result)
    said = coach.select_unified_decision(
        game_mode="coach", eval_result=result, eval_valid=True, caption=caption,
        coaching_decisions=[], user_color="black", user_rating=1200, coaching_context=None,
        plain=coach.plain_words(FEN, "d8c8", result))
    assert said["layer"] == "advisory" and said["text"]


@pytest.mark.parametrize("text", ["Good move. You moved your rook to a calm, safe spot."])
def test_a_ready_made_lesson_never_praises_a_mistake(text):
    assert say(text, rule="distilled:good_other") is None


def test_nothing_to_say_stays_nothing():
    assert coach._as_said_at_the_board(
        {"caption": "", "verified": False}, fen_before=chess.STARTING_FEN, uci="e2e4",
        eval_result={})["caption"] == ""
