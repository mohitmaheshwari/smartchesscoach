"""Where the calm-then-clock test starts from, on made-up students."""
import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from services import pressure_moments as pm  # noqa: E402

GAMES = [{"game_id": "new", "user_color": "white", "time_control": "blitz"},
         {"game_id": "old", "user_color": "black", "time_control": "rapid"},
         {"game_id": "bullet", "user_color": "white", "time_control": "bullet"}]


def row(game="new", move=20, had=40.0, spent=5.0, **facts):
    return {"game_id": game, "move_number": move, "move_san": "Nf3", "time_left_seconds": had - spent,
            "time_spent_seconds": spent, **facts}


def chance(name="free_material", missed=True, coachable=True):
    return {"tactic_opportunity": {name: {"eligible": True, "fires": missed, "coachable": coachable if missed else False}}}


UNSAFE = {"destination_safety_exact": {"eligible": True, "fires": True, "outcome": "miss"}}
FREE, TOOK, MATE = chance(), chance(missed=False), chance("mate_in_one")


def test_a_miss_on_a_low_clock_is_a_moment():
    got = pm.moments_from([row(**FREE)], GAMES)
    assert got["moments"] == [{
        "game_id": "new", "move_number": 20, "ply": 39, "color": "white", "played": "Nf3", "clock_seconds": 40.0,
        "spent_seconds": 5.0, "kind": "free_piece", "concept": "piece_safety", "theme": "hangingPiece",
        "found_calmly": []}]
    assert got["counts"] == {"games": 2, "with_clock": 1, "low_clock_chances": 1, "low_clock_missed": 1}


def test_a_long_think_that_ends_low_was_not_a_low_clock():
    """He had two minutes and used ninety seconds of it."""
    assert pm.moments_from([row(had=120, spent=90, **FREE)], GAMES)["moments"] == []


@pytest.mark.parametrize("facts", [
    {**row(**FREE), "time_spent_seconds": None},       # no clock
    {**row(**FREE), "time_left_seconds": None},
    row(had=300, **FREE),                              # plenty of time
    row(game="bullet", **FREE),
    row(game="someone_elses", **FREE),
    row(**TOOK),                                       # he found it
    row(**chance(coachable=False)),                    # passed over for something as good
    row(),                                             # nothing to decide
])
def test_what_is_not_a_moment(facts):
    assert pm.moments_from([facts], GAMES)["moments"] == []


def test_black_moves_second():
    assert pm.moments_from([row(game="old", **FREE)], GAMES)["moments"][0]["ply"] == 40


def test_one_he_has_found_calmly_comes_first():
    """Only there can the clock be the reason: the other he may simply not know."""
    got = pm.moments_from([row(move=30, **MATE), row(game="old", move=20, **FREE),
                           row(game="old", move=9, had=400, **TOOK), row(game="new", move=8, had=200, **TOOK)], GAMES)
    first, second = got["moments"]
    assert (first["kind"], second["kind"]) == ("free_piece", "mate_in_one")
    assert [c["game_id"] for c in first["found_calmly"]] == ["new", "old"]
    assert second["found_calmly"] == []


def test_the_newest_comes_first():
    got = pm.moments_from([row(game="old", **FREE), row(move=10, **FREE), row(move=30, **FREE)], GAMES)
    assert [(m["game_id"], m["move_number"]) for m in got["moments"]] == [("new", 30), ("new", 10), ("old", 20)]


def test_a_kind_the_pool_cannot_test_says_so_and_comes_last():
    got = pm.moments_from([row(move=40, **UNSAFE), row(game="old", **FREE)], GAMES)["moments"]
    assert [m["concept"] for m in got] == ["piece_safety", None]
    assert pm.moments_from([row(**UNSAFE)], GAMES, "free_piece")["moments"] == []


def test_every_concept_is_one_the_pool_has_and_asks_the_same_question():
    from scripts.build_diagnostic_pool import CONCEPTS
    for concept, theme in pm.CONCEPTS.values():
        assert concept is None or theme in CONCEPTS[concept]["themes"]


class Rows:
    def __init__(self, rows):
        self.rows, self.q = rows, None

    def find(self, q, _fields):
        self.q = q
        return self

    def sort(self, *_):
        return self

    async def to_list(self, length):
        return self.rows[:length]


class DB:
    def __init__(self, games, rows):
        self.games, self.move_observations = Rows(games), Rows(rows)


def test_read_for_one_student_from_his_own_games_only():
    db = DB(GAMES, [row(move=n, **FREE) for n in range(20, 26)])
    got = asyncio.run(pm.low_clock_misses(db, "asha", limit=2))
    assert len(got["moments"]) == 2 and got["counts"]["low_clock_missed"] == 6
    assert db.move_observations.q == {"user_id": "asha", "game_id": {"$in": ["new", "old", "bullet"]}}
    assert db.games.q["user_id"] == "asha" and db.games.q["platform"] == {"$ne": "coach"}


def test_a_student_with_no_games_has_no_moments():
    got = asyncio.run(pm.low_clock_misses(DB([], []), "asha"))
    assert got == {"moments": [], "counts": {"games": 0, "with_clock": 0, "low_clock_chances": 0, "low_clock_missed": 0}}


@pytest.mark.parametrize("fen,miss,take,kind", [
    ("r5k1/ppp2ppp/8/3r4/2B5/8/PPP2PPP/R3R1K1 w - - 0 18", "a2a3", "c4d5", "free_piece"),
    ("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 1", "h2h3", "a1a8", "mate_in_one"),
])
def test_it_reads_what_the_board_reader_really_stores(fen, miss, take, kind):
    from services.tactic_opportunity import opportunities
    error = {"best_move_uci": take, "evaluation": "blunder", "cp_loss": 500}
    assert pm.what_happened({"tactic_opportunity": opportunities(fen, miss, error)}) == (kind, "missed")
    assert pm.what_happened({"tactic_opportunity": opportunities(fen, take, {"best_move_uci": take})}) == (kind, "found")
