"""The calm-then-clock test: the verdict table, and the rule that the two
positions are never the same one.

No database and no network: the picker and the store are fakes.
"""
import asyncio
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import pressure_test as pt  # noqa: E402


# --- the verdict table -------------------------------------------------------

def test_missed_both_means_the_idea_is_not_known_yet():
    assert pt.verdict(False, False) == pt.NOT_KNOWN_YET
    assert pt.NEXT_STEP[pt.NOT_KNOWN_YET] == "teach_the_idea"


def test_found_calmly_and_missed_on_the_clock_is_pressure():
    assert pt.verdict(True, False) == pt.PRESSURE


def test_pressure_never_sends_the_student_back_to_more_puzzles_on_the_idea():
    """The brief is explicit: do not re-teach the idea to someone who has it."""
    assert pt.NEXT_STEP[pt.PRESSURE] == "work_on_staying_steady"
    assert pt.NEXT_STEP[pt.PRESSURE] != pt.NEXT_STEP[pt.NOT_KNOWN_YET]


def test_found_both_means_it_holds_up():
    assert pt.verdict(True, True) == pt.KNOWS_IT


def test_missed_calmly_but_found_on_the_clock_is_cant_tell():
    """Not a finding. One pair in that order is more likely noise."""
    assert pt.verdict(False, True) == pt.CANT_TELL


@pytest.mark.parametrize("calm,clock", [(None, None), (True, None), (None, False)])
def test_an_unfinished_pair_is_cant_tell(calm, clock):
    assert pt.verdict(calm, clock) == pt.CANT_TELL


def test_cant_tell_asks_for_another_test_rather_than_teaching_something():
    assert pt.NEXT_STEP[pt.CANT_TELL] == "test_again"


def test_every_verdict_has_exactly_one_next_step():
    verdicts = {pt.NOT_KNOWN_YET, pt.PRESSURE, pt.KNOWS_IT, pt.CANT_TELL}
    assert set(pt.NEXT_STEP) == verdicts
    assert len(set(pt.NEXT_STEP.values())) == len(verdicts)


# --- never the same position twice -------------------------------------------

def test_two_different_positions_are_a_pair():
    assert pt.pair_positions_differ({"puzzle_id": "a", "fen": "FEN-1"},
                                    {"puzzle_id": "b", "fen": "FEN-2"})


def test_the_same_id_is_not_a_pair():
    assert not pt.pair_positions_differ({"puzzle_id": "a", "fen": "FEN-1"},
                                        {"puzzle_id": "a", "fen": "FEN-1"})


def test_the_same_position_under_two_ids_is_not_a_pair():
    """The id test alone would pass here while the student simply remembers
    the move, and the test would call pressure cured without testing it."""
    assert not pt.pair_positions_differ({"puzzle_id": "a", "fen": "SAME"},
                                        {"puzzle_id": "b", "fen": "SAME"})


class FakePicker:
    """Hands out positions in order, honouring the excluded ids."""

    def __init__(self, items):
        self.items = items
        self.calls = []

    async def __call__(self, concept, tier, used_ids):
        self.calls.append((concept, tier, list(used_ids or [])))
        for item in self.items:
            if item["puzzle_id"] not in (used_ids or []):
                return item
        return None


def test_a_pair_is_two_different_positions_of_the_same_kind():
    pick = FakePicker([{"puzzle_id": "a", "fen": "FEN-1"},
                       {"puzzle_id": "b", "fen": "FEN-2"}])
    pair = asyncio.run(pt.build_pair(None, "u1", "piece_safety", "mid", pick=pick))
    assert pair["items"][pt.CALM]["puzzle_id"] == "a"
    assert pair["items"][pt.CLOCK]["puzzle_id"] == "b"
    assert pair["concept"] == "piece_safety"
    assert pair["clock_seconds"] == pt.CLOCK_SECONDS


def test_the_second_draw_is_told_to_exclude_the_first():
    pick = FakePicker([{"puzzle_id": "a", "fen": "FEN-1"},
                       {"puzzle_id": "b", "fen": "FEN-2"}])
    asyncio.run(pt.build_pair(None, "u1", "piece_safety", "mid", pick=pick))
    assert pick.calls[1][2] == ["a"]


def test_a_pool_with_one_position_gives_no_pair_rather_than_a_fake_one():
    pick = FakePicker([{"puzzle_id": "a", "fen": "FEN-1"}])
    with pytest.raises(pt.NoPairAvailable):
        asyncio.run(pt.build_pair(None, "u1", "piece_safety", "mid", pick=pick))


def test_a_pool_holding_one_position_twice_gives_no_pair():
    pick = FakePicker([{"puzzle_id": "a", "fen": "SAME"},
                       {"puzzle_id": "b", "fen": "SAME"}])
    with pytest.raises(pt.NoPairAvailable):
        asyncio.run(pt.build_pair(None, "u1", "piece_safety", "mid", pick=pick))


# --- what is kept ------------------------------------------------------------

class FakeStore:
    def __init__(self):
        self.rows = []

    def __getitem__(self, name):
        self.name = name
        return self

    async def insert_one(self, doc):
        self.rows.append(doc)


def test_each_arm_keeps_its_answer_and_how_long_it_took():
    db = FakeStore()
    asyncio.run(pt.record_attempt(db, user_id="u1", pair_id="p1", arm=pt.CALM,
                                 concept="piece_safety", puzzle_id="a",
                                 correct=True, ms=41000))
    row, = db.rows
    assert db.name == "puzzle_attempts"
    assert row["correct"] is True
    assert row["pressure_test"] == {"pair_id": "p1", "arm": "calm",
                                    "concept": "piece_safety", "ms": 41000,
                                    "clock_seconds": None}


def test_the_clock_arm_keeps_the_budget_it_was_played_under():
    db = FakeStore()
    asyncio.run(pt.record_attempt(db, user_id="u1", pair_id="p1", arm=pt.CLOCK,
                                 concept="piece_safety", puzzle_id="b",
                                 correct=False, ms=29500, clock_seconds=30))
    assert db.rows[0]["pressure_test"]["clock_seconds"] == 30


def test_a_result_is_never_worth_breaking_the_student_s_turn():
    class Broken(FakeStore):
        async def insert_one(self, doc):
            raise RuntimeError("mongo gone")

    assert asyncio.run(pt.record_attempt(
        Broken(), user_id="u1", pair_id="p1", arm=pt.CALM, concept="c",
        puzzle_id="a", correct=True, ms=1)) is False


# --- reading a pair back -----------------------------------------------------

def _row(arm, correct, ms, at):
    return {"correct": correct, "attempted_at": at,
            "pressure_test": {"pair_id": "p1", "arm": arm, "ms": ms}}


def test_a_full_pair_reads_as_pressure_with_both_times():
    got = pt.read_pair([_row("calm", True, 60000, 1), _row("clock", False, 12000, 2)])
    assert got["verdict"] == pt.PRESSURE
    assert got["calm"] == {"played": True, "correct": True, "ms": 60000}
    assert got["clock"] == {"played": True, "correct": False, "ms": 12000}
    assert got["next_step"] == "work_on_staying_steady"


def test_only_the_calm_arm_played_is_cant_tell_so_far():
    got = pt.read_pair([_row("calm", True, 60000, 1)])
    assert got["verdict"] == pt.CANT_TELL
    assert got["clock"]["played"] is False


def test_replaying_one_arm_does_not_leave_the_pair_reading_both_ways():
    got = pt.read_pair([
        _row("calm", False, 5000, 1),
        _row("calm", True, 60000, 2),
        _row("clock", False, 9000, 3),
    ])
    assert got["calm"]["correct"] is True
    assert got["verdict"] == pt.PRESSURE


def test_nothing_played_is_cant_tell():
    got = pt.read_pair([])
    assert got["verdict"] == pt.CANT_TELL
    assert got["calm"]["played"] is False and got["clock"]["played"] is False


# --- the real pool's shape ---------------------------------------------------
# Two real rows, read from prod on 2026-12-10. They are here because the pool
# stores the answer as UCI ("d1d5"), not SAN, and the first version of the
# checker parsed it as SAN -- which marks every answer a student gives wrong.

REAL_CALM = {
    "puzzle_id": "lichess_A5y0b", "concept": "piece_safety", "tier": "high",
    "fen": "r2q1rk1/p5bp/1p1p2p1/1bnn4/2P2p2/5N2/PPB3PP/R1BQR1K1 w - - 0 20",
    "moves": ["d1d5", "g8h8", "c4b5"],
}
REAL_CLOCK = {
    "puzzle_id": "lichess_2nVzC", "concept": "piece_safety", "tier": "high",
    "fen": "5rk1/1p2bppp/n4n2/p1pN2B1/P3pq2/1BP4P/1P3PP1/R5K1 w - - 0 23",
    "moves": ["d5e7", "g8h8", "g5f4"],
}


def test_the_real_answer_is_accepted_and_a_plausible_wrong_move_is_not():
    from routes.pressure_test import _is_right

    assert _is_right(REAL_CALM, "Qxd5") is True
    assert _is_right(REAL_CALM, "Bxb5") is False
    assert _is_right(REAL_CLOCK, "Nxe7+") is True
    assert _is_right(REAL_CLOCK, "Bxf6") is False


def test_the_answer_is_accepted_however_it_is_spelled():
    from routes.pressure_test import _is_right

    # Same move, different disambiguation and check marks.
    assert _is_right(REAL_CLOCK, "Nxe7") is True
    assert _is_right(REAL_CLOCK, "Nde7+") is True


def test_an_illegal_or_empty_move_is_simply_wrong():
    from routes.pressure_test import _is_right

    assert _is_right(REAL_CALM, "Qxd9") is False
    assert _is_right(REAL_CALM, "") is False
    assert _is_right(REAL_CALM, "not a move") is False


def test_two_real_positions_make_a_pair_and_play_through_to_a_verdict():
    """One pair, played both ways, end to end: found calmly, missed on the
    clock, which is the reading the whole test exists to produce."""
    from routes.pressure_test import _is_right

    pick = FakePicker([REAL_CALM, REAL_CLOCK])
    pair = asyncio.run(pt.build_pair(None, "u1", "piece_safety", "high", pick=pick))
    db = FakeStore()

    calm_right = _is_right(pair["items"][pt.CALM], "Qxd5")
    asyncio.run(pt.record_attempt(db, user_id="u1", pair_id=pair["pair_id"],
                                 arm=pt.CALM, concept="piece_safety",
                                 puzzle_id=pair["items"][pt.CALM]["puzzle_id"],
                                 correct=calm_right, ms=48000))
    clock_right = _is_right(pair["items"][pt.CLOCK], "Bxf6")
    asyncio.run(pt.record_attempt(db, user_id="u1", pair_id=pair["pair_id"],
                                 arm=pt.CLOCK, concept="piece_safety",
                                 puzzle_id=pair["items"][pt.CLOCK]["puzzle_id"],
                                 correct=clock_right, ms=11000,
                                 clock_seconds=pt.CLOCK_SECONDS))

    for row in db.rows:
        row["attempted_at"] = db.rows.index(row)
    got = pt.read_pair(db.rows)
    assert calm_right is True and clock_right is False
    assert got["verdict"] == pt.PRESSURE
    assert got["next_step"] == "work_on_staying_steady"
    assert got["calm"]["ms"] == 48000 and got["clock"]["ms"] == 11000
