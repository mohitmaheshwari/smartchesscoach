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


@pytest.mark.parametrize("user,said", [(True, "Your pawn"), (False, "Their pawn")])
def test_a_promotion_is_called_one(user, said):
    fen = "5rk1/P3bppp/8/8/4q3/6P1/3n1P1P/6K1 w - - 1 31"
    rule, text = _good_caption(_inputs(fen, "a8=Q", user=user))
    assert text.startswith(said) and "became a queen" in text
    assert "rook can take it" in text


def test_opening_advice_stays_in_the_opening():
    # a51c794e 25.a4 and 30...Nd2.
    late = "5rk1/4bppp/8/8/4q3/P5P1/3n1P1P/5RK1 w - - 4 25"
    assert _good_caption(_inputs(late, "a4")) == (None, None)
    rule, text = _good_caption(
        _inputs("5rk1/P3bppp/8/8/4q3/6P1/5P1P/5nK1 b - - 4 30", "Nd2", user=False))
    assert "out into the game" not in text
    # It is still said where it belongs.
    assert _good_caption(_inputs(chess.STARTING_FEN, "Nc3"))[0] == "good_develop"


def test_a_rook_behind_its_own_pawn_eyes_nothing():
    fen = "r2qk2r/4bppp/2n2n2/2p5/8/P2P1NP1/1P2PPBP/R1BQ1RK1 w kq - 0 18"
    assert _good_caption(_inputs(fen, "Rb1")) == (None, None)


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
