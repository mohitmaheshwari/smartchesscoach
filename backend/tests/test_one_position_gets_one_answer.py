"""The same position must get the same answer, whoever used the engine before.

Engines come from a shared pool, so the one grading this move has usually just
searched a DIFFERENT position for another student, and Stockfish keeps that
work in its transposition table. The next search starts from that table.

Measured on one position at PASS_B_NODES, dirtying the table with another
position before each call: the gap came back 12, 6, 5, 10, 12 and -1 cp, and
one run put the "better" move BELOW the played one. With the table cleared:
12, six times out of six. smartchesscoach-86 measured 16, 14 and then 71 on
the tester's Qd5 vs Qd7, where 71 crosses MIN_NAMING_GAP_CP -- so the same
position could name a better move on one request and stay quiet on the next,
decided by who held the engine before.

Both resets are equally stable (spread 0). The portable one is used: a fresh
`game` object makes python-chess send ucinewgame and wait for isready, where
"Clear Hash" is a Stockfish button and measured slower.

These tests do not need an engine. A real one would make them slow and, worse,
would make them pass or fail on search noise -- which is the very thing under
test. They check instead that every search behind a card asks for the reset,
and that a dirtied fake engine cannot change the card.
"""
import sys
from pathlib import Path

import chess
import chess.engine
import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

import services.fast_eval_service as fes  # noqa: E402
import services.fast_eval_lines as fel  # noqa: E402

QUIET = "r1bqkb1r/pppp1ppp/2n2n2/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4"


def test_a_fresh_search_asks_for_a_new_game():
    kwargs = fes._fresh_search()
    assert set(kwargs) == {"game"}
    # A DIFFERENT object each call, or python-chess sends ucinewgame once and
    # never again, which is the bug wearing the fix's clothes.
    assert fes._fresh_search()["game"] is not kwargs["game"]


class _Score:
    def __init__(self, cp):
        self._cp = cp

    def pov(self, turn):
        return self if turn == chess.WHITE else _Score(-self._cp)

    def score(self, mate_score=None):
        return self._cp

    def white(self):
        return self

    def is_mate(self):
        return False


class _DirtyEngine:
    """Answers differently until it is told to start a new game.

    Stands for a pooled engine holding the previous borrower's table: the
    first answer after someone else's search is the polluted one.
    """

    def __init__(self):
        self.dirty = True
        self.calls = []

    def analyse(self, board, limit, multipv=None, root_moves=None, game=None,
                **kwargs):
        self.calls.append({"game": game, "multipv": multipv,
                           "root_moves": root_moves})
        if game is not None:
            self.dirty = False
        # Clean: the played move is 12cp worse. Dirty: 90cp, over the floor.
        behind = 12 if not self.dirty else 90
        if multipv and root_moves:
            return [
                {"pv": [root_moves[0]], "score": _Score(30)},
                {"pv": [root_moves[1]], "score": _Score(30 - behind)},
            ]
        move = next(iter(board.legal_moves))
        return {"pv": [move], "score": _Score(30)}


def test_every_search_behind_a_card_asks_for_the_reset():
    """Not only the gap: one grade must not depend on the previous borrower."""
    board = chess.Board(QUIET)
    engine = _DirtyEngine()

    fes._quick_eval(engine, board, 1000)
    fes._search_before(engine, board, 1000)
    fes._gap_between(engine, board, "d2d3", "d2d4", 1000)
    fel._quick_eval_and_line(engine, board, 1000)
    fel._search_before(engine, board, 1000)

    assert len(engine.calls) == 5
    assert all(call["game"] is not None for call in engine.calls), engine.calls
    assert len({id(call["game"]) for call in engine.calls}) == 5


def test_the_gap_is_the_same_on_a_dirty_engine_as_on_a_clean_one():
    board = chess.Board(QUIET)
    dirty = fes._gap_between(_DirtyEngine(), board, "d2d3", "d2d4", 1000)

    clean = _DirtyEngine()
    clean.dirty = False
    assert dirty == fes._gap_between(clean, board, "d2d3", "d2d4", 1000)
    assert dirty == 12


def test_the_same_position_repeated_gives_one_answer():
    """Six calls on one engine that was dirty to begin with."""
    board = chess.Board(QUIET)
    engine = _DirtyEngine()
    gaps = [fes._gap_between(engine, board, "d2d3", "d2d4", 1000)
            for _ in range(6)]
    assert len(set(gaps)) == 1, gaps
    # And the answer is the clean one, not the polluted 90 that would have
    # crossed MIN_NAMING_GAP_CP and named a move.
    assert gaps[0] == 12
    assert gaps[0] < fes.MIN_NAMING_GAP_CP


def test_without_the_reset_the_first_answer_would_have_crossed_the_floor():
    """The fake has to be able to show the bug, or it proves nothing."""
    board = chess.Board(QUIET)
    engine = _DirtyEngine()
    roots = [chess.Move.from_uci("d2d3"), chess.Move.from_uci("d2d4")]
    polluted = engine.analyse(board, chess.engine.Limit(nodes=1000),
                              multipv=2, root_moves=roots)
    gap = (polluted[0]["score"].pov(chess.WHITE).score()
           - polluted[1]["score"].pov(chess.WHITE).score())
    assert gap == 90
    assert gap >= fes.MIN_NAMING_GAP_CP
