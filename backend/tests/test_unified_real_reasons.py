"""A live comment says why a move was wrong, or the coach stays quiet."""
import pytest

from services import opening_practice_play as op
from services import unified_pwc_coaching as u


@pytest.mark.parametrize("text", [
    "Kf2 was a mistake. g3 was better.",
    "O-O was a small mistake. a4 was better.",
    "Your knight on d2 is pinned to your king by the bishop on b4. Be3 was a mistake.",
])
def test_a_bare_verdict_is_not_worth_saying(text):
    assert not u._worth_saying({"caption": text, "rule_name": "R12_blunder"}, "mistake")


@pytest.mark.parametrize("text", [
    "Rf1 was a mistake — you moved your rook away from defending h2.",
    "Bd3 was a mistake. Rc7 was better — it moves your rook out of danger.",
])
def test_a_verdict_with_its_reason_is(text):
    assert u._worth_saying({"caption": text, "rule_name": "R12_blunder"}, "mistake")


# White's knight is attacked by a pawn; White moves a pawn elsewhere and loses it.
LOSES_A_KNIGHT = "rnbqkb1r/pppp1ppp/8/8/4p3/5N2/PPPPBPPP/RNBQK2R w KQkq - 0 1"


def _reason():
    return u.real_reason_words(LOSES_A_KNIGHT, "a2a3", {
        "best_move": "Nd4", "line_played": ["exf3", "Bxf3"], "line_best": ["Nd4"]})


def test_the_reason_is_proved_and_keeps_the_better_move_to_itself():
    reason = _reason()
    assert reason and "knight" in reason["words"]
    assert "Nd4" not in reason["words"]


def _decide(caption, reason):
    return u.select_unified_decision(
        game_mode="coach", eval_valid=True,
        eval_result={"eval_before": 0.0, "eval_after": -3.0, "depth": 10},
        caption=caption, coaching_decisions=[], user_color="white", user_rating=1100,
        coaching_context=None, reason=reason)


BARE = {"verified": True, "has_teaching_content": True, "rule_name": "R12_blunder",
        "caption": "a3 was a mistake. Nd4 was better."}


def test_the_reason_takes_the_place_of_an_empty_caption():
    decision = _decide(BARE, _reason())
    assert decision["layer"] == "advisory" and decision["text"] == _reason()["words"]
    assert decision["proof"]["caption_verified"]


def test_with_no_reason_the_coach_stays_quiet():
    assert _decide(BARE, None)["layer"] == "silent"


def _practice(history, fen):
    return {"move_history": history}, {"fen": fen, "user_color": "white", "replies": []}


def test_the_other_half_of_the_students_own_swap_is_not_called_a_loss():
    fen = "rnbqkb1r/pp3pp1/2p2B1p/3p4/3P4/2N2N2/PP2PPPP/R2QKB1R b KQkq - 0 7"
    session, practice = _practice([{"by": "coach", "move": "Qxf6", "uci": "d8f6", "fen_before": fen}], fen)
    assert op.position_note(session, practice) is None
