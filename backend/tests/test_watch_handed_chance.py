"""A chance the opponent handed over is taught even when the student ends only level or a
little ahead, if a 600-1500 player can see it.

Mohit, 2026-12-22, on his game (move 20, Bxd5): "watch should teach this that there was a
chance in the game that we didn't see". Watch counted a chance only when the student stood
1.5 pawns or more ahead after the opponent's move. Bxd5 cost White about 1.5 pawns and left
Black only a little better, so it was never a chance.

Now: counted by what the opponent's move cost them, with the student at least level. Below
1.5 pawns ahead it is told as a chance only when the better move shows its gain by the
student's next move; otherwise the stop stays "a stronger move", as before.

Positions and lines are hand-built; no game of a real student is used.
Run: python -m pytest backend/tests/test_watch_handed_chance.py
"""
import os
import sys

import chess

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from services.watch_session import picker  # noqa: E402
from services.watch_session.lines import gain_shows_at  # noqa: E402

FEN = "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3"
START = chess.Board().fen()


def _w(captures=(), shown=6, mate=False, end_fen=START):
    return {"captures": list(captures), "shown_plies": shown, "ends_in_mate": mate, "end_fen": end_fen}


def _cap(i, by, took):
    return {"i": i, "san": "x", "by": by, "took": took}


# --- gain_shows_at -------------------------------------------------------------------------

def test_a_piece_won_at_once_and_kept_shows_at_the_first_move():
    assert gain_shows_at(_w([_cap(0, "mover", "knight")]), chess.WHITE) == 0


def test_a_trade_in_progress_is_not_a_gain():
    # Nxd5 exd5: a knight each, nothing won.
    assert gain_shows_at(_w([_cap(0, "mover", "knight"), _cap(1, "other", "knight")]), chess.WHITE) is None


def test_a_gain_that_shows_only_late_is_reported_late():
    w = _w([_cap(0, "mover", "pawn"), _cap(1, "other", "pawn"), _cap(4, "mover", "rook")], shown=6)
    assert gain_shows_at(w, chess.WHITE) == 4


def test_mate_by_the_mover_counts_and_mate_against_it_does_not():
    mated_black = "7k/6Q1/6K1/8/8/8/8/8 b - - 0 1"       # Black to move and mated
    assert gain_shows_at(_w(shown=3, mate=True, end_fen=mated_black), chess.WHITE) == 2
    assert gain_shows_at(_w(shown=3, mate=True, end_fen=mated_black), chess.BLACK) is None


# --- which candidates are chances -----------------------------------------------------------

def _row(ply, is_user, played, loss, best_cp):
    return {"ply": ply, "fen": FEN, "mover": "white", "is_user": is_user, "played": played, "T": "f1c4",
            "H": "f1c4", "nat": [["f1c4", 0.5]], "looks_free": [], "B": "f1c4",
            "best_cp": best_cp, "loss": loss, "levels": [1300, 1700]}


def _pair(student_best_cp, their_cost=200):
    return [_row(20, False, "d2d4", {"f1c4": 0, "d2d4": their_cost}, best_cp=100),
            _row(21, True, "d2d4", {"f1c4": 0, "d2d4": 200}, best_cp=student_best_cp)]


def _kinds(rows):
    out = {}
    for c in picker._candidates(rows):
        out.setdefault(c["ply"], []).append(c["kinds"][0])
    return out


def test_a_chance_that_leaves_the_student_a_little_ahead_is_tried_first():
    # The usual stop stays behind it, and the opponent's move keeps its own candidate:
    # either goes only once the chance survives the deeper look (measured 2026-12-22: 16
    # stops were lost when they were removed before it).
    kinds = _kinds(_pair(80))
    assert kinds[21] == ["their_gift", "played_vs_stronger"]
    assert kinds[20] == ["played_vs_stronger"]


def test_a_clear_chance_still_replaces_both_at_once():
    kinds = _kinds(_pair(300))
    assert kinds[21] == ["their_gift"] and 20 not in kinds


def test_no_chance_when_the_student_is_still_behind():
    assert _kinds(_pair(-40))[21] == ["played_vs_stronger"]


def test_no_chance_when_the_opponent_move_cost_little():
    assert _kinds(_pair(80, their_cost=100))[21] == ["played_vs_stronger"]


# --- the findable test at line depth --------------------------------------------------------

def _judge_one(monkeypatch, student_best_cp, alt_captures):
    def fake_branch(eng, board, move, label, depth, game_line=None, took_on=None):
        if label == "played":
            return {"label": label, "uci": "", "san": board.san(move), "line_san": [board.san(move)],
                    "events": [], "mover_lost": ["pawn"], "other_lost": [], "ends_in_mate": False,
                    "material_for_mover": -1, "cp_at_end_for_mover": -300, "cp_for_mover": 300,
                    "happened": True, "captures": [_cap(1, "other", "pawn")], "shown_plies": 2, "end_fen": FEN}
        return {"label": label, "uci": "", "san": board.san(move), "line_san": [board.san(move)],
                "events": [], "mover_lost": [], "other_lost": [c["took"] for c in alt_captures],
                "ends_in_mate": False, "material_for_mover": 3, "cp_at_end_for_mover": 100,
                "cp_for_mover": 500, "happened": False, "captures": alt_captures, "shown_plies": 6,
                "end_fen": FEN}

    monkeypatch.setattr(picker, "branch", fake_branch)
    monkeypatch.setattr(picker, "best", lambda eng, board, depth: (None, 500, []))
    stops, dropped = picker.pick_stops(_pair(student_best_cp), [], None)
    return {s["ply"]: s for s in stops}


def test_a_chance_seen_by_the_next_move_is_taught_as_a_chance(monkeypatch):
    stops = _judge_one(monkeypatch, 80, [_cap(0, "mover", "knight")])
    assert stops[21]["kinds"] == ["their_gift"] and stops[21]["gain_ply"] == 0 and "their_move" in stops[21]
    assert 20 not in stops                     # one stop for one chance: the student's chair


def test_a_chance_that_needs_a_long_line_stays_a_stronger_move(monkeypatch):
    stops = _judge_one(monkeypatch, 80, [_cap(4, "mover", "knight")])
    assert stops[21]["kinds"] == ["played_vs_stronger"] and "their_move" not in stops[21]
    assert stops[20]["kinds"] == ["played_vs_stronger"]     # the opponent's stop is not lost


def test_a_clear_chance_is_taught_as_before_whatever_the_line(monkeypatch):
    # 1.5 pawns or more ahead: the rule from before, no findable test.
    stops = _judge_one(monkeypatch, 300, [_cap(4, "mover", "knight")])
    assert stops[21]["kinds"] == ["their_gift"] and "gain_ply" not in stops[21] and 20 not in stops


# --- a loss near the bar is scored again at line depth -------------------------------------

def _near(ply, is_user, loss):
    return {"ply": ply, "is_user": is_user, "fen": FEN, "played": "f1c4", "loss": {"f1c4": loss}}


def test_an_opponent_loss_near_the_bar_is_scored_again(monkeypatch):
    # Mohit's game, 20.Bxd5: the screen read 147 to 161 across runs against FAIL = 150.
    seen = []
    monkeypatch.setattr(picker, "_deep_loss", lambda eng, r: seen.append(r["ply"]) or 175)
    rows = [_near(38, False, 148), _near(39, True, 0)]
    out = picker._rescore_near_fail(rows, eng=object())
    assert seen == [38] and out[0]["loss"]["f1c4"] == 175 and out[0]["rescored"]
    assert rows[0]["loss"]["f1c4"] == 148          # the input rows are not changed


def test_a_loss_far_from_the_bar_or_a_students_move_is_left_alone(monkeypatch):
    monkeypatch.setattr(picker, "_deep_loss", lambda eng, r: (_ for _ in ()).throw(AssertionError("no search")))
    rows = [_near(38, False, 100), _near(39, True, 150), _near(40, False, 300), _near(41, True, 0)]
    assert picker._rescore_near_fail(rows, eng=object()) == rows


def test_with_no_engine_the_screen_number_stands():
    rows = [_near(38, False, 148), _near(39, True, 0)]
    assert picker._rescore_near_fail(rows, eng=None) == rows
