"""Real-game positions for the thinking habits' look backs
(services/habit_positions.py, chessguru_tasks/CURRICULUM/week_two_proposal.md).

The positions below are real rows of the public Lichess puzzle file, given as
Lichess gives them (FEN before the setup move, then the moves).
"""
from __future__ import annotations

import asyncio
import json
import os
import random
import sys
from datetime import date

import chess
import pytest

_BACKEND_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
if _BACKEND_ROOT not in sys.path:
    sys.path.insert(0, _BACKEND_ROOT)

from services import daily_plan as dp  # noqa: E402
from services import first_steps as fs  # noqa: E402
from services import habit_positions as hp  # noqa: E402

LICHESS = {
    # Black's queen takes the rook on d1, with check; nothing can take it back.
    "007OE": ("8/pkp5/2p1p3/3p4/N2q4/1n4Q1/PPP3Pr/K2R4 w - - 2 29", "a2b3 d4d1 a1a2 h2h1 a4c5 b7b6", 1281),
    # Their knight takes the rook on e6; the bishop takes the knight on f5, with check.
    "00d6g": ("r4n2/1p4pk/2p1R3/p2p1nPp/7P/3P1P1B/PP6/2K4R b - - 0 23", "f8e6 h3f5 g7g6 f5e6", 948),
    # Their bishop took on b5; the knight takes the pawn on e7, with check. A
    # pawn: "a piece you can win" would not be true.
    "00BNd": ("1rr3k1/3bppbp/3p1np1/1B1N4/P2BP3/5P2/P2R2PP/R5K1 b - - 0 21", "d7b5 d5e7 g8f8 e7c8", 906),
    # Their knight jumps to f2 and hits the rook on d1; only Rf1 keeps everything safe.
    "0AaC0": ("8/8/1p2pk1p/2b1r1pP/6P1/1R1B3n/6K1/3R4 b - - 7 56", "h3f2 d1f1 f6e7 f1f2", 1196),
    # Their pawn hits the knight on a4; only Nb6 saves it.
    "0BS1o": ("2r2rk1/1p3p2/p3p2p/4b1p1/N7/2P5/PP3PPP/3R1RK1 b - - 0 20", "b7b5 a4b6 c8c6 b6d7 e5d6 d7f8", 1049),
    # Their knight takes his queen on c4. Ra8+ is free, but so is taking the
    # knight back (Rxc4): two answers the class would grade right.
    "005N7": ("r6k/2q3pp/8/2p1n3/R1Qp4/7P/2PB1PP1/6K1 b - - 0 32", "e5c4 a4a8 c7b8 a8b8", 680),
}


def _row(pid):
    fen, moves, rating = LICHESS[pid]
    _, setup, board, sol = hp.student_position(fen, moves.split())
    return [pid, rating, board.fen(), sol.uci(), chess.square_name(setup.to_square)]


@pytest.fixture
def stored(tmp_path, monkeypatch):
    path = tmp_path / "habit_positions.json"
    path.write_text(json.dumps({"pools": {"win_free": [_row("007OE"), _row("00d6g")],
                                          "save": [_row("0AaC0"), _row("0BS1o")]}}), encoding="utf-8")
    monkeypatch.setattr(hp, "DATA", path)
    hp.pools.cache_clear()
    yield
    hp.pools.cache_clear()


def _checks(pid):
    fen, moves, _ = LICHESS[pid]
    pos = hp.student_position(fen, moves.split())
    return {name: check(*pos) for name, check in hp.CHECKS.items()}


# --------------------------------------------------------------------------
# The offline checks
# --------------------------------------------------------------------------
def test_the_checks_keep_a_free_piece_and_a_piece_to_save():
    assert _checks("007OE") == {"win_free": True, "save": False}
    assert _checks("00d6g") == {"win_free": True, "save": False}
    assert _checks("0AaC0") == {"win_free": False, "save": True}
    assert _checks("0BS1o") == {"win_free": False, "save": True}


def test_a_second_free_capture_even_a_take_back_rules_the_position_out():
    assert _checks("005N7")["win_free"] is False


def test_a_free_pawn_is_not_a_free_piece():
    assert _checks("00BNd")["win_free"] is False


# --------------------------------------------------------------------------
# The item the class engine grades
# --------------------------------------------------------------------------
def test_the_class_grader_and_the_engine_agree_on_the_one_answer(stored):
    for pid, pool in (("007OE", "win_free"), ("00d6g", "win_free"), ("0AaC0", "save"), ("0BS1o", "save")):
        item = hp.item_by_id(hp.item_id(pool, pid))
        row = _row(pid)
        assert fs.answers(item) == {row[3]}, pid
        assert fs._grade_move_goal(item, row[3])["outcome"] == "right"


def test_the_words_come_from_the_board(stored):
    taken = hp.item_by_id("real-win_free-00d6g")
    assert taken["right"] == "Free. The knight on f5 had no protector."
    assert taken["flip"] is False and "marks" not in taken
    queen = hp.item_by_id("real-win_free-007OE")
    assert queen["right"] == "Free. The rook on d1 had no protector." and queen["flip"] is True
    save = hp.item_by_id("real-save-0AaC0")
    assert save["marks"] == ["f2"] and save["part"] == "Look back"
    assert fs._grade_move_goal(save, "d1d2")["outcome"] == "wrong"


def test_a_position_only_belongs_to_the_habits_it_tests(stored):
    assert fs.item_by_id(fs.class_by_id("captures"), "real-win_free-00d6g")["goal"] == "win_free"
    assert fs.item_by_id(fs.class_by_id("threats"), "real-win_free-00d6g") is None
    assert fs.item_by_id(fs.class_by_id("threats"), "real-save-0BS1o")["goal"] == "save"
    assert fs.item_by_id(fs.class_by_id("rook"), "real-save-0BS1o") is None
    assert hp.item_by_id("real-save-nope") is None and hp.item_by_id("cap-recall") is None


# --------------------------------------------------------------------------
# The pick
# --------------------------------------------------------------------------
def test_the_pick_is_near_his_level_and_never_one_he_has_seen(stored):
    rng = random.Random(1)
    assert hp.pick("captures", 850, [], rng)["id"] == "real-win_free-00d6g"       # 550-950 holds the 948
    assert hp.pick("captures", 1250, [], rng)["id"] == "real-win_free-007OE"
    # Nothing near his level left: any he has not seen.
    assert hp.pick("captures", 800, ["real-win_free-00d6g"], rng)["id"] == "real-win_free-007OE"
    assert hp.pick("captures", 800, ["real-win_free-00d6g", "real-win_free-007OE"], rng) is None
    assert hp.pick("threats", 1100, [], rng)["goal"] == "save"
    assert hp.pick("opening_basics", 800, [], rng) is None


def test_before_every_move_draws_from_both(stored):
    goals = {hp.pick("before_you_move", 1100, [], random.Random(s))["goal"] for s in range(20)}
    assert goals == {"win_free", "save"}


def test_with_no_file_every_habit_keeps_its_recall_item(monkeypatch, tmp_path):
    monkeypatch.setattr(hp, "DATA", tmp_path / "missing.json")
    hp.pools.cache_clear()
    try:
        assert hp.pick("captures", 800, []) is None
        assert fs.item_by_id(fs.class_by_id("captures"), "real-win_free-00d6g") is None
    finally:
        hp.pools.cache_clear()


# --------------------------------------------------------------------------
# The day card
# --------------------------------------------------------------------------
def test_the_day_card_names_the_new_position_and_says_it_is_new():
    due = {"id": "steps:captures", "reason_code": "due", "first_practised": None, "item": "real-win_free-00d6g"}
    task = dp.basics_look_back(due, date(2026, 12, 14))
    assert task["url"] == "/learn-the-moves?class=captures&recall=1&item=real-win_free-00d6g"
    assert task["text"] == "You learned this more than a week ago. One new position from a real game, to show it stuck."
    plain = dp.basics_look_back({**due, "id": "steps:opening_basics", "item": None}, date(2026, 12, 14))
    assert plain["url"] == "/learn-the-moves?class=opening_basics&recall=1"
    assert plain["text"] == "You learned this more than a week ago. One position, to show it stuck."


class _Sessions:
    def __init__(self, rows):
        self.rows = rows

    def find(self, query, projection=None):
        def ok(r, k, v):
            return r.get(k) in v["$in"] if isinstance(v, dict) else r.get(k) == v

        rows = [r for r in self.rows if all(ok(r, k, v) for k, v in query.items())]
        return _Cursor(rows)


class _Cursor:
    def __init__(self, rows):
        self.rows = rows

    def limit(self, n):
        self.rows = self.rows[:n]
        return self

    async def to_list(self, _n):
        return list(self.rows)


def test_the_day_plan_skips_positions_he_has_had_and_keeps_one_all_day(stored):
    had = {"user_id": "u1", "self_serve": True, "kind": "recall", "class_id": "captures",
           "items": [{"item_id": "real-win_free-00d6g"}]}
    db = {fs.SESSIONS: _Sessions([had])}
    picked = asyncio.run(dp._habit_position(db, "u1", "captures", 800, date(2026, 12, 14)))
    assert picked == {"item": "real-win_free-007OE"}
    assert asyncio.run(dp._habit_position(db, "u1", "opening_basics", 800, date(2026, 12, 14))) == {}
    fresh = {fs.SESSIONS: _Sessions([])}
    days = {asyncio.run(dp._habit_position(fresh, "u2", "before_you_move", 1100, date(2026, 12, 14)))["item"]
            for _ in range(5)}
    assert len(days) == 1


# --------------------------------------------------------------------------
# Practice on real games (the day after a habit class)
# --------------------------------------------------------------------------
def test_the_practice_card_names_its_positions_in_words():
    pick = {"id": "steps:captures", "reason_text": "You passed it yesterday.", "reason_code": "practice",
            "practice": True, "items": ["real-win_free-007OE", "real-win_free-00d6g", "real-save-0AaC0"]}
    task = dp.curriculum_basics_task(pick)
    assert task["id"] == "practice:steps:captures" and task["of"] == "steps:captures" and task["practice"] is True
    assert task["title"] == "Practise it on real games: spot every capture."
    assert task["text"] == "You passed it yesterday. Three positions from real games, near your level."
    assert task["url"] == ("/learn-the-moves?class=captures&practice=1"
                           "&items=real-win_free-007OE,real-win_free-00d6g,real-save-0AaC0")
    assert dp.curriculum_basics_task({**pick, "items": []}) is None
    assert hp.PRACTICE_COUNT == 3


def test_practice_is_offered_once_and_ticked_by_its_own_session():
    history = [{"tasks": [{"id": "practice:steps:captures", "of": "steps:captures", "practice": True}]},
               {"tasks": [{"id": "steps:threats", "of": None}]}]
    assert dp.practice_offered(history) == {"steps:captures"}
    tasks = [{"id": "practice:steps:captures", "action": "class", "class_id": "captures", "practice": True},
             {"id": "steps:captures", "action": "class", "class_id": "captures", "recall": False}]
    from datetime import datetime, timezone

    dp.apply_proofs(tasks, {}, {}, {}, datetime.now(timezone.utc), {("captures", "practice"): 1})
    assert tasks[0].get("done_at") and not tasks[1].get("done_at")


def test_practice_and_look_back_never_share_a_position(stored):
    db = {fs.SESSIONS: _Sessions([{"user_id": "u1", "self_serve": True, "kind": "practice", "class_id": "threats",
                                   "items": [{"item_id": "real-save-0AaC0"}]}])}
    day = date(2026, 12, 14)
    # A practice position counts as seen for the next pick.
    assert asyncio.run(dp._habit_positions(db, "u1", "threats", 1100, day, 3)) == ["real-save-0BS1o"]
    # The same day's look back skips the day's practice positions.
    assert asyncio.run(dp._habit_position(db, "u1", "threats", 1100, day, ["real-save-0BS1o"])) == {}


def test_a_wrong_save_says_in_danger_not_free(stored):
    """0AaC0: their knight hits the rook on d1 and the bishop on d3, which
    the rook on b3 protects. Danger is not always "free"."""
    item = hp.item_by_id("real-save-0AaC0")
    out = fs._grade_move_goal(item, "b3b4")
    assert out["outcome"] == "wrong" and out["kind"] == "still_hanging"
    assert out["say"] == "Something of yours is still in danger. Look again before you move."
    assert "free" not in fs.words("still_hanging", "R")
