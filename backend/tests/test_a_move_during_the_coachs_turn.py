"""
A move sent while the coach still owes its reply restarts the reply, and nothing is lost.

Tester, 2026-12-14, game 40f8b01f: after 6.c3 the coach never replied. A deploy
killed the reply task. The page gave up after a minute and said "Your turn", and
every later move hit a board where Black was to move: IllegalMoveError, a 500,
the move "ignored". Nothing restarted the coach, because only GET /state did that,
and the page had stopped asking.

Now:
- POST /move and /move/confirm restart the reply and answer 409 `coach_moving`.
- The move the coach owes a reply to (6.c3) stays stored and is the one answered.
- Both pages go back to waiting on that answer, and their wait never hands the
  board back while the coach still owes the move.
"""

import asyncio
import io
import json
import os
import sys
from datetime import datetime, timedelta, timezone

import chess

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import routes.coach_play as route  # noqa: E402
from services.coach_turn_recovery import RESUME_AFTER_S, clear_resuming  # noqa: E402

MOVES = ["e4", "e5", "Nf3", "Nc6", "Bc4", "Bc5", "Bxf7+", "Kxf7", "d4", "exd4", "c3"]
SID = "freeze-1"


def _frozen_session(**over):
    """The tester's game, stopped after 6.c3: the coach owes a reply nobody is making."""
    board, history = chess.Board(), []
    ago = datetime.now(timezone.utc) - timedelta(seconds=RESUME_AFTER_S + 60)
    for i, san in enumerate(MOVES):
        before = board.fen()
        board.push_san(san)
        history.append({"move": san, "by": "player" if i % 2 == 0 else "coach",
                        "fen_before": before, "fen_after": board.fen(),
                        "timestamp": (ago + timedelta(seconds=i)).isoformat()})
    doc = {"session_id": SID, "user_id": "u", "status": "active", "user_color": "white",
           "user_rating": 1200, "action_revision": 0, "coach_move_pending": True,
           "current_fen": board.fen(), "move_history": history, "experience_version": "unified_v1"}
    doc.update(over)
    return doc


class _Sessions:
    def __init__(self, doc):
        self.doc = doc

    async def find_one(self, q, proj=None):
        return dict(self.doc) if q.get("session_id") == self.doc["session_id"] else None

    async def update_one(self, q, u, upsert=False):
        self.doc.update(u.get("$set") or {})


class _AnyColl:
    async def insert_one(self, *a, **k): return None
    async def update_one(self, *a, **k): return None
    async def find_one(self, *a, **k): return None


class _DB:
    def __init__(self, doc):
        self.coach_sessions = _Sessions(doc)

    def __getattr__(self, name):
        return _AnyColl()


class _User:
    user_id = "u"


def _install(monkeypatch, doc):
    """A fake reply that does what the real one does at the end: the coach's move lands."""
    db = _DB(doc)
    replied = []

    async def coach_replies(**kwargs):
        replied.append(kwargs)
        board = chess.Board(doc["current_fen"])
        reply = board.parse_san("Qe8")
        before = board.fen()
        board.push(reply)
        doc["move_history"] = doc["move_history"] + [
            {"move": "Qe8", "by": "coach", "fen_before": before, "fen_after": board.fen()}]
        doc.update(current_fen=board.fen(), coach_move_pending=False)

    monkeypatch.setattr(route, "db", db)
    monkeypatch.setattr(route, "_process_move_and_respond", coach_replies)
    clear_resuming(SID)
    return replied


def _body(resp):
    return json.loads(bytes(resp.body).decode("utf-8"))


def _send(endpoint, move):
    async def go():
        resp = await endpoint({"session_id": SID, "move": move}, _User())
        for _ in range(5):          # let the restarted reply run
            await asyncio.sleep(0)
        return resp
    return asyncio.run(go())


# ─── the reply a deploy killed ─────────────────────────────────────

def test_a_move_during_the_coachs_turn_restarts_the_reply(monkeypatch):
    doc = _frozen_session()
    replied = _install(monkeypatch, doc)
    resp = _send(route.make_coach_play_move, "b4")

    assert resp.status_code == 409                      # not a 500
    body = _body(resp)
    assert body["coach_moving"] is True and body["awaiting_coach"] is True
    assert body["user_move_recorded"] is False          # b4 was not played on the coach's turn
    assert body["current_fen"].split()[1] == "b"        # the page is shown the real position
    # The coach answered 6.c3, the move it owed.
    assert replied and replied[0]["user_move"] == "c3"
    assert doc["coach_move_pending"] is False
    assert [m["move"] for m in doc["move_history"][-2:]] == ["c3", "Qe8"]


def test_the_students_move_is_not_lost(monkeypatch):
    doc = _frozen_session()
    _install(monkeypatch, doc)
    _send(route.make_coach_play_move, "b4")
    # Every move the student made is still there, in order, and none twice.
    players = [m["move"] for m in doc["move_history"] if m["by"] == "player"]
    assert players == ["e4", "Nf3", "Bc4", "Bxf7+", "d4", "c3"]
    # It is the student's turn again, and their next move goes through as normal.
    assert chess.Board(doc["current_fen"]).turn == chess.WHITE

    async def check():
        return await route._coach_is_moving_answer(doc, "b4")
    assert asyncio.run(check()) is None


def test_a_resent_move_is_the_one_being_answered(monkeypatch):
    doc = _frozen_session()
    _install(monkeypatch, doc)
    body = _body(_send(route.make_coach_play_move, "c3"))
    assert body["coach_moving"] is True and body["user_move_recorded"] is True


def test_the_risky_move_route_answers_the_same(monkeypatch):
    doc = _frozen_session()
    replied = _install(monkeypatch, doc)
    resp = _send(route.confirm_risky_move, "b4")
    assert resp.status_code == 409 and _body(resp)["coach_moving"] is True
    assert replied and doc["coach_move_pending"] is False


def test_a_reply_still_running_is_not_started_twice(monkeypatch):
    doc = _frozen_session()
    doc["move_history"][-1]["timestamp"] = datetime.now(timezone.utc).isoformat()   # just played
    replied = _install(monkeypatch, doc)
    resp = _send(route.make_coach_play_move, "b4")
    assert resp.status_code == 409 and _body(resp)["coach_moving"] is True
    assert replied == []                                 # the running task will answer


def test_a_finished_game_is_not_held(monkeypatch):
    doc = _frozen_session(status="completed")
    _install(monkeypatch, doc)

    async def check():
        return await route._coach_is_moving_answer(doc, "b4")
    assert asyncio.run(check()) is None


# ─── both pages go back to waiting ─────────────────────────────────

def _page(*parts):
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return io.open(os.path.join(root, "frontend", "src", *parts), encoding="utf-8").read()


PAGES = {"new": ("pwc2", "CoachPlay2.jsx"), "old": ("pages", "CoachPlay.jsx")}


def test_every_move_answer_on_both_pages_handles_coach_moving():
    for name, parts in PAGES.items():
        src = _page(*parts)
        moves = src.count("/coach/play/move`") + src.count("/coach/play/move/confirm`")
        assert moves == 4, name
        # The override log's answer is not read; the other three are.
        assert src.count("if (data.coach_moving) {") == 3, name
        assert src.count("waitForTheCoachAgain(sessionId, data);") == 3, name


def test_neither_page_hands_the_board_back_while_the_coach_owes_a_move():
    for name, parts in PAGES.items():
        src = _page(*parts)
        timeout = src[src.index("Poll timeout after"):src.index('toast.error("Coach took too long to respond. Your turn.")')]
        assert "coachStillOwes" in timeout, name
        assert "lastData?.is_player_turn !== true" in timeout, name
        assert "lastCheck.status >= 500" in timeout, name           # a deploy in progress: wait
        assert timeout.index("if (coachStillOwes)") < timeout.index("setIsPlayerTurn(true);\n          setMoveStartTime"), name
