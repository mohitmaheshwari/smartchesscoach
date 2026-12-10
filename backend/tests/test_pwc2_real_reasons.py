"""A live comment says why a move was wrong, or the coach stays quiet."""
import pytest

from services import opening_practice_play as op
from services import unified_pwc_coaching_2 as u


VERDICTS = [
    "Kf2 was a mistake. g3 was better.",
    "Bd3 was a mistake. Rc7 was better — it moves your rook out of danger.",
    "Your knight on d2 is pinned to your king by the bishop on b4. Be3 was a mistake.",
]


@pytest.mark.parametrize("text", VERDICTS)
def test_a_small_slip_does_not_stop_a_game_for_a_better_move(text):
    assert not u._worth_saying({"caption": text, "rule_name": "R12_blunder"}, "inaccuracy")


@pytest.mark.parametrize("text", VERDICTS)
def test_on_a_real_mistake_the_coach_is_not_silent(text):
    assert u._worth_saying({"caption": text, "rule_name": "R12_blunder"}, "mistake")


def test_a_small_slip_with_its_reason_is_said():
    assert u._worth_saying({
        "caption": "Rf1 was a small mistake — you moved your rook away from defending h2.",
        "rule_name": "R12_blunder"}, "inaccuracy")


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


def test_a_proved_reason_always_wins():
    decision = _decide(BARE, _reason())
    assert decision["layer"] == "advisory" and decision["text"] == _reason()["words"]
    assert decision["proof"]["caption_verified"]


def test_with_no_reason_a_real_mistake_still_gets_the_caption():
    assert _decide(BARE, None)["text"] == BARE["caption"]


def _practice(history, fen):
    return {"pwc2": True, "move_history": history}, {"fen": fen, "user_color": "white", "replies": []}


def test_the_other_half_of_the_students_own_swap_is_not_called_a_loss():
    fen = "rnbqkb1r/pp3pp1/2p2B1p/3p4/3P4/2N2N2/PP2PPPP/R2QKB1R b KQkq - 0 7"
    session, practice = _practice([{"by": "coach", "move": "Qxf6", "uci": "d8f6", "fen_before": fen}], fen)
    assert op.position_note(session, practice) == "Good, we’re level. Now get your king safe."


def test_a_quiet_first_move_by_the_coach_needs_no_words():
    fen = "rnbqkb1r/pp3pp1/2p2B1p/3p4/3P4/2N2N2/PP2PPPP/R2QKB1R b KQkq - 0 7"
    session, practice = _practice([{"by": "coach", "move": "a6", "uci": "a7a6", "fen_before": fen}], fen)
    assert op.position_note(session, practice) is None


def _plain(fen, uci, **ev):
    return u.plain_words(fen, uci, {"eval_before": 0, "eval_after": -2, **ev})


def test_a_dropped_piece_is_named():
    said = _plain(LOSES_A_KNIGHT, "a2a3", best_move="Nd4")
    assert said["words"] == "Now I can take your knight on f3."


def test_a_missed_mate_is_named():
    fen = "6k1/5ppp/8/8/8/8/5PPP/4R1K1 w - - 0 1"
    said = _plain(fen, "h2h3", eval_before=100.0, eval_after=5.0, best_move="Re8#")
    assert said["words"] == "You could force checkmate here, starting with Re8#."
    assert u._better_move_squares(fen, "Re8#", said["words"]) == {"from": "e1", "to": "e8"}


def test_the_better_move_is_the_last_resort():
    import chess
    said = _plain(chess.STARTING_FEN, "a2a3", best_move="e4", line_played=["e5"])
    assert said == {"kind": "better_move", "words": "e4 was better here."}


def test_the_engine_disagreeing_with_itself_says_nothing():
    import chess
    assert _plain(chess.STARTING_FEN, "e2e4", best_move="e4") is None


def test_the_board_points_only_at_a_move_the_words_named():
    import chess
    assert u._better_move_squares(chess.STARTING_FEN, "e4", "Now I can take your pawn on e4.") is None
    assert u._better_move_squares(chess.STARTING_FEN, "e4", "a3 was a mistake. e4 was better.") == {"from": "e2", "to": "e4"}


def test_a_real_mistake_is_never_met_with_silence():
    decision = u.select_unified_decision(
        game_mode="coach", eval_valid=True,
        eval_result={"eval_before": 0.0, "eval_after": -3.0, "depth": 10},
        caption={"verified": False}, coaching_decisions=[], user_color="white",
        user_rating=1100, coaching_context=None, reason=None,
        plain={"kind": "better_move", "words": "e4 was better here."})
    assert decision["text"] == "e4 was better here."
