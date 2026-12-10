"""A better move with no reason to give is shown and asked about, or left unsaid."""

import chess
import pytest

from services import unified_pwc_coaching_2 as coach

CHECK = "4n2r/2p2pk1/3p4/2pR2Pp/8/5qPK/P2Q4/8 b - - 12 51"
KING_ONLY = "2kr4/pp5p/2n3pP/2p5/5P1b/8/P1KB3P/2Q2qNR b - - 3 25"
ATTACK = "3r1rk1/1Bpqbpp1/p2p1n1p/1p5b/1n2P2B/2N2N1P/PPPQ1PP1/3RR1K1 w - - 6 18"


@pytest.mark.parametrize("fen, best, line, asked", [
    (CHECK, "Qh1+", ["Qh1+", "Qh2"], "You could have played Qh1+. How would I get out of check?"),
    (KING_ONLY, "Qd3+", ["Qd3+", "Kb2"], "You could have played Qd3+. What would my king have to do?"),
    (ATTACK, "e5", ["e5", "Nh7"], "You could have played e5. What would it attack?"),
])
def test_one_question_the_board_can_answer(fen, best, line, asked):
    assert coach.better_move_question(fen, best, line) == asked
    move = chess.Board(fen).parse_san(best)
    assert coach._better_move_squares(fen, best, asked) == {
        "from": chess.square_name(move.from_square), "to": chess.square_name(move.to_square)}


@pytest.mark.parametrize("fen, best, line", [
    # The checking rook, and the queen, are simply taken.
    ("4n1kr/2prnpp1/1p1pq3/p4NP1/2P1PPQ1/2R4R/P5PK/8 b - - 4 31", "Rxh3+", ["Rxh3+", "Rxh3"]),
    ("3n1rk1/6q1/pn2p3/8/2RP1P1p/b1PB4/P5QP/5RK1 w - - 2 30", "Qxg7+", ["Qxg7+", "Kxg7"]),
    # An attack I would have ignored, and a move that attacks nothing.
    (ATTACK, "e5", ["e5", "a5"]),
    ("r1bqk1nr/pppp1pp1/2n4p/2b5/4PB1P/2N2N2/PP3PP1/R2QKB1R b KQkq - 0 8", "d6", ["d6", "Be2"]),
    (ATTACK, "e5", []),
    (chess.STARTING_FEN, "", []),
])
def test_otherwise_nothing(fen, best, line):
    assert coach.better_move_question(fen, best, line) is None


def test_a_bare_better_move_is_never_named():
    result = {"eval_before": 0.2, "eval_after": 2.0, "best_move": "d6", "line_best": ["d6", "Be2"]}
    fen = "r1bqk1nr/pppp1pp1/2n4p/2b5/4PB1P/2N2N2/PP3PP1/R2QKB1R b KQkq - 0 8"
    assert coach.plain_words(fen, "a7a5", result) is None
    said = coach.plain_words(CHECK, "h8g8", {
        "eval_before": -2.0, "eval_after": 1.0, "best_move": "Qh1+", "line_best": ["Qh1+", "Qh2"]})
    assert said["kind"] == "better_move_question"


def test_a_question_is_not_asked_when_the_board_is_gone():
    moves = [{"by": "player", "move": "Kg8", "uci": "g7g8", "fen_before": CHECK}]
    out = coach.build_unified_postgame_summary(session_doc={
        "experience_version": "unified_v1", "game_mode": "coach", "result": "loss",
        "user_color": "black", "move_history": moves, "coaching_decisions": [{
            "source": coach.UNIFIED_DECISION_SOURCE, "move_key": "0:g7g8", "move_index": 0,
            "layer": "advisory", "caption_verified": True, "move_quality": "blunder",
            "outcome": "continued", "eval_before": -2.0, "eval_after": 3.0, "best_move": "Qh1+",
            "text": "You could have played Qh1+. How would I get out of check?"}]})
    assert out["story"] == "The move that cost you most was Kg8." and out["detail"] is None
