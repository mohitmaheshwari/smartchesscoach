"""Home 2's lesson comes from the move's checked reason, not its label.

The tester, 14 Dec 2026: at 24.Nxf1 Home 2 taught "look for the one that hits
two things at once". The review card for the move proves something else: Nxe4
was better, it takes the bishop on e4 and comes out ahead.

Run: python -m pytest tests/test_moment_reason.py
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services import home_two_student as h2  # noqa: E402
from services import moment_reason as mr  # noqa: E402

# The tester's game, rebuilt from the review's move list and analysed by
# stockfish_service at production depth (15 Dec 2026).
NXF1 = {
    "fen_before": "r2qk1B1/ppp5/7p/3pp3/1P2b1P1/2P5/P2NQ3/R3Kn2 w Qq - 0 24",
    "best_move": "Nxe4",
    "pv_after_played": ["Qh4+", "Kd1", "Qf6", "Nd2", "O-O-O", "Nxe4", "dxe4+",
                        "Kc2", "Rxg8", "Qxe4", "Qe6", "Qf5"],
    "pv_after_best": ["Qh4+", "Qf2", "Qxf2+", "Kxf2", "Ke7", "Bxd5", "Rf8+",
                      "Ke2", "c6", "Bb3", "Rf4", "Rxf1"],
}


def _moment(**extra):
    return {"game_id": "galsanje", "ply": 47, "fen": NXF1["fen_before"],
            "played": {"uci": "d2f1", "san": "Nxf1"}, "pattern": "missed_tactic",
            "orientation": "white", "href": "/game/galsanje?move=24", **extra}


def test_the_lesson_is_the_review_cards_reason():
    reason = mr.reason_for(_moment(), NXF1)
    assert reason["said"] == "Nxe4 was better. It takes the bishop on e4 and comes out ahead."
    assert reason["line"][:2] == ["Nxe4", "Qh4+"]
    assert reason["habit"] == mr.CAPTURE_HABIT
    assert ["d2", "e4", "green"] in reason["arrows"]


def test_no_fork_lesson_without_a_fork():
    one = _moment()
    assert "two things at once" not in h2.habit(one)
    one["reason"] = mr.reason_for(one, NXF1)
    assert h2.habit(one) == mr.CAPTURE_HABIT


def test_after_he_answers_he_sees_the_better_move_and_the_line():
    one = _moment()
    one["reason"] = mr.reason_for(one, NXF1)
    # Typed words with nothing a board can check get one follow-up first
    # (coordinator, 14 Dec); the lesson comes with the answer to it.
    assert h2.reply_turns(one, "", "I wanted to trade")[-1]["id"] == h2.FOLLOW
    typed = h2.after_the_second_question(one, h2.FOLLOW, {"said": "I wanted to trade"})
    for turns in (h2.reply_turns(one, "missed", ""), h2.reply_turns(one, "unsure", ""), typed):
        board = next(t for t in turns if t.get("id") == h2.LESSON)
        assert board["fen"] == NXF1["fen_before"]
        assert board["replaces"] == "s1"
        assert ["d2", "e4", "green"] in board["arrows"]
        assert board["note"].startswith("Nxe4 was better.")
        # No bare list of moves under it (the 2 Oct rule; dropped 18 Dec).
        assert "One way it goes" not in board["note"]
        closing = next(t for t in turns if t.get("id") == "s1r")
        assert mr.CAPTURE_HABIT in closing["lines"]


def test_when_their_capture_is_shown_the_better_move_is_still_named():
    one = _moment()
    one["reason"] = mr.reason_for(one, NXF1)
    from unittest import mock
    with mock.patch.object(
            h2, "taker", return_value={"from": "d8", "to": "h4", "theirs": "queen",
                                       "his": "king", "fen": NXF1["fen_before"],
                                       "orientation": "white",
                                       "side_to_move": "black",
                                       "last_move": ["d2", "f1"]}):
        turns = h2.reply_turns(one, "missed", "")
    closing = next(t for t in turns if t.get("id") == "s1r")
    # No bare move list (18 Dec), and never the move bare: what it does, proved (22 Dec).
    assert closing["lines"][0] == "Nxe4 was better: it takes the bishop on e4 and comes out ahead."


def test_nothing_is_claimed_when_the_prover_stands_behind_nothing():
    one = _moment()
    assert mr.reason_for(one, {**NXF1, "best_move": "Nxf1"}) is None
    turns = h2.reply_turns(one, "missed", "")
    assert not any(t.get("id") == h2.LESSON for t in turns)
    assert h2.habit(one) == h2.GENERAL_TEACH


class _Analyses:
    def __init__(self, rows):
        self.rows = rows

    async def find_one(self, *_a, **_k):
        return {"stockfish_analysis": {"move_evaluations": self.rows}}


class _Db:
    def __init__(self, rows):
        self.game_analyses = _Analyses(rows)


def test_their_answer_is_marked_as_theirs():
    from unittest import mock
    one = _moment()
    with mock.patch("services.card_reason.proved_reason",
                    return_value={"kind": "reply_wins",
                                  "played": "Qh4+ takes your bishop on g8.",
                                  "arrows": []}):
        reason = mr.reason_for(one, NXF1)
    # Qh4+ is not a capture, so the card's words are kept, led in after his.
    # Nothing about Nxe4 is proved here, so the sentence ends on the habit,
    # never on a bare "Nxe4 was better." (22 Dec).
    assert reason["said"] == ("After your Nxf1, Qh4+ takes your bishop on g8. "
                              "Before you move, look at every check they get next.")
    assert reason["their_said"] == "After your Nxf1, Qh4+ takes your bishop on g8."


def test_their_take_back_is_said_as_theirs():
    """Coordinator, 15 Dec: "Then Nxe5 takes your knight on e5" read as if
    his own Nxe5 took his own knight."""
    import chess
    fen = "r1bqkb1r/pppp1ppp/2n2n2/4p3/4P3/2N2N2/PPPP1PPP/R1BQKB1R b KQkq - 5 4"
    board = chess.Board(fen)
    after = board.copy()
    after.push_san("Nxe4")
    said = mr._their_answer(board, after, after.parse_san("Nxe4"), "Nxe4",
                            "Nxe4 takes your knight on e4.")
    assert said == "After your Nxe4, their knight takes back on e4."
    quiet = chess.Board("r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R b KQkq - 3 3")
    after = quiet.copy()
    after.push_san("Nd4")
    said = mr._their_answer(quiet, after, after.parse_san("Nxd4"), "Nd4",
                            "Nxd4 takes your knight on d4.")
    assert said == "After your Nd4, their knight takes your knight on d4."


@pytest.mark.asyncio
async def test_the_reason_is_found_on_the_board_not_the_move_counters():
    row = {**NXF1, "fen_before": NXF1["fen_before"].rsplit(" ", 2)[0] + " 3 99",
           "move": "Nxf1"}
    theirs = {**row, "is_opponent_move": True, "best_move": "Qh4+"}
    moments = [_moment()]
    await mr.attach(_Db([theirs, row]), moments)
    assert moments[0]["reason"]["best_san"] == "Nxe4"


@pytest.mark.asyncio
async def test_a_mate_moment_keeps_its_own_lesson():
    moments = [_moment(mate={"san": "Qh4", "by": "Black"})]
    await mr.attach(_Db([{**NXF1, "move": "Nxf1"}]), moments)
    assert "reason" not in moments[0]


# ------------------------------------------- 18 Dec: "X was better" says only what is proved

import chess  # noqa: E402

from services import moment_reason as _mr  # noqa: E402


def test_a_capture_taken_straight_back_is_named_as_a_trade():
    # Black's queen takes the white queen on f2 with check; the king takes back.
    board = chess.Board("6k1/8/1q6/8/8/8/5Q2/6K1 b - - 0 1")
    best = board.parse_san("Qxf2+")
    assert _mr.better_words(board, best, ["Kxf2"]) == "Qxf2+ was better: it trades queens, and Kxf2 takes back."


def test_a_capture_that_is_not_taken_back_is_not_called_a_trade():
    board = chess.Board("6k1/8/1q6/8/8/8/5N2/6K1 b - - 0 1")
    best = board.parse_san("Qxf2+")
    assert _mr.better_words(board, best, ["Kh1"]) == "Qxf2+ was better."


def test_a_quiet_move_is_just_better():
    board = chess.Board("6k1/8/1q6/8/8/8/5Q2/6K1 b - - 0 1")
    assert _mr.better_words(board, board.parse_san("Qb1+"), ["Kh2"]) == "Qb1+ was better."


def test_a_gap_under_the_naming_bar_says_no_better_move(monkeypatch):
    import services.card_reason as cr
    monkeypatch.setattr(cr, "proved_reason", lambda *a, **k: {"kind": "k", "better": "it wins a pawn"})
    one = {"fen": "6k1/8/1q6/8/8/8/5Q2/6K1 b - - 0 1", "played": {"san": "Kh8"}}
    entry = {"best_move": "Qb1+", "pv_after_best": ["Kh2"], "pv_after_played": ["Qa2"]}
    assert _mr.reason_for(one, {**entry, "cp_loss": 40}) is None
    shown = _mr.reason_for(one, {**entry, "cp_loss": 120})
    assert shown and shown["said"].startswith("Qb1+ was better.")


def test_no_bare_move_list_is_added():
    reason = {"said": "Qxf2+ was better: it trades queens, and Kxf2 takes back.", "best_uci": "b6f2",
              "best_san": "Qxf2+", "better_words": "Qxf2+ was better: it trades queens, and Kxf2 takes back.",
              "line": ["Qxf2+", "Kxf2", "Bb4", "a3"]}
    note = _mr.lesson_board({"reason": reason, "fen": "6k1/8/1q6/8/8/8/5Q2/6K1 b - - 0 1"}, "t")["note"]
    assert "One way it goes" not in note
    from services.home_two_student import better
    assert better({"reason": reason}) == "Qxf2+ was better: it trades queens, and Kxf2 takes back."
