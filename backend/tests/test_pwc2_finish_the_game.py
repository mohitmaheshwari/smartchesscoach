"""Page 2's coach mates when the game is won, and plays as usual before that."""
import contextlib, os, sys
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import chess
import chess.engine
import pytest

from services import engine_pool
from services.finish_the_game import finishing_move


class _Engine:
    def __init__(self, score, uci):
        self.score, self.uci = score, uci

    def analyse(self, board, _limit):
        return {"score": chess.engine.PovScore(self.score, board.turn),
                "pv": [chess.Move.from_uci(self.uci)]}


@pytest.fixture
def engine(monkeypatch):
    asked = []

    def use(score, uci):
        @contextlib.contextmanager
        def scope(**kwargs):
            asked.append(kwargs)
            yield _Engine(score, uci)
        monkeypatch.setattr(engine_pool, "warm_engine_scope", scope)
        return asked
    return use


MATE, CP = chess.engine.Mate, chess.engine.Cp
BARE = "8/5q2/8/6K1/4q3/2k5/8/5r2 b - - 0 84"


def test_it_mates_a_bare_king(engine):
    asked = engine(MATE(1), "f7g7")
    assert finishing_move(BARE).startswith("Qg7")
    assert asked == [{"full_strength": True}]


def test_it_keeps_going_against_a_bare_king_before_a_mate_is_seen(engine):
    engine(CP(1500), "f7g7")
    assert finishing_move(BARE) is not None


def test_a_normal_game_is_left_alone(engine):
    asked = engine(MATE(2), "e7e5")
    assert finishing_move("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1") is None
    # A rook ahead is still a game.
    assert finishing_move("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/1NBQKBNR b Kkq - 0 1") is None
    assert asked == []


def test_a_queen_ahead_with_pieces_left_and_no_mate_is_left_alone(engine):
    engine(CP(900), "e7e5")
    assert finishing_move("rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNB1KBNR b KQkq - 0 1") is None


def test_a_student_who_is_far_ahead_changes_nothing(engine):
    asked = engine(CP(-1500), "c3c4")
    assert finishing_move("8/5Q2/8/6K1/4Q3/2k5/8/5R2 b - - 0 84") is None
    assert asked == []


def test_a_rook_is_enough_against_a_lone_king(engine):
    engine(MATE(8), "a1a5")
    assert finishing_move("8/8/4k3/8/8/4K3/8/r7 b - - 0 1") == "Ra5"


def test_an_engine_failure_falls_back(monkeypatch):
    def broken(**_kwargs):
        raise RuntimeError("no engine")
    monkeypatch.setattr(engine_pool, "warm_engine_scope", broken)
    assert finishing_move(BARE) is None
