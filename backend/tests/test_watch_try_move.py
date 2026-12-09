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


def test_the_best_move_is_called_the_best_move_and_its_line_is_told_move_by_move():
    eng = _eng({"e2e4": 30}, {"e2e4": ["e2e4", "e7e5", "g1f3"]}, "e2e4", end_cp=20)
    r = judge_try(eng, START, "e4", mover_is_user=True)
    assert r["tier"] == "best" and r["line"] == ["e4", "e5", "Nf3"]
    assert r["say"] == ("e4 is the best move here. You play e4. Your opponent answers e5. "
                        "Then you play Nf3, attacking their pawn on e5. At the end of this line, you are about level.")


def test_a_costly_move_is_a_mistake_and_names_the_better_move_and_what_is_taken():
    eng = _eng({"e2e4": 30, "f2f3": -200},
               {"f2f3": ["f2f3", "e7e5", "g2g4", "d8h4"]}, "e2e4", end_cp=-10000)
    r = judge_try(eng, START, "f3", mover_is_user=True)
    assert r["tier"] == "mistake"
    assert r["say"].startswith("f3 is a mistake. e4 is much better. You play f3.")
    assert "Then your opponent plays Qh4#, and it is checkmate." in r["say"]
    assert r["say"].endswith("At the end of this line, your opponent is better.")


def test_guessing_the_opponent_move_says_for_them_and_matches_the_stop_lines():
    eng = _eng({"e2e4": 30, "d2d4": 10}, {"d2d4": ["d2d4"]}, "e2e4")
    r = judge_try(eng, START, "d4", mover_is_user=False, lines={"played": {"san": "d4"}})
    assert r["say"].startswith("d4 is the best move for them here.")      # 20 below the best: best in words
    assert r["key"] == "played" and "It is what was played in the game." in r["say"]
    assert "Your opponent plays d4." in r["say"]


def test_an_illegal_move_is_refused():
    eng = _eng({"e2e4": 30}, {}, "e2e4")
    try:
        judge_try(eng, START, "e5", mover_is_user=True)
    except ValueError:
        return
    raise AssertionError("an illegal move was read")
