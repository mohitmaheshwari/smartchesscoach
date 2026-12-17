"""Step 9D: the rook endings check. Three positions with no clock; 2 of 3
right drops the suspicion, 2 of 3 missed confirms it, and only a confirmed
verdict changes what the picker offers (coordinator, 17 Dec)."""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import chess
import pytest

os.environ.setdefault("JWT_SECRET", "test-only-secret")

from services import rook_ending_check as rec  # noqa: E402

ENGINE = os.environ.get("TEST_STOCKFISH",
                        "C:/Users/MIISCO/tools/stockfish_dl/stockfish/stockfish-windows-x86-64-avx2.exe")
SYZYGY = os.environ.get("TEST_SYZYGY", "C:/Users/MIISCO/chessguru_tablebases/syzygy/3-4-5")
OWN_FEN = "8/7p/5kp1/r4p2/P4P2/5KPP/8/R7 b - - 0 32"       # G-S11-01 move 32
CHECKS_ONLY_FEN = "8/5R2/p2P2kp/1p2P1p1/8/5RK1/r1r3PP/8 w - - 1 35"   # G-S11-12 move 35


# --------------------------------------------------------------------------
# The two theory positions
# --------------------------------------------------------------------------
def test_theory_file_has_the_two_agreed_positions():
    items = rec.theory_items()
    assert set(items) == {"philidor_defence", "lucena_moment"}
    assert items["philidor_defence"]["fen"].startswith("4k3/8/4K3/r3P3/8/8/8/7R b")
    assert items["philidor_defence"]["keeps_san"] == ["Ra6+"]
    assert items["lucena_moment"]["fen"].startswith("3K4/1P6/3k4/7R/8/8/1r6/8 w")
    assert sorted(items["lucena_moment"]["keeps_san"]) == ["Kc8", "Rh6+", "Rh7"]
    tree = json.loads((Path(rec.DATA).parent.parent / "coaching" / "endgame_theory_tree.json")
                      .read_text(encoding="utf-8"))
    assert tree["rook_endgames"]["lessons"]["philidor"]["positions"][1]["fen"] == items["philidor_defence"]["fen"]


@pytest.mark.skipif(not Path(SYZYGY, "KRPvKR.rtbw").exists(), reason="no Syzygy tablebase here")
def test_every_move_that_keeps_the_result_is_right_by_the_tablebase():
    import chess.syzygy

    with chess.syzygy.open_tablebase(SYZYGY) as tb:
        for item in rec.theory_items().values():
            board = chess.Board(item["fen"])
            scores = {}
            for m in board.legal_moves:
                board.push(m)
                scores[m.uci()] = -tb.probe_wdl(board)
                board.pop()
            best = max(scores.values())
            assert sorted(item["keeps_uci"]) == sorted(u for u, w in scores.items() if w == best)
            assert item["legal_moves"] == len(scores)


# --------------------------------------------------------------------------
# His own position: a fair test or none
# --------------------------------------------------------------------------
@pytest.fixture(scope="module")
def engine():
    if not Path(ENGINE).exists():
        pytest.skip("no Stockfish here")
    import chess.engine

    eng = chess.engine.SimpleEngine.popen_uci(ENGINE)
    eng.configure({"Threads": 1, "Hash": 64})
    yield eng
    eng.quit()


def test_own_position_lists_the_only_move_that_keeps_it_close(engine):
    got = rec.judge_own(OWN_FEN, "h7h5", engine)
    assert got["keeps_san"] == ["g5"] and got["played_san"] == "h5"


def test_own_position_is_not_a_test_when_he_played_a_right_move(engine):
    assert rec.judge_own(OWN_FEN, "g6g5", engine) is None


def test_own_position_is_not_a_test_when_every_right_move_is_a_check(engine):
    # 9B moved this one to the checks strand: it tests seeing checks.
    assert rec.judge_own(CHECKS_ONLY_FEN, "f3f2", engine) is None


def test_only_rook_and_pawn_endings_count():
    assert rec.rook_ending(chess.Board(OWN_FEN))
    assert not rec.rook_ending(chess.Board("8/5k2/8/8/8/2B5/r4K2/8 w - - 0 1"))
    assert not rec.rook_ending(chess.Board("8/5k2/8/3p4/8/8/3P1K2/8 w - - 0 1"))


# --------------------------------------------------------------------------
# The page and the grade
# --------------------------------------------------------------------------
def test_the_page_never_sees_the_right_moves():
    item = rec.theory_items()["philidor_defence"]
    page = rec.page_item(item)
    assert set(page) == {"token", "id", "fen", "side", "prompt"}
    assert "Ra6" not in json.dumps(page) and "a5a6" not in page["token"]
    assert rec.read_item(page["token"])["keeps_uci"] == ["a5a6"]
    assert page["prompt"] == "Black to move. Find a move that keeps the draw."


def test_grade_names_every_keeping_move_and_never_explains():
    item = rec.theory_items()["lucena_moment"]
    right = rec.grade(item, "h5h7")
    assert right["correct"] and right["text"] == "Yes. Rh7 keeps the win."
    wrong = rec.grade(item, "b7b8")
    assert not wrong["correct"]
    assert wrong["text"].startswith("Not this one. ") and wrong["text"].endswith(" keep the win.")
    for san in item["keeps_san"]:
        assert san in wrong["text"]
    assert rec.grade(item, "a1a2") == {"legal": False, "correct": False}


def test_own_position_grade_says_close_and_shows_his_game_move():
    item = {"id": "own_game", "fen": OWN_FEN, "result": "game close", "keeps_uci": ["g6g5"],
            "keeps_san": ["g5"], "played_san": "h5"}
    out = rec.grade(item, "h7h6")
    assert out["text"] == "Not this one. g5 keeps the game close."
    assert out["your_game"] == "In your game you played h5."
    assert rec.grade(item, "g6g5")["text"] == "Yes. g5 keeps the game close."


# --------------------------------------------------------------------------
# The verdict, read from coach memory
# --------------------------------------------------------------------------
def _event(key, answer, surface=rec.SURFACE, typ="attempted"):
    return {"type": typ, "surface": surface, "answer": answer, "ref": {"kind": "lesson", "id": rec.item_id(key)}}


class _Topics:
    def __init__(self, events):
        self.doc = {"user_id": "u", "topic_key": rec.TOPIC_KEY, "events": events}

    async def find_one(self, flt, proj=None):
        return self.doc if flt == {"user_id": "u", "topic_key": rec.TOPIC_KEY} else None


class _Db:
    def __init__(self, events):
        self.coaching_topics = _Topics(events)


@pytest.mark.asyncio
async def test_only_the_first_answer_to_each_position_counts():
    db = _Db([_event("own_game", "wrong"), _event("own_game", "wrong", typ="introduced"),
              _event("own_game", "right_alone"),                      # a retry: not counted
              _event("lucena_moment", "right_alone", surface="other"),  # another surface: not counted
              _event("philidor_defence", "right_alone")])
    assert await rec.first_answers(db, "u") == {"own_game": False, "philidor_defence": True}


@pytest.mark.parametrize("firsts,status,missed", [
    ({}, "open", []),
    ({"own_game": False}, "open", []),
    ({"own_game": False, "philidor_defence": True}, "open", []),
    ({"own_game": True, "philidor_defence": True}, "dropped", []),
    ({"own_game": False, "philidor_defence": True, "lucena_moment": True}, "dropped", []),
    ({"own_game": False, "philidor_defence": False}, "confirmed", ["skill:endgame_philidor"]),
    ({"own_game": True, "philidor_defence": False, "lucena_moment": False}, "confirmed",
     ["skill:endgame_philidor", "skill:endgame_lucena"]),
    ({"own_game": False, "philidor_defence": True, "lucena_moment": False}, "confirmed",
     ["skill:endgame_lucena"]),
])
def test_two_of_three_decides_and_only_missed_theory_ideas_go_to_the_picker(firsts, status, missed):
    v = rec.verdict_of(firsts)
    assert v["status"] == status and v["missed_ideas"] == missed


# --------------------------------------------------------------------------
# The two runs split at the picker
# --------------------------------------------------------------------------
@pytest.mark.asyncio
async def test_confirmed_passes_the_missed_ideas_and_dropped_passes_none(monkeypatch):
    from services import daily_plan as dp

    seen = []

    async def curriculum(db, uid, rating, history, day, rec_, priority, game, now=None, knowledge_missed=()):
        seen.append(list(knowledge_missed))
        return {"knowledge": {"id": "skill:x", "title": "X"}}, None

    async def knowledge_and_game(db, uid, file, history):
        return [], None, {}

    class _Find:
        def sort(self, *a):
            return self

        def limit(self, n):
            return self

        async def to_list(self, n):
            return []

    class _Coll:
        def find(self, *a, **k):
            return _Find()

        async def find_one(self, *a, **k):
            return {"rating": 1600}

    class _AnyDb(dict):
        def __getitem__(self, k):
            return _Coll()

    monkeypatch.setattr(dp, "curriculum", curriculum)
    monkeypatch.setattr(dp, "_knowledge_and_game", knowledge_and_game)
    await rec.next_pick(_AnyDb(), "u", ["skill:endgame_lucena"])
    await rec.next_pick(_AnyDb(), "u", [])
    assert seen == [["skill:endgame_lucena"], []]


def test_the_picker_offers_the_missed_endgame_idea_and_nothing_changes_without_it():
    from services import curriculum_map as cm

    ideas = cm.curriculum_map()
    now = datetime(2026, 12, 17, tzinfo=timezone.utc)
    for rating in (1500, 1895):
        base = cm.next_new(ideas, {}, rating, now=now, family_order=("knowledge",))
        got = cm.next_new(ideas, {}, rating, now=now, family_order=("knowledge",),
                          missed=["skill:endgame_philidor"])
        assert got["id"] == "skill:endgame_philidor"
        assert base["id"] != "skill:endgame_philidor"
        assert cm.next_new(ideas, {}, rating, now=now, family_order=("knowledge",), missed=[])["id"] == base["id"]


@pytest.mark.asyncio
async def test_no_verdict_when_nothing_is_left_to_ask(monkeypatch):
    # His own position could not be found and the two theory answers split.
    async def firsts(db, uid):
        return {"philidor_defence": True, "lucena_moment": False}

    async def nothing(db, uid):
        return []

    async def pick(db, uid, missed, now=None):
        return {"id": "skill:same", "title": "Same as before", "missed": list(missed)}

    async def no_objective(db, uid):
        return None

    from services import coaching_objective

    monkeypatch.setattr(rec, "first_answers", firsts)
    monkeypatch.setattr(rec, "items_for", nothing)
    monkeypatch.setattr(rec, "next_pick", pick)
    monkeypatch.setattr(coaching_objective, "active_objective", no_objective)
    out = await rec.state(None, "u")
    assert out["verdict"]["status"] == "short" and out["verdict"]["missed_ideas"] == []
    assert out["verdict_text"] == rec.WORDS["short"]
    assert out["next"]["missed"] == [] and out["next_text"] == "Your next lesson stays the same: Same as before."


def test_the_answer_keeps_its_own_words_next_to_the_verdict(monkeypatch):
    # The verdict once came back as `text` and overwrote "Yes. g5 ..." (local proof, 17 Dec).
    from types import SimpleNamespace

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from routes import lessons
    from routes.auth import get_current_user

    async def state(db, uid):
        return {"verdict": {"status": "open"}, "verdict_text": rec.WORDS["open"]}

    async def record(db, uid, item, correct, now=None):
        return ["introduced"]

    monkeypatch.setattr(rec, "state", state)
    monkeypatch.setattr(rec, "record", record)
    app = FastAPI()
    app.include_router(lessons.router, prefix="/api")
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(user_id="u")
    token = rec.page_item(rec.theory_items()["philidor_defence"])["token"]
    out = TestClient(app).post("/api/lessons/rook-endings-check/answer",
                               json={"token": token, "move": "a5a6"}).json()
    assert out["text"] == "Yes. Ra6+ keeps the draw." and out["verdict_text"] == rec.WORDS["open"]


def test_the_next_lesson_has_a_link_even_below_his_level():
    # The day card's lesson list keeps a rating window (1400-1799 for these):
    # at 1895 it has no link for a missed endgame idea, this page does.
    assert rec.lesson_url("skill:endgame_philidor") == "/endgames/rook_endgames/philidor"
    assert rec.lesson_url("skill:endgame_lucena") == "/endgames/rook_endgames/lucena"
    assert rec.lesson_url("skill:no_such_idea") is None
