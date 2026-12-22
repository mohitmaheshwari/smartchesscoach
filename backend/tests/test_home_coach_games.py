"""Home's talk reads games played against the coach (coordinator, 14 Dec).

Progress 2 still leaves them out. In the talk, the game is said to be one with
the coach. No praise for taking a piece the coach left: it may have been left
on purpose (trap lessons, bait). Misses and kept chances from coach games are
fine.
"""
import asyncio
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import home_two_student as h2  # noqa: E402
from services import praise_talk as pt  # noqa: E402
from services import progress_two as p2  # noqa: E402

DAY = datetime(2026, 12, 8, 9, 0, tzinfo=timezone.utc)
FEN = "r1bqk1nr/pppp1ppp/2n5/2b1p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4"
COACH_GAME = {"user_id": "u1", "game_id": "c1", "user_color": "white", "played_at_utc": DAY, "platform": "coach",
              "is_analyzed": True}
LICHESS_GAME = {"user_id": "u1", "game_id": "g1", "user_color": "white", "played_at_utc": DAY, "platform": "lichess",
                "is_analyzed": True}
MISS = {"user_id": "u1", "game_id": "c1", "ply": 7, "move_number": 4, "color": "white", "fen_before": FEN,
        "move_uci": "f3e5", "missed_pattern": "piece_safety", "subtype": "simple_hang",
        "severity": "critical", "cp_loss": 300}
# 18.Bxd8 takes a queen; 7.Qe2 keeps the queen safe (as in test_praise_talk).
BXD8 = ("1rbq1rk1/p2p1pbp/2nQ2p1/1pP1P1B1/3P4/8/PP3PPP/R3K2R w KQ - 3 18", "g5d8")
QE2 = ("r1bqk1nr/pppp1p1p/6p1/4P2Q/1bn5/8/PPPP1PPP/RNB1K2R w KQkq - 0 7", "h5e2")


class _Cursor:
    def __init__(self, rows):
        self.rows = rows

    def sort(self, *_a, **_k):
        return self

    def limit(self, *_a, **_k):
        return self

    async def to_list(self, length=None):
        return list(self.rows)


class _Coll:
    def __init__(self, rows):
        self.rows = rows

    def _keep(self, query, row):
        for k, v in query.items():
            if k in ("fen_before",):
                continue
            if isinstance(v, dict) and "$in" in v:
                if row.get(k) not in v["$in"]:
                    return False
            elif row.get(k) != v:
                return False
        return True

    def find(self, query, *_a, **_k):
        return _Cursor([r for r in self.rows if self._keep(query, r)])

    async def find_one(self, query, *_a, **_k):
        return next((r for r in self.rows if self._keep(query, r)), None)


class _Db:
    def __init__(self, games, rows):
        self.games = _Coll(games)
        self.move_observations = _Coll(rows)


# -- reading ---------------------------------------------------------------
def test_progress_two_still_leaves_coach_games_out():
    games, rows = asyncio.run(p2.games_and_moves(_Db([COACH_GAME], [MISS]), "u1"))
    assert games == [] and rows == []


def test_homes_talk_reads_them_and_says_whose_game():
    games, rows = asyncio.run(p2.games_and_moves(_Db([COACH_GAME], [MISS]), "u1",
                                                 with_coach_games=True))
    assert [g["game_id"] for g in games] == ["c1"] and len(rows) == 1
    one = p2.moments_from(games, rows, most=1, order="age")[0]
    assert one["with_me"] is True
    opening = h2.turns_for(one)[0]["lines"][0]
    assert opening == "I have just been through the game you played with me a while ago."  # no date (22 Dec)


def test_a_game_from_elsewhere_is_still_just_your_game():
    one = p2.moments_from([LICHESS_GAME], [dict(MISS, game_id="g1")], most=1, order="age")[0]
    assert one["with_me"] is False
    assert h2.turns_for(one)[0]["lines"][0] == "I have just been through the game you played a while ago."


def test_the_picked_coach_game_move_is_found_again(monkeypatch):
    """The move coach memory picks from a coach game is a move the talk can
    show: moment_at reads coach games."""
    db = _Db([COACH_GAME], [MISS])

    async def no_objective(*_a, **_k):
        return None

    async def no_reason(*_a, **_k):
        return None

    from services import coaching_objective, moment_reason
    monkeypatch.setattr(coaching_objective, "active_objective", no_objective)
    monkeypatch.setattr(moment_reason, "attach", no_reason)
    found = asyncio.run(h2.moment_at(db, "u1", "c1", 7))
    assert found and found["game_id"] == "c1" and found["with_me"] is True


# -- praise ----------------------------------------------------------------
@pytest.fixture
def engine_agrees(monkeypatch):
    from services import objective_practice as op

    async def yes(_db, _row):
        return True
    monkeypatch.setattr(op, "engine_agrees_it_was_good", yes)


PRAISE_ROWS = [
    {"user_id": "u1", "game_id": "c1", "ply": 35, "move_number": 18, "fen_before": BXD8[0], "move_uci": BXD8[1],
     "move_san": "Bxd8", "punished_opponent_blunder": True},
    {"user_id": "u1", "game_id": "c1", "ply": 13, "move_number": 7, "fen_before": QE2[0], "move_uci": QE2[1],
     "move_san": "Qe2", "responded_to_threat": True},
]


def test_no_praise_for_taking_a_piece_the_coach_left(engine_agrees):
    db = _Db([COACH_GAME], PRAISE_ROWS)
    got = asyncio.run(pt.praise_moves(db, "u1", ["c1"]))
    assert [g["kind"] for g in got] == ["responded_to_threat"]
    assert asyncio.run(pt.good_move_at(db, "u1", "c1", 35)) is None


def test_a_kept_chance_in_a_coach_game_is_praised_as_a_game_with_me(engine_agrees):
    db = _Db([COACH_GAME], PRAISE_ROWS)
    one = asyncio.run(pt.good_move_at(db, "u1", "c1", 13))
    assert one["kind"] == "responded_to_threat" and one["with_me"] is True
    assert pt.turns(one)[0]["lines"][0] == "I have just been through the game you played with me a while ago."


def test_taking_a_piece_in_a_game_from_elsewhere_is_still_praised(engine_agrees):
    rows = [dict(r, game_id="g1") for r in PRAISE_ROWS]
    got = asyncio.run(pt.praise_moves(_Db([LICHESS_GAME], rows), "u1", ["g1"]))
    assert got[0]["kind"] == "punished_opponent_blunder" and got[0]["with_me"] is False
