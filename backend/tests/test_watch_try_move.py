"""The viewer's own move at a stop (scope section 12): words built from the engine's line only."""
import chess
import chess.engine

from services.watch_session.try_move import judge_try


class FakeEngine:
    """analyse() with root_moves returns that move's score and a fixed line; without, the best move."""

    def __init__(self, scores, lines, best):
        self.scores, self.lines, self.best = scores, lines, best

    def analyse(self, board, limit, root_moves=None):
        if root_moves:
            u = root_moves[0].uci()
            pv = [chess.Move.from_uci(x) for x in self.lines.get(u, [u])]
            return {"score": chess.engine.PovScore(chess.engine.Cp(self.scores[u]), board.turn), "pv": pv}
        if board.fen() != self.start:
            return {"score": chess.engine.PovScore(chess.engine.Cp(self.end_cp), board.turn), "pv": []}
        b = chess.Move.from_uci(self.best)
        return {"score": chess.engine.PovScore(chess.engine.Cp(self.scores[self.best]), board.turn), "pv": [b]}


START = chess.STARTING_FEN


def _eng(scores, lines, best, end_cp=0):
    e = FakeEngine(scores, lines, best)
    e.start, e.end_cp = START, end_cp
    return e


def _sentences(text):
    return [x for x in text.replace("!", ".").split(". ") if x.strip()]


def test_the_best_move_is_praised_in_one_sentence_with_what_it_does():
    eng = _eng({"e2e4": 30}, {"e2e4": ["e2e4", "e7e5", "g1f3"]}, "e2e4", end_cp=20)
    r = judge_try(eng, START, "e4", mover_is_user=True)
    assert r["tier"] == "best" and r["line"] == ["e4"] and r["hint"] is None
    assert r["say"].startswith("Well found! e4 is the best move here")
    assert "Then" not in r["say"] and "At the end of this line" not in r["say"]


def test_the_stops_own_best_move_is_the_best_move_even_when_a_fresh_search_differs():
    """G-S10-11 move 12: Nb5 was the stop's best and the page called it "a good move"."""
    eng = _eng({"e2e4": 30, "d2d4": -10}, {"d2d4": ["d2d4"]}, "e2e4")
    r = judge_try(eng, START, "d4", mover_is_user=False, best_move_san="d4")
    assert r["tier"] == "best" and r["best_san"] == "d4"
    assert r["say"].startswith("Well found! d4 is the best move for them here")


def test_a_costly_move_says_what_goes_wrong_and_gives_a_hint_not_the_answer():
    eng = _eng({"e2e4": 30, "f2f3": -200},
               {"f2f3": ["f2f3", "e7e5", "g2g4", "d8h4"]}, "e2e4", end_cp=-10000)
    r = judge_try(eng, START, "f3", mover_is_user=True)
    assert r["tier"] == "mistake"
    assert r["say"] == "There is a much stronger move than f3 here."     # the answer is not given
    assert r["hint"] == "Hint: look at what your pawn on e2 can do."
    assert len(_sentences(r["say"])) <= 2


def test_a_reply_that_takes_something_is_named():
    # 1.e4 d5: guessing Black's move, d5 lets exd5 take the pawn.
    fen = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"
    eng = _eng({"e7e5": 30, "d7d5": -150}, {"d7d5": ["d7d5", "e4d5", "d8d5"]}, "e7e5")
    eng.start = fen
    r = judge_try(eng, fen, "d5", mover_is_user=False)
    assert r["say"] == "After d5, you could take their pawn with exd5."
    assert r["line"] == ["d5", "exd5"]
    assert r["hint"] == "Hint: look at what their pawn on e7 can do."


def test_a_check_is_hinted_as_a_check():
    fen = "4k3/8/8/8/8/8/8/R3K3 w - - 0 1"
    eng = _eng({"a1a8": 900, "e1d2": 0}, {"e1d2": ["e1d2"]}, "a1a8")
    eng.start = fen
    r = judge_try(eng, fen, "Kd2", mover_is_user=True)
    assert r["hint"] == "Hint: look for a check."


def test_a_good_move_is_good_and_one_is_a_little_stronger():
    eng = _eng({"e2e4": 30, "d2d4": -20}, {"d2d4": ["d2d4"]}, "e2e4")
    r = judge_try(eng, START, "d4", mover_is_user=True)
    assert r["tier"] == "good"
    assert r["say"] == "d4 is a good move. One move is a little stronger."
    assert r["hint"].startswith("Hint: look at what your pawn on e2")


def test_an_illegal_move_is_refused():
    eng = _eng({"e2e4": 30}, {}, "e2e4")
    try:
        judge_try(eng, START, "e5", mover_is_user=True)
    except ValueError:
        return
    raise AssertionError("an illegal move was read")
