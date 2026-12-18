"""One moment, proved before the full read, shown while the rest is read.

The fixture is a real game from the live site (14 Dec 2026, two Lichess bots):
the student is Black, plays 10...Nb4 leaving the knight on e4, and White takes
it with 11.Qxe4. That is the moment production's own code opens the review on.

Brought back 18 Dec 2026 (scope FAST_FIRST_WORDS, change 2). It was removed on
15 Dec when the moment came at the end of the full read, four seconds before
the review; now a quick look finds it before the full read starts.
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


def _row(pgn, ply, cp_loss, before=0, after=None):
    """One costly move of the student's. The evals are white-relative, as the
    engine stores them, so a Black student's blunder moves them UP."""
    return {"fen_before": _fen_before(pgn, ply), "cp_loss": cp_loss,
            "eval_before": before,
            "eval_after": before + cp_loss if after is None else after,
            "best_move": ""}


class Observations(unittest.TestCase):
    def test_it_keeps_only_what_find_moment_reads(self):
        rows = fm.observations([{"fen_before": "x", "cp_loss": 300,
                                 "eval_before": 10, "eval_after": 310,
                                 "move": "Nb4", "best_move": "Nf6"}], "black")
        self.assertEqual(rows, [{"fen_before": "x", "cp_loss": 300,
                                 "eval_before": 10, "eval_after": 310,
                                 "color": "black"}])

    def test_a_row_with_no_position_is_dropped(self):
        self.assertEqual(fm.observations([{"cp_loss": 300}], "white"), [])


class _Games:
    def __init__(self):
        self.written = None

    def update_one(self, where, change):
        self.written = {"where": where, "set": change["$set"]}


class _Db:
    def __init__(self):
        self.games = _Games()


class SaidAsSoonAsTheEngineIsDone(unittest.TestCase):
    """publish_from_moves is handed the rows the engine just returned. It asks
    the engine for nothing, which is the whole point: the student has already
    waited for the engine once."""

    def test_it_writes_the_moment_and_its_ply_onto_the_game(self):
        db = _Db()
        public = fm.publish_from_moves(db, GAME, [_row(PGN, BLUNDER_PLY, 300)])
        self.assertEqual(db.games.written["set"]["first_moment_ply"], BLUNDER_PLY)
        self.assertEqual(db.games.written["set"]["first_moment"], public)
        self.assertEqual(db.games.written["where"]["game_id"], "game_fixture")
        self.assertEqual(db.games.written["where"]["user_id"], "user_fixture")
        self.assertEqual(public["san"], "Nb4")
        self.assertEqual(public["you_are"], "black")
        self.assertNotIn("answer", public, "the answer is never sent to the page")

    def test_nothing_provable_writes_nothing(self):
        db = _Db()
        self.assertIsNone(fm.publish_from_moves(db, GAME, []))
        self.assertIsNone(db.games.written)

    def test_a_move_too_cheap_to_teach_writes_nothing(self):
        db = _Db()
        self.assertIsNone(fm.publish_from_moves(db, GAME, [_row(PGN, BLUNDER_PLY, 10)]))
        self.assertIsNone(db.games.written)

    def test_it_never_asks_the_engine(self):
        """It runs inside the worker, right after the engine pass. A second
        search here would put the wait back that this removed."""
        import stockfish_service
        keep = stockfish_service.analyze_game_with_stockfish

        def _no(*a, **k):
            raise AssertionError("asked the engine again")

        stockfish_service.analyze_game_with_stockfish = _no
        try:
            self.assertIsNotNone(
                fm.publish_from_moves(_Db(), GAME, [_row(PGN, BLUNDER_PLY, 300)]))
        finally:
            stockfish_service.analyze_game_with_stockfish = keep

    def test_it_says_what_the_review_will_open_on(self):
        """Two screens, one moment. find_moment over the same rows is what the
        finished review uses, so these must not disagree."""
        rows = [_row(PGN, BLUNDER_PLY, 300)]
        public = fm.publish_from_moves(_Db(), GAME, rows)
        direct = fd.find_moment(GAME, fm.observations(rows, "black"), rows)
        self.assertEqual(public["san"], direct["before"].san(direct["move"]))
        self.assertEqual(public["move_number"], direct["before"].fullmove_number)


class _Analyses:
    def __init__(self, evals):
        self.evals = evals

    async def find_one(self, *a, **k):
        return {"stockfish_analysis": {"move_evaluations": self.evals}}


class _Observations:
    def __init__(self, rows, written_after=0):
        self.rows = rows
        self.looks = 0
        self.written_after = written_after   # looks before the rows exist

    async def find_one(self, *a, **k):
        self.looks += 1
        if self.looks <= self.written_after or not self.rows:
            return None
        return {"_id": 1}

    def find(self, *a, **k):
        rows = self.rows if self.looks >= self.written_after else []

        class _Cursor:
            async def to_list(self, length=None):
                return rows
        return _Cursor()


class _GameState:
    def __init__(self, state):
        self.state = state

    async def find_one(self, *a, **k):
        return self.state


class _ReadDb:
    def __init__(self, evals, rows, state=None, written_after=0):
        self.game_analyses = _Analyses(evals)
        self.move_observations = _Observations(rows, written_after)
        self.games = _GameState(state or {})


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


class TheReviewWaitsForTheRowsOfAGameJustRead(unittest.TestCase):
    """The page says the game is read a few seconds before its move rows are
    written. A student who taps straight away must still get their moment."""

    def _run(self, db, game=None):
        import asyncio
        from datetime import datetime, timezone
        naps = []

        async def nap(seconds):
            naps.append(seconds)

        found = asyncio.run(fd._rows_written(
            db, game or GAME, sleep=nap, now=lambda: datetime.now(timezone.utc)))
        return found, naps

    def _just_read(self, seconds_ago=3):
        from datetime import datetime, timedelta
        # naive, as pymongo returns it
        return {"is_analyzed": True,
                "analyzed_at": datetime.utcnow() - timedelta(seconds=seconds_ago)}

    def test_it_looks_again_until_the_rows_are_there(self):
        rows = [{**_row(PGN, BLUNDER_PLY, 300, before=0), "color": "black"}]
        _, naps = self._run(_ReadDb(rows, rows, state=self._just_read(), written_after=4))
        self.assertEqual(naps, [fd.ROWS_POLL_SECONDS] * 4)

    def test_a_tap_before_the_rows_still_gets_the_moment(self):
        import asyncio
        rows = [{**_row(PGN, BLUNDER_PLY, 300, before=0), "color": "black"}]
        db = _ReadDb(rows, rows, state=self._just_read(), written_after=1)
        m = asyncio.run(fd.load_moment(db, GAME))      # one real half-second wait
        self.assertIsNotNone(m)
        self.assertEqual(m["ply"], BLUNDER_PLY)

    def test_a_game_read_long_ago_never_waits(self):
        db = _ReadDb([], [], state=self._just_read(seconds_ago=fd.JUST_READ_SECONDS + 5))
        _, naps = self._run(db)
        self.assertEqual(naps, [])

    def test_a_game_not_yet_read_never_waits(self):
        _, naps = self._run(_ReadDb([], [], state={"is_analyzed": False}))
        self.assertEqual(naps, [])

    def test_rows_that_never_come_stop_the_wait_in_time(self):
        _, naps = self._run(_ReadDb([], [], state=self._just_read()))
        self.assertEqual(sum(naps), fd.ROWS_WAIT_SECONDS)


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


def _engine_here() -> bool:
    import os
    import stockfish_service as sf
    return bool(sf.ANALYSIS_STOCKFISH_PATH) and os.path.exists(str(sf.ANALYSIS_STOCKFISH_PATH))


@unittest.skipUnless(_engine_here(), "no Stockfish binary here")
class TheQuickLookFindsAndTheFullDepthProves(unittest.TestCase):
    """quick_rows on the real engine: the fixture's knight blunder is found,
    and only the moves the quick look picked are searched at full depth."""

    @classmethod
    def setUpClass(cls):
        import stockfish_service as sf
        cls.sf = sf
        cls.jobs = []
        real = sf._run_searches

        def spy(jobs, workers, path):
            cls.jobs.extend(jobs)
            return real(jobs, workers, path)
        sf._run_searches = spy
        try:
            cls.rows = fm.quick_rows(PGN, "black", workers=2)
        finally:
            sf._run_searches = real

    def test_the_knight_blunder_is_among_the_checked_moves(self):
        lost = {r["fen_before"]: r["cp_loss"] for r in self.rows}
        self.assertIn(_fen_before(PGN, BLUNDER_PLY), lost)
        self.assertGreaterEqual(lost[_fen_before(PGN, BLUNDER_PLY)], fd.MIN_LOSS_CP)

    def test_at_most_three_moves_and_all_of_them_the_students(self):
        self.assertLessEqual(len(self.rows), fm.CANDIDATES)
        for r in self.rows:
            self.assertEqual(chess.Board(r["fen_before"]).turn, chess.BLACK)

    def test_only_the_picked_moves_get_the_full_depth(self):
        deep = {j[0] for j in self.jobs if j[1] == self.sf.DEFAULT_DEPTH}
        self.assertLessEqual(len(deep), 2 * fm.CANDIDATES)
        quick = {j[0] for j in self.jobs if j[1] == fm.QUICK_DEPTH}
        self.assertEqual(len(quick), len(_plies(PGN)) + 1, "every position once, quickly")

    def test_the_numbers_are_the_full_depths(self):
        """The quick look is never trusted for a number: every row's loss and
        best move come from a search at the analysis depth."""
        fens = {r["fen_before"] for r in self.rows}
        searched = {j[0] for j in self.jobs if j[1] == self.sf.DEFAULT_DEPTH}
        self.assertTrue(fens <= searched)
        for r in self.rows:
            board = chess.Board(r["fen_before"])
            self.assertIn(r["best_move"], {board.san(m) for m in board.legal_moves})

    def test_it_shows_the_moment_the_review_would_open_on(self):
        db = _Db()
        public = fm.publish_from_moves(db, GAME, self.rows)
        self.assertIsNotNone(public)
        self.assertEqual(db.games.written["set"]["first_moment_ply"], BLUNDER_PLY)
        self.assertEqual(public["san"], "Nb4")


class NothingToCheck(unittest.TestCase):
    def test_a_game_with_no_moves_gives_no_rows(self):
        self.assertEqual(fm.quick_rows('[Event "x"]\n\n*', "white"), [])

    def test_an_unreadable_game_gives_no_rows(self):
        self.assertEqual(fm.quick_rows("", "white"), [])


if __name__ == "__main__":
    unittest.main()
