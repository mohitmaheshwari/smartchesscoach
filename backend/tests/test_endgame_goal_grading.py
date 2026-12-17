"""Step 8A: endgame lessons grade the goal of the exercise, not the written move.

Kings Face Off, position 1 (`8/4k3/8/8/4K3/4P3/8/8 w`): Kd5 is written. Syzygy
says Kf5 and Ke5 win too, and Kf3 only draws. Before this, a student who played
Kf5 was marked wrong and shown the Kf3 text.
"""
from __future__ import annotations

import asyncio

import chess
import chess.engine
import pytest

from services import endgame_goal_check as goal
from services.endgame_theory_service import get_verified_lesson_data
from services.teaching_engine import process_endgame_move

OPPOSITION_1 = "8/4k3/8/8/4K3/4P3/8/8 w - - 0 1"


class _Lesson:
    def __init__(self, positions):
        self.document = {
            "session_id": "eg",
            "lesson_name": "Kings Face Off (Opposition)",
            "current_position_index": 0,
            "endgame_data": {"rule": "Use the opposition.", "positions": positions},
        }

    async def find_one(self, query):
        return dict(self.document) if query.get("session_id") == "eg" else None

    async def update_one(self, query, update):
        for key, value in update.get("$set", {}).items():
            self.document[key] = value
        for key, value in update.get("$inc", {}).items():
            self.document[key] = self.document.get(key, 0) + value


class _DB:
    def __init__(self, positions):
        self.coach_sessions = _Lesson(positions)


def _opposition_positions():
    lesson = get_verified_lesson_data("king_and_pawn", "opposition")
    positions = lesson["positions"]
    assert positions[0]["fen"].split(" ")[:2] == OPPOSITION_1.split(" ")[:2]
    assert positions[0]["correct_move_san"] == "Kd5"
    return positions


def _no_tablebase(monkeypatch):
    monkeypatch.setattr("services.exact_endgame_service.probe_configured_fathom",
                        lambda fen: (None, "disabled"))


# ── thresholds (measured against Syzygy, see endgame_goal_check) ─────────

def _score(cp=None, mate=None, turn=chess.WHITE):
    inner = chess.engine.Mate(mate) if mate is not None else chess.engine.Cp(cp)
    return chess.engine.PovScore(inner, turn)


def test_outcome_thresholds():
    assert goal.outcome_of(_score(430), chess.WHITE) == goal.WIN
    assert goal.outcome_of(_score(39), chess.WHITE) == goal.DRAW
    assert goal.outcome_of(_score(-428), chess.WHITE) == goal.LOSS
    assert goal.outcome_of(_score(mate=12), chess.WHITE) == goal.WIN
    assert goal.outcome_of(_score(mate=-3), chess.WHITE) == goal.LOSS
    # Between a draw and a win: not clear, so no verdict.
    assert goal.outcome_of(_score(150), chess.WHITE) is None
    assert goal.outcome_of(None, chess.WHITE) is None


class _NoScore:
    def analyse(self, board, limit, root_moves=None, game=None):
        return {"pv": list(root_moves or [])}


def test_a_missing_engine_score_is_no_verdict_not_correct():
    r = goal.judge_with_engine(OPPOSITION_1, "e4f5", "e4d5", _NoScore())
    assert r["keeps_goal"] is None


def test_more_than_five_men_is_not_judged_by_the_engine():
    fen = "k7/5ppp/8/5PPP/8/8/8/K7 w - - 0 1"        # breakthrough, 8 men
    r = goal.judge_with_engine(fen, "a1b1", "g5g6", _NoScore())
    assert r["keeps_goal"] is None
    assert r["reason"] == "outside_measured_range"


def test_when_the_written_move_mates_only_a_mate_counts():
    fen = "6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1"          # Ra8#
    assert goal.judge_with_engine(fen, "a1a7", "a1a8", _NoScore())["keeps_goal"] is False
    assert goal.judge_with_engine(fen, "a1a8", "a1a8", _NoScore())["keeps_goal"] is True


# ── the lesson, with the goal check standing in for the engine ───────────

def test_kf5_is_accepted_when_it_keeps_the_win(monkeypatch):
    _no_tablebase(monkeypatch)
    monkeypatch.setattr(goal, "judge", lambda fen, played, written: {
        "keeps_goal": True, "goal": "win", "played": "win", "reason": "engine_fixed_depth"})
    db = _DB(_opposition_positions())
    result = asyncio.run(process_endgame_move(db, "eg", "Kf5"))
    assert result["correct"] is True
    assert result["other_good_move"] is True
    assert result["demonstrated"] is False
    assert result["message"] == "Good move. Kf5 also wins. The lesson's move here is Kd5."
    assert "Kf3" not in result["message"]
    assert result["lesson_move"] == "Kd5"
    assert result["explanation"]                    # the lesson's own idea text
    assert db.coach_sessions.document["current_position_index"] == 1


def test_a_move_that_loses_the_goal_is_still_wrong(monkeypatch):
    _no_tablebase(monkeypatch)
    monkeypatch.setattr(goal, "judge", lambda fen, played, written: {
        "keeps_goal": False, "goal": "win", "played": "draw", "reason": "engine_fixed_depth"})
    result = asyncio.run(process_endgame_move(_DB(_opposition_positions()), "eg", "Kf3"))
    assert result["correct"] is False
    assert result["expected_move"] == "Kd5"


def test_no_verdict_from_the_check_keeps_the_written_move_only(monkeypatch):
    _no_tablebase(monkeypatch)
    monkeypatch.setattr(goal, "judge", lambda fen, played, written: {
        "keeps_goal": None, "goal": None, "played": None, "reason": "engine_failure"})
    result = asyncio.run(process_endgame_move(_DB(_opposition_positions()), "eg", "Kf5"))
    assert result["correct"] is False


def test_the_written_move_is_still_right_without_any_check(monkeypatch):
    _no_tablebase(monkeypatch)

    def never(*a, **k):
        raise AssertionError("the written move needs no engine")

    monkeypatch.setattr(goal, "judge", never)
    result = asyncio.run(process_endgame_move(_DB(_opposition_positions()), "eg", "Kd5"))
    assert result["correct"] is True
    assert "other_good_move" not in result


def test_a_tablebase_answer_is_never_overruled_for_a_non_mate(monkeypatch):
    """Fathom says a quiet move keeps the win; the written move mates. The
    exercise is the mate."""
    class _Exact:
        root_outcome = "win"
        result_preserving_moves_uci = ["a1a7", "a1a8"]

        def contract_dict(self):
            return {}

    monkeypatch.setattr("services.exact_endgame_service.probe_configured_fathom",
                        lambda fen: (_Exact(), "exact"))
    positions = [{"fen": "6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1", "correct_move_san": "Ra8#",
                  "correct_move_uci": "a1a8", "on_wrong": "Look for the mate."}]
    result = asyncio.run(process_endgame_move(_DB(positions), "eg", "Ra7"))
    assert result["correct"] is False


# ── the same, with the real engine ───────────────────────────────────────

@pytest.fixture(scope="module")
def engine():
    try:
        from stockfish_service import StockfishEngine
        wrapper = StockfishEngine(threads=1)
        wrapper.start()
    except Exception as exc:                                # noqa: BLE001
        pytest.skip(f"no Stockfish here: {exc}")
    yield wrapper.engine
    wrapper.stop()


@pytest.mark.parametrize("played,keeps", [("e4f5", True), ("e4e5", True), ("e4f3", False), ("e4d4", False)])
def test_opposition_position_1_with_the_engine(engine, played, keeps):
    """Syzygy: Kd5, Kf5, Ke5 win; Kf3 and Kd4 draw."""
    r = goal.judge_with_engine(OPPOSITION_1, played, "e4d5", engine)
    assert r["goal"] == goal.WIN
    assert r["keeps_goal"] is keeps, r


def test_opposition_position_2_d6_also_draws_with_the_engine(engine):
    """The lesson's own wrong-answer text says "d6 also draws"."""
    fen = "8/3k4/8/3PK3/8/8/8/8 w - - 0 1"
    r = goal.judge_with_engine(fen, "d5d6", "e5f6", engine)
    assert r["goal"] == goal.DRAW
    assert r["keeps_goal"] is True, r


# ── the /endgames page and the personalized lessons (check_move) ─────────

def test_check_move_accepts_kf5_when_it_keeps_the_win(monkeypatch):
    from services.endgame_theory_service import check_move

    monkeypatch.setattr(goal, "judge", lambda fen, played, written: {
        "keeps_goal": True, "goal": "win", "played": "win", "reason": "engine_fixed_depth"})
    r = check_move("king_and_pawn", "opposition", 0, "e4f5")
    assert r["correct"] is True
    assert r["other_good_move"] is True
    assert r["on_correct"] == "Good move. Kf5 also wins. The lesson's move here is Kd5."
    assert r["lesson_move_san"] == "Kd5"
    assert r["reason_contract"] is None
    assert r["demonstrated"] is False


def test_check_move_no_verdict_keeps_the_written_move_only(monkeypatch):
    from services.endgame_theory_service import check_move

    monkeypatch.setattr(goal, "judge", lambda fen, played, written: {
        "keeps_goal": None, "goal": None, "played": None, "reason": "engine_failure"})
    r = check_move("king_and_pawn", "opposition", 0, "e4f5")
    assert r["correct"] is False
    assert "Kf3" not in r["on_wrong"]          # only the authored wrong example gets that text


def test_check_move_with_the_engine(engine, monkeypatch):
    from services.endgame_theory_service import check_move
    from stockfish_service import StockfishEngine  # noqa: F401  (engine fixture proves it starts)

    assert check_move("king_and_pawn", "opposition", 0, "e4f5")["correct"] is True
    assert check_move("king_and_pawn", "opposition", 0, "e4e5")["correct"] is True
    assert check_move("king_and_pawn", "opposition", 0, "e4f3")["correct"] is False
    assert check_move("king_and_pawn", "opposition", 1, "d5d6")["correct"] is True


def test_the_personalized_lesson_passes_a_goal_keeping_move(monkeypatch):
    from services.personalized_lesson_adapter import grade_personalized_move

    monkeypatch.setattr(goal, "judge", lambda fen, played, written: {
        "keeps_goal": True, "goal": "win", "played": "win", "reason": "engine_fixed_depth"})
    r = asyncio.run(grade_personalized_move(
        {"kind": "endgame", "category_key": "king_and_pawn", "lesson_key": "opposition"},
        {"_endgame_position_index": 0}, "e4f5"))
    assert r["correct"] is True
    assert r["target_result"] == "pass"
    assert r["other_good_move"] is True
    assert r["answer_san"] == "Kd5"


@pytest.mark.parametrize("uci,wins", [
    ("c2d3", True), ("c2c3", True), ("c2b3", True),            # the three written moves
    ("b2b3", False), ("b2b4", False), ("c2d2", False), ("c2b1", False),
])
def test_key_squares_0_tests_the_idea(engine, uci, wins):
    """key_squares 0 (`8/2k5/8/8/8/8/1PK5/8 w`, replaced 17 Dec 2026): with
    Black's King on c7, Syzygy says exactly Kd3, Kc3 and Kb3 win; the pawn
    pushes and the backward King moves only draw. The old position (Black's
    King on h8) won with all nine moves, so it tested nothing."""
    from services.endgame_theory_service import check_move

    r = check_move("king_and_pawn", "key_squares", 0, uci)
    assert r["correct"] is wins
    if not wins and uci == "b2b3":
        assert r["on_wrong"].startswith("That move only draws.")


def test_the_zugzwang_lesson_is_hidden_with_its_reason():
    """Positions 0 and 2 ask for the longest resistance in a lost position,
    which no check here can grade (see the quarantine_reason)."""
    import json
    from services.endgame_theory_service import TREE_PATH, get_all_categories, check_move

    raw = json.loads(TREE_PATH.read_text(encoding="utf-8"))
    lesson = raw["practical_endgames"]["lessons"]["zugzwang"]
    assert lesson["publication_status"] == "quarantined"
    assert "Kd3 M-24, Kc3 M-24, Ke3 M-20" in lesson["quarantine_reason"]
    assert get_verified_lesson_data("practical_endgames", "zugzwang") is None
    shown = [l["key"] for c in get_all_categories() for l in c["lessons"]]
    assert "zugzwang" not in shown
    assert check_move("practical_endgames", "zugzwang", 0, "d4c3") == {"error": "Verified lesson not found"}
