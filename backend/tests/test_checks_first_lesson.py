"""Checks first: the tap grader is exact, and an answer reaches coach memory
with help, never as "alone"."""
import chess
import pytest

from services import answer_memory as am
from services import checks_first_lesson as cf
from tests.test_coaching_relationship_read import T0, UID, _DB


def _keys(fen):
    return sorted(cf.check_taps(chess.Board(fen)))


# ── the tap grader ────────────────────────────────────────────────────────

def test_a_promotion_that_gives_check_is_one_tap():
    fen = "7k/4P3/8/8/8/8/8/K7 w - - 0 1"       # e8=Q+ and e8=R+ both check h8
    assert _keys(fen) == ["e7e8"]
    assert cf.grade_taps(fen, ["e7e8q"])["complete"] is True
    assert cf.grade_taps(fen, ["e7e8"])["complete"] is True
    assert cf.grade_taps(fen, [])["complete"] is False


def test_every_discovered_check_counts():
    fen = "k7/8/8/8/N7/8/8/R3K3 w - - 0 1"      # any knight move uncovers the rook
    assert _keys(fen) == ["a4b2", "a4b6", "a4c3", "a4c5"]
    part = cf.grade_taps(fen, ["a4b6"])
    assert part["complete"] is False and (part["found"], part["total"]) == (1, 4)
    assert cf.grade_taps(fen, ["a4b2", "a4b6", "a4c3", "a4c5"])["complete"] is True


def test_no_checks_means_done_with_nothing_tapped():
    fen = chess.STARTING_FEN
    assert _keys(fen) == []
    assert cf.grade_taps(fen, [])["complete"] is True
    wrong = cf.grade_taps(fen, ["e2e4"])
    assert wrong["complete"] is False and wrong["wrong"] == [{"uci": "e2e4", "san": "e4"}]
    assert cf.hint({"fen": fen}) == cf.WORDS["hint_none"]


def test_a_move_that_is_not_a_check_spoils_a_full_set():
    fen = "7k/4P3/8/8/8/8/8/K7 w - - 0 1"
    result = cf.grade_taps(fen, ["e7e8q", "a1b1"])
    assert result["complete"] is False and result["found"] == 1
    assert cf.tap_words(result) == ["You found 1 of 1 checks. Here they all are.", "Kb1 is not a check."]


def test_castling_with_check_is_a_check():
    fen = "5k2/8/8/8/8/8/8/4K2R w K - 0 1"     # O-O puts the rook on f1, facing f8
    assert "e1g1" in _keys(fen)


def test_the_board_queen_promotion_matches_the_accept_set():
    pos = {"accept": ["e7e8q"]}
    assert cf.grade_move(pos, "e7e8q") and cf.grade_move(pos, "e7e8")
    assert not cf.grade_move(pos, "e7e8n") and not cf.grade_move(pos, "a1b1")


# ── coach memory ──────────────────────────────────────────────────────────

POS = {"id": "t1", "fen": "7k/4P3/8/8/8/8/8/K7 w - - 0 1", "accept": ["e7e8q"],
       "answer": {"uci": "e7e8q", "san": "e8=Q+"}, "why": "machine sentence"}


@pytest.fixture
def one_position(monkeypatch):
    monkeypatch.setattr(cf, "position", lambda pid: POS if pid == "t1" else None)


def _events(db):
    doc = next(d for d in db.coaching_topics.docs if d["topic_key"] == cf.TOPIC_KEY)
    return doc["events"]


@pytest.mark.asyncio
async def test_a_right_answer_is_kept_with_the_idea_named(one_position):
    db = _DB()
    out = await cf.answer(db, UID, "t1", taps=["e7e8q"], move="e7e8q", hint_shown=False, now=T0)
    assert out["correct"] is True and out["help_state"] == "idea_named"
    ev = _events(db)[-1]
    assert ev["answer"] == am.RIGHT_WITH_HELP and ev["surface"] == cf.SURFACE
    assert ev["ref"] == {"kind": "lesson", "id": cf.item_id(POS)}


@pytest.mark.asyncio
async def test_the_hint_is_kept_as_a_hint(one_position):
    db = _DB()
    out = await cf.answer(db, UID, "t1", taps=["e7e8q"], move="e7e8q", hint_shown=True, now=T0)
    assert out["help_state"] == "hint" and _events(db)[-1]["answer"] == am.RIGHT_WITH_HELP


@pytest.mark.asyncio
async def test_the_right_move_after_missing_a_check_is_wrong(one_position):
    db = _DB()
    out = await cf.answer(db, UID, "t1", taps=[], move="e7e8q", hint_shown=False, now=T0)
    assert out["correct"] is False and out["move_right"] is True
    assert _events(db)[-1]["answer"] == am.WRONG


@pytest.mark.asyncio
async def test_no_position_no_answer(one_position):
    db = _DB()
    assert await cf.answer(db, UID, "nope", taps=[], move="e7e8q", hint_shown=False) is None
    assert not db.coaching_topics.docs


# ── a missing lesson file is "not ready", never a 500 ─────────────────────

@pytest.fixture
def missing_file(monkeypatch, tmp_path):
    monkeypatch.setattr(cf, "LESSON_PATH", tmp_path / "checks_first.json")
    cf._read_lesson.cache_clear()
    yield tmp_path / "checks_first.json"
    cf._read_lesson.cache_clear()


def test_a_missing_lesson_file_answers_not_ready_not_500(missing_file):
    # Release 147 shipped without the built file and GET /lessons/checks-first
    # answered 500. Every route that reads the file must answer 503, clean.
    from types import SimpleNamespace

    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from routes import lessons
    from routes.auth import get_current_user

    with pytest.raises(cf.LessonNotReady):
        cf.load_lesson()
    app = FastAPI()
    app.include_router(lessons.router, prefix="/api")
    app.dependency_overrides[get_current_user] = lambda: SimpleNamespace(user_id=UID)
    client = TestClient(app, raise_server_exceptions=False)
    calls = [client.get("/api/lessons/checks-first"),
             client.post("/api/lessons/checks-first/hint", json={"position_id": "cf01"}),
             client.post("/api/lessons/checks-first/taps", json={"position_id": "cf01", "taps": []}),
             client.post("/api/lessons/checks-first/answer",
                         json={"position_id": "cf01", "taps": [], "move": "e2e4"})]
    for r in calls:
        assert r.status_code == 503, (r.request.url, r.status_code, r.text)
        assert r.json()["detail"] == {"code": "lesson_not_ready", "message": cf.NOT_READY,
                                      "drill_url": "/training/theme/theme-mate_in_one?count=6&from=today"}

    # Once the file is there, the next request reads it: the failure was not cached.
    missing_file.write_text('{"lesson": "checks_first", "positions": [{"id": "cf01", "fen": "%s"}]}'
                            % chess.STARTING_FEN, encoding="utf-8")
    ok = client.get("/api/lessons/checks-first")
    assert ok.status_code == 200 and ok.json()["positions"][0]["id"] == "cf01"


# ── the built lesson file ─────────────────────────────────────────────────

def test_every_built_position_is_checked_by_the_machine():
    from services.position_reasons import explain_best_move
    lesson = cf.load_lesson()
    assert lesson["topic_key"] == cf.TOPIC_KEY and len(lesson["positions"]) >= 20
    for pos in lesson["positions"]:
        board = chess.Board(pos["fen"])
        assert board.is_valid() and not board.is_check()
        taps = cf.check_taps(board)
        assert sorted(c["uci"][:4] for c in pos["checks"]) == sorted(taps)
        assert pos["answer"]["uci"] in pos["accept"]
        assert all(u[:4] in taps for u in pos["accept"])          # only checks are accepted
        assert pos["why"] == explain_best_move(board, chess.Move.from_uci(pos["answer"]["uci"]))
        assert pos["source"] in ("lichess", "student_game")
        assert set(pos) == {"id", "fen", "source", "kind", "checks", "accept", "answer", "why"}
