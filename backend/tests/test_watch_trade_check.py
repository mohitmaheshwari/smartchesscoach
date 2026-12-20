"""Old Watch lessons whose line stops inside a trade are checked by the engine before they show.

R155: lessons saved before 20 Dec 2026 could cut a line in the middle of a trade, and their piece
counts read the half-trade (s30: "you give a queen for a rook", and the next move takes the queen
back). The position here is hand-built: White's Rxd7 takes a knight, Qxd7 takes the rook, and the
saved line stops there, before Qxd7+ Kxd7 trades the queens. The engine is scripted.
"""
from contextlib import contextmanager

import chess
import chess.engine
import pytest

from services.watch_session import trade_check as T
from services.watch_session.view import playable_stops, public_session, shown_count

FEN = "3qk3/3n4/8/8/8/8/3R4/3QK3 w - - 0 1"
FULL = ["Rxd7", "Qxd7", "Qxd7+", "Kxd7", "Ke2", "Ke7"]
HALF = ["Rxd7", "Qxd7"]


class Scripted:
    """Plays FULL from wherever the board is on it."""

    def __init__(self, fail=False):
        self.calls, self.fail = 0, fail

    def configure(self, options):
        pass

    def analyse(self, board, limit, root_moves=None, **kwargs):
        self.calls += 1
        if self.fail:
            raise chess.engine.EngineTerminatedError("engine died")
        b, seq = chess.Board(FEN), []
        for san in FULL:
            seq.append(b.push_san(san))
        b, pv = chess.Board(FEN), list(root_moves or [])
        for i in range(len(seq) + 1):
            if b.board_fen() == board.board_fen() and b.turn == board.turn:
                pv = seq[i:] if not root_moves or (seq[i:] and seq[i] in root_moves) else list(root_moves)
                break
            if i < len(seq):
                b.push(seq[i])
        return {"pv": pv, "score": chess.engine.PovScore(chess.engine.Cp(0), board.turn)}


class Queued:
    """A background that has not run yet."""

    def __init__(self):
        self.jobs = []

    def submit(self, fn, *args):
        self.jobs.append((fn, args))

    def run_all(self):
        for fn, args in self.jobs:
            fn(*args)
        self.jobs = []


@pytest.fixture
def engine(monkeypatch):
    eng = Scripted()

    @contextmanager
    def borrow():
        yield eng

    monkeypatch.setattr(T, "_pool_borrow", borrow)
    return eng


def _doc(say, game="g1", **branch):
    stop = {"fen": FEN, "is_user": True, "mover": "white", "ply": 10, "move_number": 6, "kinds": [],
            "status": "passed",
            "branches": [{"label": "best", "san": "Rxd7", "uci": "d2d7", "line_san": list(HALF),
                          "cp_at_end_for_mover": -200, "mover_lost": ["rook"], "other_lost": ["knight"],
                          "material_for_mover": -2, **branch}],
            "script": {"beats": [{"say": say, "board": "best", "upto": 2}], "remember": ""}}
    return {"game_id": game, "created_at": "2026-12-01", "user_color": "white", "stops": [stop]}


WRONG = "You give a rook and get a knight."                                # the half-trade's count
RIGHT = "You give a rook and a queen, and get a knight and a queen."       # the whole trade's count


def test_a_count_read_from_half_a_trade_is_held(engine):
    doc = _doc(WRONG)
    assert T.needs_check(doc["stops"][0])
    assert T.verdict(doc, doc["stops"][0])[0] == T.HOLD
    assert playable_stops(doc) == []


def test_words_that_match_the_whole_trade_are_shown_with_it(engine):
    doc = _doc(RIGHT)
    stops = playable_stops(doc)
    assert len(stops) == 1
    assert stops[0]["lines"]["best"]["moves"][:4] == FULL[:4]


def test_the_engine_failing_keeps_the_stop_held(monkeypatch):
    eng = Scripted(fail=True)

    @contextmanager
    def borrow():
        yield eng

    monkeypatch.setattr(T, "_pool_borrow", borrow)
    doc = _doc(RIGHT)
    assert T.verdict(doc, doc["stops"][0])[0] == T.HOLD
    assert playable_stops(doc) == []
    assert eng.calls == 1                       # not tried again at once


def test_a_slow_engine_keeps_the_stop_held(engine, monkeypatch):
    monkeypatch.setattr(T, "STOP_TIMEOUT_S", -1.0)
    doc = _doc(RIGHT)
    assert T.verdict(doc, doc["stops"][0])[0] == T.HOLD
    assert engine.calls == 0


def test_a_failed_check_is_tried_again_later(monkeypatch):
    eng = Scripted(fail=True)

    @contextmanager
    def borrow():
        yield eng

    monkeypatch.setattr(T, "_pool_borrow", borrow)
    doc = _doc(RIGHT)
    assert T.verdict(doc, doc["stops"][0])[0] == T.HOLD
    eng.fail = False
    monkeypatch.setattr(T, "RETRY_AFTER_S", 0.0)
    assert T.verdict(doc, doc["stops"][0])[0] == T.PASS


def test_a_new_row_is_left_alone(engine):
    doc = _doc(WRONG, trade_done=True)
    state, stop = T.verdict(doc, doc["stops"][0])
    assert state == T.PASS and stop is doc["stops"][0]
    assert engine.calls == 0


def test_the_games_own_line_is_left_alone(engine):
    doc = _doc(WRONG, happened=True)
    assert not T.needs_check(doc["stops"][0])
    assert engine.calls == 0


def test_words_that_count_no_pieces_are_not_checked(engine):
    doc = _doc("Look at the knight on d7 before you move.")
    assert not T.needs_check(doc["stops"][0])
    assert T.verdict(doc, doc["stops"][0])[0] == T.PASS
    assert engine.calls == 0


def test_a_kept_result_asks_no_engine(engine):
    doc = _doc(RIGHT)
    assert len(playable_stops(doc)) == 1
    calls = engine.calls
    assert calls > 0
    assert len(playable_stops(doc)) == 1
    assert engine.calls == calls


def test_a_stop_being_checked_waits_and_the_page_asks_again(engine, monkeypatch):
    queued = Queued()
    monkeypatch.setattr(T, "_executor", queued)
    doc = _doc(RIGHT)
    first = public_session(doc)
    assert first["partial"] is True and first["next_ply"] == 10 and first["stops"] == []
    assert len(queued.jobs) == 1
    public_session(doc)
    assert len(queued.jobs) == 1                # one check per stop, however often the page asks
    queued.run_all()
    after = public_session(doc)
    assert not after.get("partial") and len(after["stops"]) == 1


def test_counting_the_lessons_never_starts_a_check(engine, monkeypatch):
    queued = Queued()
    monkeypatch.setattr(T, "_executor", queued)
    assert shown_count(_doc(RIGHT, game="count")) == 1
    assert queued.jobs == [] and engine.calls == 0
