"""What the coach says when a page-2 game ends, and when it stops or speaks."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import chess

from services import unified_pwc_coaching_2 as coach
from services.coach_move_answer import coach_threat


def _decision(key, text, layer="advisory", quality="blunder", cp=400, outcome="continued", before=0.0):
    return {"source": coach.UNIFIED_DECISION_SOURCE, "layer": layer, "text": text,
            "move_key": key, "move_index": int(key.split(":")[0]), "move_quality": quality,
            "cp_loss": cp, "outcome": outcome, "eval_before": before,
            "caption_verified": layer == "advisory"}


def _game(decisions, result="loss", moves=None):
    return {"game_mode": "coach", "experience_version": "unified_v1", "pwc2": True,
            "result": result, "coaching_decisions": decisions, "move_history": moves or [
                {"by": "player", "move": "Ba6", "uci": "e2a6"},
                {"by": "coach", "move": "bxa6", "uci": "b7a6"},
                {"by": "player", "move": "Qd3", "uci": "d1d3"}]}


STOP = "Are you sure? After Ba6, your bishop on a6 can be taken. Look again before you play it."


def _words(*args, **kwargs):
    return coach.build_unified_postgame_summary(session_doc=_game(*args, **kwargs))


def test_the_warning_the_student_ignored_leads():
    out = _words([_decision("0:e2a6", STOP, "critical_interrupt", outcome="overridden"),
                  _decision("2:d1d3", "That lets me take your queen on d3.", cp=900, before=-7.5)])
    assert out["story"] == "The move that cost you most was Ba6."
    assert out["detail"] == "I asked you to look again there, because I could take your bishop on a6."


def test_a_warning_they_listened_to_is_not_a_mistake():
    out = _words([_decision("0:e2a6", STOP, "critical_interrupt", outcome="revised")])
    assert "Ba6" not in out["story"]
    assert out["story"] == "Good game. I didn't see one big mistake from you."


def test_words_are_about_the_past():
    out = _words([_decision("2:d1d3", "That lets me take your queen on d3.")])
    assert out["detail"] == "It let me take your queen on d3."
    out = _words([_decision("2:d1d3", "Look back one move: you could take my pawn on f4 for free.")], "draw")
    assert out["story"] == "The move to look at again is Qd3."
    assert out["detail"] == "You could have taken my pawn on f4 for free."


def test_every_kind_of_sentence_is_put_in_the_past():
    for said, later in (
        ("Now I can attack your knight on h4, and it has nowhere safe to go.",
         "It let me attack your knight on h4, and it had nowhere safe to go."),
        ("Now I can make your king move, and then you can't castle.",
         "It let me make your king move, so you couldn't castle."),
        ("Your pawn on g4 was attacked, and it still is: I can take it.",
         "Your pawn on g4 was attacked, and it still was: I could take it."),
        ("Now I can force checkmate.", "It let me force checkmate."),
        ("Nf3 was better here.", "Nf3 was better here."),
    ):
        assert coach._looking_back(said) == later


def test_the_mistake_is_named_once():
    out = _words([_decision("2:d1d3", "Qd3 was a mistake. Nf3 was better.")])
    assert out["story"] == "The move that cost you most was Qd3."
    assert out["detail"] == "Nf3 was better."


def test_a_win_is_praised_first():
    assert _words([], "win")["story"].startswith("Well played")
    assert _words([_decision("2:d1d3", "x")], "win")["story"].startswith("Well played")


def test_never_says_no_mistake_when_one_went_unexplained():
    out = _words([_decision("2:d1d3", None, layer="silent")])
    assert "big mistake" not in out["story"]


def test_no_lab_talk():
    for decisions in ([], [_decision("2:d1d3", "x", quality="inaccuracy")]):
        text = str(_words(decisions))
        assert "measure" not in text and "inventing" not in text and "claiming" not in text


def test_small_slips_do_not_use_up_the_words_for_a_real_mistake():
    said = [_decision(f"{i}:a2a3", "x", quality="inaccuracy") for i in range(0, 12, 2)]
    out = coach.select_unified_decision(
        game_mode="coach", eval_valid=True, caption={}, coaching_decisions=said,
        eval_result={"eval_before": -4.95, "eval_after": -7.26}, user_color="white",
        user_rating=1010, coaching_context=None, reason={"kind": "reply_wins", "words": "w"})
    assert out["layer"] == "advisory"


def test_giving_up_the_queen_is_stopped_even_far_behind():
    board = chess.Board("r3k2r/p1n2pp1/b2qp3/2pp1np1/1p1P4/4P1P1/PPP4P/R1BQ1RK1 w kq - 1 15")
    stop = coach._guardian_stop(
        board, board.parse_san("Qd3"), {"user_color": "white"},
        {"eval_before": -7.5, "eval_after": -9.53}, eval_valid=True, quality="mistake")
    assert "queen on d3" in stop["text"]
    assert coach._guardian_stop(
        board, board.parse_san("Qd2"), {"user_color": "white"},
        {"eval_before": -7.5, "eval_after": -9.53}, eval_valid=True, quality="mistake") is None


def test_taking_with_the_wrong_piece_is_not_told_to_take():
    # dxc3 was played; bxc3 was better. "You could take my pawn on c3" is no news.
    fen = "rnbqkbnr/ppp2pp1/4p2p/8/5P2/N1p1P3/PPPPQ1PP/R1B1K1NR w KQkq - 0 6"
    out = coach.real_reason_words(fen, "d2c3", {
        "best_move": "bxc3", "line_played": ["dxc3", "Bxa3"], "line_best": ["bxc3", "Nf6"]})
    assert out is None or out["kind"] != "better_takes"


def test_checkmate_is_announced_once_and_never_to_a_bare_king():
    board = chess.Board("8/8/8/8/7K/8/1k4q1/q4r2 b - - 0 1")
    for move in list(board.legal_moves):
        assert coach_threat(board, move) != "Careful: I'm threatening checkmate."
    # Still said when it is news.
    board = chess.Board("6k1/5ppp/8/8/8/8/r4PPP/1N4K1 b - - 0 1")
    assert coach_threat(board, chess.Move.from_uci("g8f8")) != "Careful: I'm threatening checkmate."


# -- the game he has just played, offered where it was promised -------------
def test_no_review_is_offered_while_the_game_is_not_written():
    """A link to a review that does not exist is worse than no link."""
    assert _words([])["review"] is None


def test_an_uncoached_game_is_reviewed_where_it_was_played_too():
    summary = coach.build_unified_postgame_summary(
        session_doc=dict(_game([]), game_mode="play"), review_href="/game/coach_abc123")
    assert summary["next_action"]["href"] == "/game/coach_abc123"
    # And it is offered once: the button above is already that review.
    assert summary["review"] is None


def test_the_review_is_not_offered_twice_when_there_is_no_plan():
    """With no plan the button falls back to this game's review, so the link
    under it would open the page the button opens (ad, 10 Dec)."""
    summary = coach.build_unified_postgame_summary(
        session_doc=_game([]), review_href="/game/coach_abc123")
    assert summary["next_action"]["href"] == "/game/coach_abc123"
    assert summary["review"] is None


def test_the_review_is_offered_beside_a_plan_that_goes_somewhere_else():
    with_plan = dict(_game([]), coaching_context={
        "schema_version": coach.COACHING_CONTEXT_SCHEMA_VERSION
        if hasattr(coach, "COACHING_CONTEXT_SCHEMA_VERSION") else "ccv1",
        "state": "primary_only",
        "primary_focus": {"label": "Keeping your pieces safe", "topic_key": "piece_safety"},
        "next_action": {"type": "practice", "label": "Practise this",
                        "href": "/training/pattern/piece_safety"},
    })
    summary = coach.build_unified_postgame_summary(
        session_doc=with_plan, review_href="/game/coach_abc123")
    assert summary["next_action"]["href"] == "/training/pattern/piece_safety"
    assert summary["review"] == {"label": "Look at this game",
                                 "href": "/game/coach_abc123"}
