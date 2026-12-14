"""The express worker's engines must be stated where a student is served.

A new student's first game goes to `analysis-express` (services/first_game.py
puts it at priority 100 and that container takes only rows at 100 and up). How
many engines search it is the one number that decides how long they sit
watching the screen, and in this repo a flag the code reads but compose never
passes has gone unnoticed three times. So it is pinned in the block that serves
them, and checked here.
"""
import pathlib
import re
import unittest

import sys
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from services.first_game import FIRST_GAME_PRIORITY

COMPOSE = pathlib.Path(__file__).resolve().parents[2] / "docker-compose.yml"


def _block(name: str) -> str:
    """The lines of one service, by indentation."""
    text = COMPOSE.read_text(encoding="utf-8")
    start = re.search(rf"^  {re.escape(name)}:$", text, re.M)
    assert start, f"no service {name} in {COMPOSE}"
    rest = text[start.end():]
    end = re.search(r"^  \S", rest, re.M)
    return rest[: end.start()] if end else rest


def _env(block: str) -> dict:
    return dict(
        m.groups() for m in re.finditer(r"^      - ([A-Z0-9_]+)=(.*)$", block, re.M)
    )


def _cpus(block: str):
    m = re.search(r'^          cpus: "([0-9.]+)"$', block, re.M)
    return float(m.group(1)) if m else None


class ExpressWorkerEngines(unittest.TestCase):
    def test_the_express_worker_states_its_own_engine_count(self):
        env = _env(_block("analysis-express"))
        self.assertIn(
            "STOCKFISH_PREFETCH_WORKERS", env,
            "analysis-express inherits this through `extends`, which is exactly how "
            "it goes missing: state it in the block that serves a waiting student.")
        self.assertGreaterEqual(int(env["STOCKFISH_PREFETCH_WORKERS"]), 1)

    def test_one_engine_per_core_and_no_more(self):
        block = _block("analysis-express")
        engines = int(_env(block)["STOCKFISH_PREFETCH_WORKERS"])
        cpus = _cpus(block)
        self.assertIsNotNone(cpus, "analysis-express must keep a cpus limit")
        # Each engine runs Threads=1 (stockfish_service.StockfishEngine), so
        # more engines than cores only makes them queue for the same cores.
        self.assertEqual(engines, int(cpus))

    def test_it_takes_exactly_the_first_games(self):
        env = _env(_block("analysis-express"))
        self.assertEqual(int(env["ANALYSIS_MIN_PRIORITY"]), FIRST_GAME_PRIORITY)

    def test_the_ordinary_worker_is_not_given_the_express_cap(self):
        # A guard on the test itself: if the two blocks ever merge, the checks
        # above would pass while measuring the wrong container.
        self.assertNotIn("ANALYSIS_MIN_PRIORITY", _env(_block("analysis-worker")))


if __name__ == "__main__":
    unittest.main()
