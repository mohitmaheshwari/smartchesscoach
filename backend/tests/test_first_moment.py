"""The opening is read first, and what it proves is said straight away.

The fixture is a real game from the live site (14 Dec 2026, two Lichess bots):
the student is Black, plays 10...Nb4 leaving the knight on e4, and White takes
it with 11.Qxe4. That is the moment production's own code opens the review on.
"""
import io
import pathlib
import sys
import unittest

import chess
import chess.pgn

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from services import first_discovery as fd
from services import first_moment as fm

PGN = (pathlib.Path(__file__).parent / "data" / "first_moment_game.pgn").read_text(encoding="utf-8")
GAME = {"game_id": "game_fixture", "user_id": "user_fixture",
        "user_color": "black", "pgn": PGN}
BLUNDER_PLY = 19          # 10...Nb4


def _plies(pgn: str):
    return list(chess.pgn.read_game(io.StringIO(pgn)).mainline_moves())


def _fen_before(pgn: str, ply: int) -> str:
    game = chess.pgn.read_game(io.StringIO(pgn))
    board = game.board()
    for i, move in enumerate(game.mainline_moves()):
        if i == ply:
            return board.fen()
        board.push(move)
    raise AssertionError("no such ply")


def _engine(rows, calls=None, seeds=None):
    """Stands in for the engine: the rows it would have returned, and a search
    table of the positions it looked at."""
    def run(pgn, user_color="white", depth=18, seed_table=None, **kw):
        plies = _plies(pgn)
        fens = {_fen_before(pgn, i) for i in range(len(plies))}
        if calls is not None:
            calls.append(len(plies))
        if seeds is not None:
            seeds.append(dict(seed_table or {}))
        # The real one fills this in place, and returns nothing engine-shaped.
        if seed_table is not None:
            for fen in fens:
                seed_table[(fen, depth, 1)] = "searched"
        return {"success": True,
                "moves": [r for r in rows if r["fen_before"] in fens]}
    return run


def _row(pgn, ply, cp_loss, before=0, after=None):
    """One costly move of the student's. The evals are white-relative, as the
    engine stores them, so a Black student's blunder moves them UP."""
    return {"fen_before": _fen_before(pgn, ply), "cp_loss": cp_loss,
            "eval_before": before,
            "eval_after": before + cp_loss if after is None else after,
            "best_move": ""}


class Truncate(unittest.TestCase):
    def test_it_keeps_the_first_plies_and_claims_no_result(self):
        part = fm.truncate(PGN, 24)
        self.assertEqual(len(_plies(part)), 24)
        self.assertEqual(_plies(part), _plies(PGN)[:24])
        self.assertIn('[Result "*"]', part)

    def test_a_window_past_the_end_is_the_whole_game(self):
        self.assertEqual(len(_plies(fm.truncate(PGN, 500))), len(_plies(PGN)))

    def test_nothing_to_truncate_is_nothing(self):
        self.assertIsNone(fm.truncate("", 24))
        self.assertIsNone(fm.truncate(PGN, 0))


class Observations(unittest.TestCase):
    def test_the_rows_carry_the_students_colour(self):
        rows = fm.observations([{"fen_before": "x", "cp_loss": 300,
                                 "eval_before": 10, "eval_after": -290}], "black")
        self.assertEqual(rows, [{"fen_before": "x", "cp_loss": 300,
                                 "eval_before": 10, "eval_after": -290,
                                 "color": "black"}])

    def test_a_move_with_no_position_is_left_out(self):
        self.assertEqual(fm.observations([{"cp_loss": 300}], "white"), [])


class ReadOpening(unittest.TestCase):
    def test_it_finds_the_moment_the_full_read_finds(self):
        rows = [_row(PGN, BLUNDER_PLY, 300)]
        import stockfish_service
        keep = stockfish_service.analyze_game_with_stockfish
        stockfish_service.analyze_game_with_stockfish = _engine(rows)
        try:
            found = fm.read_opening(GAME, depth=18)["moment"]
        finally:
            stockfish_service.analyze_game_with_stockfish = keep
        self.assertIsNotNone(found, "10...Nb4 is inside the first window")
        self.assertEqual(found["ply"], BLUNDER_PLY)
        self.assertEqual(found["kind"], "taken")
        self.assertEqual(found["before"].san(found["move"]), "Nb4")

    def test_it_is_the_same_moment_the_whole_game_gives(self):
        # The full read, over the same one costly move, must land on the same
        # ply -- otherwise the early words and the review would disagree.
        rows = [_row(PGN, BLUNDER_PLY, 300)]
        whole = fd.find_moment(GAME, fm.observations(rows, "black"), rows)
        self.assertIsNotNone(whole)
        self.assertEqual(whole["ply"], BLUNDER_PLY)

    def test_a_quiet_opening_asks_for_the_wider_window_once(self):
        late = len(_plies(PGN)) - 2        # past every window
        calls = []
        import stockfish_service
        keep = stockfish_service.analyze_game_with_stockfish
        stockfish_service.analyze_game_with_stockfish = _engine([_row(PGN, late, 300)], calls)
        try:
            found = fm.read_opening(GAME, depth=18)["moment"]
        finally:
            stockfish_service.analyze_game_with_stockfish = keep
        self.assertIsNone(found, "nothing provable in the opening stays unsaid")
        self.assertEqual(calls, [24, 48], "both windows, and never the whole game")

    def test_a_short_game_is_not_read_twice(self):
        short = fm.truncate(PGN, 20)
        calls = []
        import stockfish_service
        keep = stockfish_service.analyze_game_with_stockfish
        stockfish_service.analyze_game_with_stockfish = _engine([], calls)
        try:
            fm.read_opening({**GAME, "pgn": short}, depth=18)
        finally:
            stockfish_service.analyze_game_with_stockfish = keep
        self.assertEqual(calls, [20], "the first window already held the game")


class PaysForEachPositionOnce(unittest.TestCase):
    """The opening read is only worth having if the full read does not repeat
    it. A student whose opening holds nothing provable would otherwise wait
    longer than they do today, which would be a worse page, not a faster one.
    """

    def test_the_wider_window_is_given_what_the_first_one_searched(self):
        late = len(_plies(PGN)) - 2
        seeds, calls = [], []
        import stockfish_service
        keep = stockfish_service.analyze_game_with_stockfish
        stockfish_service.analyze_game_with_stockfish = _engine(
            [_row(PGN, late, 300)], calls, seeds)
        try:
            read = fm.read_opening(GAME, depth=18)
        finally:
            stockfish_service.analyze_game_with_stockfish = keep
        self.assertEqual(calls, [24, 48])
        self.assertEqual(seeds[0], {}, "the first window has nothing to inherit")
        first_window = {_fen_before(PGN, i) for i in range(24)}
        inherited = {fen for (fen, _, _) in seeds[1]}
        self.assertTrue(first_window <= inherited,
                        "the second window re-searched the first one's positions")
        self.assertTrue(read["table"], "the searches are handed on, not thrown away")

    def test_a_game_with_nothing_to_say_still_hands_its_searches_on(self):
        class _Db:
            class games:
                @staticmethod
                def update_one(*a, **k):
                    raise AssertionError("wrote with nothing to say")

        import stockfish_service
        keep = stockfish_service.analyze_game_with_stockfish
        stockfish_service.analyze_game_with_stockfish = _engine([])
        try:
            out = fm.publish(_Db(), GAME, depth=18)
        finally:
            stockfish_service.analyze_game_with_stockfish = keep
        self.assertIsNone(out["moment"])
        self.assertTrue(out["table"], "the full read must not pay for these again")


class Publish(unittest.TestCase):
    def test_it_writes_the_moment_and_its_ply_onto_the_game(self):
        written = {}

        class _Games:
            def update_one(self, where, change):
                written.update({"where": where, "set": change["$set"]})

        class _Db:
            games = _Games()

        rows = [_row(PGN, BLUNDER_PLY, 300)]
        import stockfish_service
        keep = stockfish_service.analyze_game_with_stockfish
        stockfish_service.analyze_game_with_stockfish = _engine(rows)
        try:
            public = fm.publish(_Db(), GAME, depth=18)["moment"]
        finally:
            stockfish_service.analyze_game_with_stockfish = keep

        self.assertEqual(written["set"]["first_moment_ply"], BLUNDER_PLY)
        self.assertEqual(written["set"]["first_moment"], public)
        self.assertEqual(public["san"], "Nb4")
        self.assertEqual(public["you_are"], "black")
        self.assertNotIn("answer", public, "the answer is never sent to the page")

    def test_nothing_proved_writes_nothing(self):
        class _Db:
            class games:
                @staticmethod
                def update_one(*a, **k):
                    raise AssertionError("wrote with nothing to say")

        import stockfish_service
        keep = stockfish_service.analyze_game_with_stockfish
        stockfish_service.analyze_game_with_stockfish = _engine([])
        try:
            self.assertIsNone(fm.publish(_Db(), GAME, depth=18)["moment"])
        finally:
            stockfish_service.analyze_game_with_stockfish = keep


class _Analyses:
    def __init__(self, evals):
        self.evals = evals

    async def find_one(self, *a, **k):
        return {"stockfish_analysis": {"move_evaluations": self.evals}}


class _Observations:
    def __init__(self, rows):
        self.rows = rows

    def find(self, *a, **k):
        rows = self.rows

        class _Cursor:
            async def to_list(self, length=None):
                return rows
        return _Cursor()


class _ReadDb:
    def __init__(self, evals, rows):
        self.game_analyses = _Analyses(evals)
        self.move_observations = _Observations(rows)


class TheReviewOpensOnTheMomentTheyWereTold(unittest.TestCase):
    """Once the coach has said "your Nb4 on move 10", the question that follows
    has to be about Nb4. The full read ranks a later decisive moment first, so
    without this it would change the subject between two screens."""

    MATED_PLY = 57          # 29...Be8, and 30.Rxe8 is mate

    def _rows(self):
        # The early one costs a knight in a game White was already winning, so
        # it changed nothing; the later one hands away a level game, which is
        # what the full read ranks first.
        return [{**_row(PGN, BLUNDER_PLY, 300, before=400), "color": "black"},
                {**_row(PGN, self.MATED_PLY, 900, before=0), "color": "black"}]

    def test_the_full_read_on_its_own_picks_the_later_one(self):
        rows = self._rows()
        found = fd.find_moment(GAME, rows, rows)
        self.assertEqual(found["ply"], self.MATED_PLY,
                         "without this there is nothing for the next test to fix")

    def test_it_keeps_the_one_the_student_was_told_about(self):
        import asyncio
        rows = self._rows()
        db = _ReadDb(rows, rows)
        kept = asyncio.run(fd.load_moment(
            db, {**GAME, "first_moment_ply": BLUNDER_PLY}))
        self.assertEqual(kept["ply"], BLUNDER_PLY)
        self.assertEqual(kept["before"].san(kept["move"]), "Nb4")

    def test_with_nothing_said_it_picks_freely(self):
        import asyncio
        rows = self._rows()
        kept = asyncio.run(fd.load_moment(_ReadDb(rows, rows), GAME))
        self.assertEqual(kept["ply"], self.MATED_PLY)


class KeepsWhatWasSaid(unittest.TestCase):
    def test_the_review_can_be_asked_for_one_ply(self):
        rows = [_row(PGN, BLUNDER_PLY, 300)]
        at = fd.find_moment(GAME, fm.observations(rows, "black"), rows, BLUNDER_PLY)
        self.assertIsNotNone(at)
        self.assertEqual(at["ply"], BLUNDER_PLY)

    def test_another_ply_is_not_answered_with_this_one(self):
        rows = [_row(PGN, BLUNDER_PLY, 300)]
        self.assertIsNone(
            fd.find_moment(GAME, fm.observations(rows, "black"), rows, 3))


if __name__ == "__main__":
    unittest.main()
