"""A live comment says why a move was wrong, or the coach stays quiet."""
import chess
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
    assert said == {"kind": "better_move", "words": "e4 was better here. It puts a pawn in the middle and lets your bishop out."}


def test_the_queen_out_too_soon():
    import chess
    start = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
    assert _plain(start, "d1h5", best_move="Nf3", line_played=["d6"])["words"] == (
        "Nf3 was better here. Bring out your knights and bishops before your queen.")
    # Not when the queen takes something, or when a pawn move was the better one.
    assert not u._queen_out_too_soon(chess.Board(start), chess.Move.from_uci("d1h5"), "d4")
    takes = chess.Board("rnb1kbnr/pppp1ppp/8/4p3/4P2q/8/PPPP1PPP/RNBQKBNR w KQkq - 0 3")
    assert not u._queen_out_too_soon(takes, chess.Move.from_uci("g1f3"), "Nc3")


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


@pytest.mark.parametrize("fen, move, best, played_line, best_line, words", [
    ("3r1rk1/1Bpqbpp1/p2p1n1p/1p5b/1n2P2B/2N2N1P/PPPQ1PP1/3RR1K1 w - - 6 18", "a3", "e5",
     ["Bxf3"], ["e5", "Nh7", "g4", "Bg6"], "e5 was better here. It attacks my knight on f6."),
    ("r3k2r/1p1b1p2/p3pq1p/2bp2p1/3nP3/2NB1N2/PPP1QPPP/R4RK1 w kq - 1 15", "Qd1", "Nxd4",
     ["Nxf3+", "Qxf3"], ["Nxd4", "Bxd4"],
     "Nxd4 was better here. It takes my knight, which was about to take your queen on e2."),
    # The rook it attacks is not the point: the attacker is simply taken.
    ("8/5p1k/p5p1/5r1p/1P5P/2p3P1/3r1PK1/5R2 w - - 0 47", "Kg1", "g4",
     ["c2", "f4"], ["g4", "hxg4", "Kg3"], "g4 was better here."),
    # The queens come off after the move played, too.
    ("3n1rk1/6q1/pn2p3/8/2RP1P1p/b1PB4/P5QP/5RK1 w - - 2 30", "Rc7", "Qxg7+",
     ["Qxg2+"], ["Qxg7+", "Kxg7"], "Qxg7+ was better here."),
])
def test_the_better_move_says_what_it_does(fen, move, best, played_line, best_line, words):
    uci = chess.Board(fen).parse_san(move).uci()
    said = u.better_move_words(
        fen, uci, {"best_move": best, "line_played": played_line, "line_best": best_line})
    assert said == words
    assert u._better_move_squares(fen, best, said)


@pytest.mark.parametrize("review, said", [
    # The coach took this pawn with its knight, under words that named exf5.
    ("exf5 takes your pawn on f5.", "That lets me take your pawn on f5."),
    ("It lets Qxe2+ take your knight on e2.", "That lets me take your knight on e2."),
    ("Your queen was guarding the knight on c3. Now Bxc3 takes it.",
     "Your queen was guarding the knight on c3. Now I can take it."),
    ("Your rook on c4 was attacked, and it still is: Nxc4 takes it.",
     "Your rook on c4 was attacked, and it still is: I can take it."),
    ("It blocks your rook from guarding the pawn on e5, so Nxe5 takes it.",
     "That blocks your rook from guarding the pawn on e5, so I can take it."),
    ("Then f3 attacks your knight on e4, and it has nowhere safe to go.",
     "Now I can attack your knight on e4, and it has nowhere safe to go."),
])
def test_the_coach_does_not_promise_one_capture(review, said):
    assert u._in_my_words(review) == said


def test_the_newer_reasons_are_in_the_coachs_own_voice():
    assert u._in_my_words("Bxd2+ makes your king move, so you can't castle any more.") == (
        "Now I can make your king move, and then you can't castle.")
    for kind in ("trades_first", "centre_pawn", "brings_out", "doubles_pawns"):
        assert kind in u._BETTER_DOES
