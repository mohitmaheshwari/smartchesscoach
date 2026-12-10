"""Cards a student read that were not so: five whole games, 2026-12-10."""
import sys
from pathlib import Path

import chess
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import eval_trajectory, tactic_caption  # noqa: E402
from services.caption_pipeline import MoveInputs, _say_the_move_is_undone  # noqa: E402
from services.distilled_caption_service import (  # noqa: E402
    _facts_caption, _good_caption, try_distilled_caption)


def _inputs(fen, san, user=True, history=(), **more):
    board = chess.Board(fen)
    return MoveInputs(**{**dict(
        fen_before=fen, played_san=san, mover_is_user=user,
        mover_is_white=board.turn == chess.WHITE,
        user_color="white" if (board.turn == chess.WHITE) == user else "black",
        full_move_number=board.fullmove_number, move_history_san=list(history),
        allow_fresh_engine_verification=False), **more})


def _capture(*args, **kwargs):
    return _facts_caption(_inputs(*args, **kwargs))


def test_a_king_cannot_take_a_guarded_queen():
    # f0077c42 35...Qxf2+: the knight on g4 guards f2.
    fen = "8/p5pp/8/1k4N1/3q2n1/8/PP3PPP/4R1K1 b - - 1 35"
    text, rule = _capture(fen, "Qxf2+", user=False)
    assert rule == "facts:opp_capture_free" and "take back" not in text
    assert "nothing of theirs can take back" in _capture(fen, "Qxf2+")[0]


def test_a_capture_that_mates_is_left_to_the_checkmate_card():
    fen = "8/p5pp/8/1k4N1/6n1/8/PP3qPP/4R2K b - - 1 36"
    assert _capture(fen, "Qxe1#") is None
    assert try_distilled_caption(_inputs(fen, "Qxe1#", user=False)) is None


def test_taking_back_is_not_called_even():
    # a51c794e 15...Nxe5: a whole knight for a pawn.
    text, rule = _capture("r2qk2r/4bppp/2n2n2/1Rp1N3/8/P2P2P1/4PPBP/2BQ1RK1 b kq - 0 15",
                          "Nxe5", user=False, history=["Nxe5"])
    assert rule == "facts:opp_recapture" and "even" not in text and "level" not in text


def test_a_rook_for_a_knight_is_not_even():
    text, rule = _capture("5rk1/4bppp/P7/8/4q3/6P1/3n1P1P/5RK1 b - - 4 29", "Nxf1", user=False)
    assert rule == "facts:opp_capture_ahead" and "even" not in text


def test_behind_is_not_the_same_as_taking_back():
    # 442eac7e 8...Qxe5+: a pawn down before it, two up after.
    text, _ = _capture("rnb1kb1r/ppppqp1p/8/4NnP1/8/3P2P1/PPP3BP/RNBQK2R b KQkq - 0 8",
                       "Qxe5+", user=False, history=["g5"])
    assert "level" not in text and "nothing takes back" in text


def test_an_even_trade_still_is_one():
    assert "even trade" in _capture("6k1/5ppp/3r4/8/8/8/3R1PPP/3R2K1 b - - 0 1", "Rxd2")[0]


def test_giving_up_more_than_you_take_is_said():
    text, rule = _capture("6k1/5ppp/4p3/3p4/8/8/8/3R2K1 w - - 0 1", "Rxd5")
    assert rule == "facts:sacrifice" and "even" not in text


@pytest.mark.parametrize("user,said", [(True, "your pawn"), (False, "their pawn")])
def test_a_promotion_is_called_one(user, said):
    fen = "5rk1/P3bppp/8/8/4q3/6P1/3n1P1P/6K1 w - - 1 31"
    rule, text = _good_caption(_inputs(fen, "a8=Q", user=user))
    assert said in text and "became a queen" in text
    assert "rook can take it" in text


def test_opening_advice_stays_in_the_opening():
    # a51c794e 25.a4 and 30...Nd2.
    late = "5rk1/4bppp/8/8/4q3/P5P1/3n1P1P/5RK1 w - - 4 25"
    said = _good_caption(_inputs(late, "a4"))[1]
    assert "other pieces out" not in said and "A pawn can never go back" in said
    rule, text = _good_caption(
        _inputs("5rk1/P3bppp/8/8/4q3/6P1/5P1P/5nK1 b - - 4 30", "Nd2", user=False))
    assert "out into the game" not in text
    # It is still said where it belongs.
    assert _good_caption(_inputs(chess.STARTING_FEN, "Nc3"))[0] == "good_develop"


def test_a_rook_behind_its_own_pawn_eyes_nothing():
    fen = "r2qk2r/4bppp/2n2n2/2p5/8/P2P1NP1/1P2PPBP/R1BQ1RK1 w kq - 0 18"
    assert "eyes a target" not in _good_caption(_inputs(fen, "Rb1"))[1]


def test_a_bishop_that_just_left_has_not_come_back():
    said = _say_the_move_is_undone({"piece": "bishop", "home": "e6"}, False)
    assert said == "Their bishop was better on e6. The move loses time."


def test_six_hundredths_of_a_pawn_is_not_six_pawns():
    def trouble(evals, at):
        return eval_trajectory.detect_trajectory(
            [{"move_number": n, "eval_before": e} for n, e in enumerate(evals, 1)], at, True)
    level = [0, -6, -60, -48, -6, -20, -30, -10]
    assert not trouble(level, 8)["position_was_already_losing"]
    lost = [-400] * 30
    assert trouble(lost, 8)["position_was_already_losing"]
    # "A few moves ago" is a few.
    assert trouble(lost, 30)["losing_since_move"] is None
    assert trouble([0] * 5 + [-400] * 5, 9)["losing_since_move"] == 6
    # Play with Coach passes pawns.
    assert trouble([-4.5] * 8, 8)["position_was_already_losing"]


def test_a_mate_in_one_is_called_checkmate():
    fen = "6k1/5ppp/8/8/8/8/5PPP/4R1K1 w - - 0 1"
    said, _ = tactic_caption.describe(
        {"motif": "back_rank_mate", "kind": "missed", "move": "Re8#", "facts": {}, "at_ply": 0},
        fen_before=fen, played_san="h3", mover_is_user=True)
    assert "checkmate" in said and "cannot be stopped" not in said


def _check(fen, san):
    from services.caption_facts import ways_out_of_check
    board = chess.Board(fen)
    board.push_san(san)
    return ways_out_of_check(board)


@pytest.mark.parametrize("fen, san, ways", [
    # A pawn's check cannot be blocked, but this pawn can be taken.
    ("2k5/r7/1RPP4/1K6/1B6/8/8/8 w - - 1 59", "d7+", ["move the king", "take the pawn"]),
    # A queen next to the king, guarded: only the king can move.
    ("8/8/4npk1/3Kb1n1/5q2/8/8/8 b - - 9 58", "Qd4+", ["move the king"]),
    # The king is shut in: only a block.
    ("5r1k/1p1qN2p/p3R1p1/8/7n/6R1/PP3P2/4Q1K1 w - - 1 35", "Qe5+", ["block the check"]),
])
def test_a_check_names_only_the_ways_out_that_are_there(fen, san, ways):
    from services.caption_rules import _r06_render
    assert _check(fen, san) == ways
    board = chess.Board(fen)
    board.push_san(san)
    said = _r06_render({"played_san": san, "fen_after": board.fen(), "mover_is_user": True}).caption
    assert said == f"{san} is check. They have to {' or '.join(ways)}.".replace("the king", "their king")


def test_a_check_is_not_a_calm_move():
    assert _good_caption(_inputs("5r1k/1p1qN2p/p3R1p1/8/7n/6R1/PP3P2/4Q1K1 w - - 1 35", "Qe5+")) == (None, None)


@pytest.mark.parametrize("fen, san, user, said", [
    ("8/3k1K2/6P1/2B5/1P6/8/8/8 w - - 5 66", "g7", True, "one step from becoming a queen"),
    ("2k2r2/pp1b2bp/2p1p3/3p2Nn/3P1P1P/2NBP3/PPP5/2K4R b - - 0 20", "h6", False,
     "attacks your knight with a pawn"),
    ("4r1k1/1pq2p1p/p5p1/2bPpb2/2P5/P5P1/1P3PBP/2RQ1RK1 w - - 1 20", "b4", True,
     "attacks their bishop with a pawn"),
    ("6k1/2p2p2/4p3/1nn3P1/5P2/6K1/8/b7 b - - 0 39", "f6", True, "A pawn can never go back"),
])
def test_a_pawn_push_late_in_the_game_says_what_it_did(fen, san, user, said):
    rule, caption = _good_caption(_inputs(fen, san, user))
    assert said in caption and "space" not in caption


def test_the_student_is_told_to_bring_pieces_out_while_one_is_at_home():
    """The advice is for the student, so it is the student's pieces that count."""
    rule, caption = _good_caption(_inputs(
        "r1bq1rk1/pp1pbpp1/2n1pn1p/2p5/2B1P2B/2NP1N2/PPP2PPP/R2QK2R w KQ - 2 8", "h3", False))
    assert rule == "opp_space"


def test_where_the_piece_was_better_is_not_which_move_was_better():
    from services.card_reason import it_was_already_decided
    assert it_was_already_decided(
        "Your queen was better on b4. The move loses time. Qb7 was better.", 900, 800).endswith(
        "Qb7 was better. You were still winning.")
