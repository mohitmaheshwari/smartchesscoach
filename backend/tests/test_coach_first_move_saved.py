"""The coach's first move is in the stored game before the student can answer.

A student who played Black saw the coach's move, answered it, and was told
their move was illegal: the move had been shown and never saved.
"""

import asyncio
import ast
from pathlib import Path
from types import SimpleNamespace

import chess
import pytest

import routes.coach_play as play

START = chess.STARTING_FEN
BLACK_TO_MOVE = "rnbqkbnr/pppppppp/8/8/4P3/8/PPPP1PPP/RNBQKBNR b KQkq - 0 1"


class Sessions:
    """One stored game, with the two guards the real move writer relies on."""

    def __init__(self, doc):
        self.doc = doc

    async def find_one(self, *_a, **_k):
        return dict(self.doc)

    async def update_one(self, where, change):
        if where.get("current_fen", self.doc["current_fen"]) != self.doc["current_fen"]:
            return SimpleNamespace(modified_count=0)
        for key in where:
            if key.startswith("move_history."):
                if len(self.doc["move_history"]) > int(key.split(".")[1]):
                    return SimpleNamespace(modified_count=0)
        for key, value in (change.get("$push") or {}).items():
            self.doc.setdefault(key, []).append(value)
        self.doc.update(change.get("$set") or {})
        for key, by in (change.get("$inc") or {}).items():
            self.doc[key] = self.doc.get(key, 0) + by
        return SimpleNamespace(modified_count=1)


def _game(monkeypatch, *, fen=START, user_color="black", reply="e4"):
    from coach_play import coach_opponent

    async def get_move(self, _fen):
        return reply

    monkeypatch.setattr(coach_opponent.PedagogicalOpponent, "get_move", get_move)
    doc = {"session_id": "s1234567", "user_id": "u", "status": "active",
           "experience_version": "unified_v1", "game_mode": "coach",
           "user_color": user_color, "current_fen": fen, "fen_history": [fen],
           "move_history": [], "action_revision": 0}
    monkeypatch.setattr(play, "db", SimpleNamespace(coach_sessions=Sessions(doc)))
    session = SimpleNamespace(
        session_id="s1234567", user_color=user_color, current_fen=fen,
        move_history=[], fen_history=[fen], last_coach_move=None,
        user_rating=1200, action_revision=0)
    return doc, session


def test_the_move_shown_is_the_move_stored(monkeypatch):
    doc, session = _game(monkeypatch)
    assert asyncio.run(play._coach_plays_first(session)) is True
    assert [m["move"] for m in doc["move_history"]] == ["e4"]
    assert doc["current_fen"] == session.current_fen
    assert session.move_history == doc["move_history"]
    # and the student's answer is legal in the game the server holds
    board = chess.Board(doc["current_fen"])
    assert board.turn == chess.BLACK
    board.parse_san("e6")


def test_a_practice_position_where_the_student_is_white(monkeypatch):
    doc, session = _game(monkeypatch, fen=BLACK_TO_MOVE, user_color="white", reply="e5")
    assert asyncio.run(play._coach_plays_first(session)) is True
    assert [m["move"] for m in doc["move_history"]] == ["e5"]


def test_no_reply_leaves_the_game_waiting_for_the_coach(monkeypatch):
    doc, session = _game(monkeypatch, reply=None)
    assert asyncio.run(play._coach_plays_first(session)) is False
    assert doc["move_history"] == [] and session.current_fen == START


def test_a_finished_position_is_left_alone(monkeypatch):
    mate = "rnb1kbnr/pppp1ppp/8/4p3/6Pq/5P2/PPPPP2P/RNBQKBNR w KQkq - 1 3"
    doc, session = _game(monkeypatch, fen=mate)
    assert asyncio.run(play._coach_plays_first(session)) is False
    assert doc["move_history"] == []


@pytest.mark.parametrize("path, name, first, then", [
    ("routes/coach_play.py", "start_play_with_coach",
     "await _coach_plays_first(session)", "session.to_public_dict()"),
    ("coach_play/coach_game_session.py", "start_coach_session",
     "await _make_coach_move(db, session)", '"move_history": session.move_history'),
])
def test_every_start_saves_before_it_answers(path, name, first, then):
    source = (Path(__file__).parents[1] / path).read_text(encoding="utf-8")
    node = next(n for n in ast.parse(source).body
                if isinstance(n, ast.AsyncFunctionDef) and n.name == name)
    body = ast.get_source_segment(source, node)
    assert body.index(first) < body.index(then)
