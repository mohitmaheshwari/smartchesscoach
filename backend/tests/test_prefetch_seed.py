"""A position searched once is not searched again.

The opening of a new student's first game is read before the rest
(services/first_moment.py). Those searches are handed to the full read, so the
total engine cost of the game is the same as it was: the words simply arrive
part of the way through instead of at the end.
"""
import io
import pathlib
import sys
import unittest

import chess.engine
import chess.pgn

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

import stockfish_service as ss


def _level():
    """What one search returns: a dead-level position, nothing to say."""
    return {"score": chess.engine.PovScore(chess.engine.Cp(0), chess.WHITE), "pv": []}

PGN = (pathlib.Path(__file__).parent / "data" / "first_moment_game.pgn").read_text(encoding="utf-8")


def _game():
    return chess.pgn.read_game(io.StringIO(PGN))


class PrefetchSeed(unittest.TestCase):
    def setUp(self):
        self.asked = []
        self.keep = ss._run_searches
        ss._run_searches = lambda jobs, workers, path: (
            self.asked.append(list(jobs)) or {j: _level() for j in jobs})

    def tearDown(self):
        ss._run_searches = self.keep

    def _positions(self):
        game = _game()
        board = game.board()
        out = [board.fen()]
        for move in game.mainline_moves():
            board.push(move)
            out.append(board.fen())
        return out

    def test_with_no_seed_every_position_is_searched(self):
        ss._prefetch_positions(_game(), 18, 4, "sf", "black")
        asked = {fen for fen, _, _ in self.asked[0]}
        self.assertEqual(asked, set(self._positions()))

    def test_a_seeded_position_is_not_asked_for_again(self):
        positions = self._positions()
        seed = {(fen, 18, 1): _level() for fen in positions[:25]}
        ss._prefetch_positions(_game(), 18, 4, "sf", "black", seed)
        asked = {fen for fen, _, _ in self.asked[0]}
        self.assertFalse(asked & set(positions[:25]),
                         "the opening was searched a second time")
        self.assertEqual(asked, set(positions[25:]))

    def test_the_seed_is_still_in_the_table_the_loop_reads(self):
        positions = self._positions()
        seed = {(positions[0], 18, 1): _level()}
        table = ss._prefetch_positions(_game(), 18, 4, "sf", "black", seed)
        self.assertIn((positions[0], 18, 1), table)

    def test_a_seed_at_another_depth_is_not_mistaken_for_this_one(self):
        positions = self._positions()
        seed = {(fen, 12, 1): _level() for fen in positions[:25]}
        ss._prefetch_positions(_game(), 18, 4, "sf", "black", seed)
        asked = {fen for fen, _, _ in self.asked[0]}
        self.assertEqual(asked, set(positions), "depth 12 answers no depth-18 question")


if __name__ == "__main__":
    unittest.main()
