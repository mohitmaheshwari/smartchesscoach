"""Watch phase 2, step 1: pause and try your own idea (docs/watch_explore_and_other_games_scope.md,
docs/intelligent_watch_scope.md). The page asks for it only when the session says explore; the
moves go through the review page's line board, recorded as coming from Watch."""
import asyncio
from pathlib import Path

from routes import coach_watch as r
from routes import line_board as lbr
from tests.test_watch_games import _db, _stop, _User, _view, _writing  # noqa: F401

ROOT = Path(__file__).resolve().parents[2]


def test_explore_is_off_unless_the_switch_is_on(monkeypatch):
    monkeypatch.delenv(r.WATCH_EXPLORE_ENV, raising=False)
    assert r.watch_explore_on() is False
    monkeypatch.setenv(r.WATCH_EXPLORE_ENV, "1")
    assert r.watch_explore_on() is True
    monkeypatch.setenv(r.WATCH_EXPLORE_ENV, "true")       # only "1" turns it on
    assert r.watch_explore_on() is False


def test_a_ready_session_carries_the_switch(monkeypatch):
    monkeypatch.setattr(r, "db", _db())
    monkeypatch.setattr(r, "public_session", _view)
    r._speed_cache.update(at=0.0, speed=None)
    monkeypatch.delenv(r.WATCH_EXPLORE_ENV, raising=False)
    assert asyncio.run(r._state("ready"))["session"]["explore"] is False
    monkeypatch.setenv(r.WATCH_EXPLORE_ENV, "1")
    assert asyncio.run(r._state("ready"))["session"]["explore"] is True


def test_a_session_still_being_written_carries_it_too(monkeypatch):
    _writing(monkeypatch, [_stop(14)], 30)
    monkeypatch.setenv(r.WATCH_EXPLORE_ENV, "1")
    assert asyncio.run(r._state("new"))["session"]["explore"] is True


def test_both_compose_files_pass_the_switch_off_by_default():
    for name in ("docker-compose.yml", "docker-compose.prod.yml"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "- WATCH_EXPLORE=${WATCH_EXPLORE:-0}" in text, name


class _Events:
    def __init__(self): self.rows = []
    async def insert_one(self, doc): self.rows.append(doc)


class _DB:
    def __init__(self): self.line_board_events = _Events()


class _U:
    user_id = "u"


def _body(source):
    return lbr.LineMove(game_id="g", start_fen="8/8/8/8/8/8/8/K6k w - - 0 1", moves=[], move="Kb1", source=source)


def test_a_line_from_watch_is_recorded_as_watch_and_anything_else_as_review(monkeypatch):
    db = _DB()
    monkeypatch.setattr(lbr, "db", db)
    for source in ("watch", None, "review", "something-else"):
        asyncio.run(lbr._record(_U(), "g", _body(source), "move", {"student": {"san": "Kb1"}}))
    assert [row["source"] for row in db.line_board_events.rows] == ["watch", "review", "review", "review"]


# ---- 22 Dec, coordinator review: no "engine" in student text, one better move per screen -------

import chess  # noqa: E402

from services.line_board import ClientAnswers, step  # noqa: E402


def _quiet_reply():
    b = chess.Board()
    b.push_san("e4")
    return ClientAnswers(before_fen=chess.STARTING_FEN, best_uci="e2e4", best_cp=30, second_cp=25,
                         after_fen=b.fen(), pv_after_uci=["e7e5"], after_cp=-30)


def test_a_plain_reply_says_who_answers_and_never_engine():
    theirs = step(_quiet_reply(), chess.STARTING_FEN, [], "e4", user_color=chess.WHITE, rating=1200, depth=0)
    mine = step(_quiet_reply(), chess.STARTING_FEN, [], "e4", user_color=chess.BLACK, rating=1200, depth=0)
    assert theirs.to_dict()["reply"]["text"] == "They answer e5."
    # paused on the opponent's turn, the student moved the opponent's piece: the reply is theirs
    assert mine.to_dict()["reply"]["text"] == "You answer e5."
    for out in (theirs, mine):
        assert "engine" not in out.to_dict()["reply"]["text"].lower()


def _why(monkeypatch, better_move):
    import services.why_differential as wd
    seen = {}

    def fake_explain(fen, san, **kw):
        seen.update(kw)
        return {"found": False, "reason": "no_gap", "better_move": kw.get("alternative_san")}

    async def game_and_rating(user, game_id):
        return {"game_id": game_id}, 1200, chess.WHITE

    async def record(*a, **k):
        return None

    monkeypatch.setattr(wd, "explain", fake_explain)
    monkeypatch.setattr(lbr, "_game_and_rating", game_and_rating)
    monkeypatch.setattr(lbr, "_check_line", lambda game, body: None)
    monkeypatch.setattr(lbr, "_allow", lambda uid: True)
    monkeypatch.setattr(lbr, "_record", record)
    body = lbr.LineMove(game_id="g", start_fen=chess.STARTING_FEN, moves=[], move="a3",
                        source="watch", better_move=better_move)
    out = asyncio.run(lbr.line_why(body, user=_U()))
    return seen, out


def test_why_measures_against_the_better_move_the_verdict_named(monkeypatch):
    seen, out = _why(monkeypatch, "e4")
    assert seen["alternative_san"] == "e4" and out["better_move"] == "e4"


def test_why_ignores_a_named_move_that_is_illegal_or_the_move_played(monkeypatch):
    for bad in ("Qh5", "a3", "zz9", None):
        seen, _ = _why(monkeypatch, bad)
        assert seen["alternative_san"] is None, bad


def test_a_busy_engine_is_not_called_an_engine_to_the_student():
    import inspect
    src = inspect.getsource(lbr)
    assert "The engine is busy" not in src and "The coach is busy. Try again." in src
