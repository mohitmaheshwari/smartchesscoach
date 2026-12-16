"""A move that keeps a forced mate is never graded a missed mate.

Mohit, 2026-12-16, game c6aae400 move 18: f6 was badged "Blunder" while Black
still mated. The search after f6 at analysis depth (18) sees only +12 for Black;
depth 22 finds the mate. Rxa2, the best move, mates in 6 at every depth.
So "missed mate" fired because the search did not reach a mate that was there.
"""
import os

import chess
import pytest

import stockfish_service as ss
from stockfish_service import CONFIRM_DEPTH, mate_still_there

BEFORE_F6 = "r4rk1/1pp2ppp/2n1b3/1p4N1/5B2/5PK1/Pq4PP/8 b - - 1 18"


class _Engine:
    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def evaluate_position(self, board, depth):
        self.asked.append(depth)
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


class TestMateStillThere:
    BOARD = chess.Board()

    def test_the_second_look_finds_the_mate_for_the_mover(self):
        eng = _Engine((-9830, -17))
        assert mate_still_there(eng, self.BOARD, mover_is_white=False, mate_after=None) == -17
        assert eng.asked == [CONFIRM_DEPTH]

    def test_a_mate_for_the_other_side_is_not_kept(self):
        assert mate_still_there(_Engine((9900, 10)), self.BOARD, mover_is_white=False, mate_after=None) is None

    def test_no_mate_on_the_second_look(self):
        assert mate_still_there(_Engine((1250, None)), self.BOARD, mover_is_white=True, mate_after=None) is None

    def test_no_second_look_when_the_search_already_saw_a_mate(self):
        eng = _Engine((0, None))
        assert mate_still_there(eng, self.BOARD, mover_is_white=True, mate_after=-3) is None
        assert eng.asked == []

    def test_an_engine_error_changes_nothing(self):
        assert mate_still_there(_Engine(RuntimeError("gone")), self.BOARD, True, None) is None


def _stockfish():
    path = os.environ.get("STOCKFISH_PATH")
    if not path:
        from config import STOCKFISH_PATH
        path = STOCKFISH_PATH
    if not path or not os.path.exists(path):
        pytest.skip("no Stockfish binary here")
    return path


def _analyse_f6(monkeypatch):
    """Analyse 18...f6 from the position before it, as the real game reached it: the search
    after White's 18th move saw Black's mate (that is where `before` comes from in a game).
    The search after f6 is the real one, at analysis depth."""
    monkeypatch.setattr(ss, "ANALYSIS_STOCKFISH_PATH", _stockfish())
    before = chess.Board(BEFORE_F6)
    real = ss.StockfishEngine.evaluate_position

    def sees_the_mate_before(self, board, depth=ss.DEFAULT_DEPTH):
        if board.board_fen() == before.board_fen() and board.turn == before.turn:
            return -9930, -7
        return real(self, board, depth)

    monkeypatch.setattr(ss.StockfishEngine, "evaluate_position", sees_the_mate_before)
    pgn = f'[SetUp "1"]\n[FEN "{BEFORE_F6}"]\n\n18... f6 *'
    out = ss.analyze_game_with_stockfish(pgn, "black", depth=18, prefetch_workers=1)
    return next(r for r in out["moves"] if r["move"] == "f6")


def _grade(row):
    return str(row["evaluation"]).lower().split(".")[-1].replace("'", "").replace(">", "").split(":")[0]


def test_without_the_second_look_f6_is_graded_a_missed_mate(monkeypatch):
    # The bug as it was: the depth-18 search after f6 sees no mate, so the mate counts as missed.
    monkeypatch.setattr(ss, "mate_still_there", lambda *a, **k: None)
    assert _grade(_analyse_f6(monkeypatch)) == "blunder"


def test_f6_keeps_the_mate_and_is_not_a_blunder(monkeypatch):
    f6 = _analyse_f6(monkeypatch)
    assert _grade(f6) not in ("blunder", "mistake")
    assert (f6.get("mate_info") or {}).get("after", 0) < 0          # Black still mates
