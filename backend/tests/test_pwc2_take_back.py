"""One chance to take back the move that lost a piece, on the second page only."""

import asyncio
from types import SimpleNamespace

import chess
import pytest
from fastapi import HTTPException

import routes.coach_play as play
from services.pwc2_take_back import _what_took_it, take_back_offer, what_i_took

LOST = ["e4", "d5", "Nf3", "Nf6", "Bc4", "dxc4"]


def game(sans, bad=(4,), **extra):
    board, moves, decisions = chess.Board(), [], []
    for i, san in enumerate(sans):
        move, before = board.parse_san(san), board.fen()
        board.push(move)
        moves.append({"move": san, "uci": move.uci(), "by": "coach" if i % 2 else "player",
                      "fen_before": before})
        if not i % 2:
            decisions.append({"move_key": f"{i}:{move.uci()}", "eval_valid": True,
                              "move_quality": "blunder" if i in bad else "good"})
    return {"session_id": "s1", "user_id": "u", "pwc2": True, "status": "active",
            "experience_version": "unified_v1", "game_mode": "coach", "user_color": "white",
            "current_fen": board.fen(), "move_history": moves, "coaching_decisions": decisions,
            "evaluations": [{"move_index": i} for i in range(0, len(sans), 2)],
            "action_revision": 3, **extra}


def test_it_says_what_took_the_piece():
    doc = game(LOST)
    assert take_back_offer(doc) == {"fen": doc["current_fen"], "text": "My pawn took your bishop on c4."}


def test_no_offer_without_a_real_loss():
    assert take_back_offer(game(LOST, bad=())) is None                       # not a mistake
    assert take_back_offer(game(["e4", "d5", "Nf3", "dxe4"], bad=(2,))) is None  # a pawn
    assert take_back_offer(game(["e4", "e5", "Nf3", "Nc6", "Bb5", "a6", "Bxc6", "dxc6"], bad=(6,))) is None  # a trade
    assert take_back_offer(game(["e4", "d5", "Nf3", "Nf6", "Bc4", "Nxe4"])) is None  # something else was taken


def test_only_for_the_first_loss_and_only_at_once():
    assert take_back_offer(game(LOST + ["Ne5", "Qd5"])) is None
    assert take_back_offer(game(LOST, taken_back={"moves": []})) is None


def test_a_later_loss_is_said_and_not_offered():
    doc = game(LOST, taken_back={"moves": []})
    assert what_i_took(doc) == {"fen": doc["current_fen"], "text": "My pawn took your bishop on c4."}
    assert what_i_took(game(LOST)) is None                      # the offer says it
    assert what_i_took(game(LOST + ["Ne5", "Qd5"])) is None      # over
    assert what_i_took(game(LOST, taken_back={"moves": []}, status="completed")) is None


@pytest.mark.parametrize("extra", [
    {"pwc2": False}, {"game_mode": "play"}, {"status": "completed"}, {"practice_mode": True},
    {"opening_practice": {"key": "x"}}, {"evidence_mode": "checkpoint_unassisted"},
])
def test_not_in_any_other_game(extra):
    assert take_back_offer(game(LOST, **extra)) is None


class Sessions:
    def __init__(self, doc, moved_meanwhile=False):
        self.doc, self.moved = doc, moved_meanwhile

    async def find_one(self, where, *_a, **_k):
        return dict(self.doc) if where.get("user_id", "u") == self.doc["user_id"] else None

    async def update_one(self, where, change):
        self.where = where
        if self.moved or where["current_fen"] != self.doc["current_fen"]:
            return SimpleNamespace(modified_count=0)
        self.doc.update(change["$set"])
        return SimpleNamespace(modified_count=1)


def call(monkeypatch, sessions, user="u", fen=None):
    monkeypatch.setattr(play, "db", SimpleNamespace(coach_sessions=sessions))
    return asyncio.run(play.take_back_last_move(
        {"session_id": "s1", "fen": fen or sessions.doc["current_fen"]}, SimpleNamespace(user_id=user)))


def test_the_game_goes_back_one_move_and_remembers_it(monkeypatch):
    doc = game(LOST)
    before = doc["move_history"][4]["fen_before"]
    out = call(monkeypatch, Sessions(doc))
    assert out["current_fen"] == doc["current_fen"] == before
    assert [m["move"] for m in doc["move_history"]] == LOST[:4]
    assert [d["move_key"] for d in doc["coaching_decisions"]] == ["0:e2e4", "2:g1f3"]
    assert [e["move_index"] for e in doc["evaluations"]] == [0, 2]
    assert doc["last_coach_move"]["uci"] == "g8f6" and doc["action_revision"] == 4
    assert [m["move"] for m in doc["taken_back"]["moves"]] == ["Bc4", "dxc4"]
    assert doc["taken_back"]["decisions"][0]["move_quality"] == "blunder"
    assert take_back_offer(doc) is None


@pytest.mark.parametrize("kw, status", [
    ({"user": "someone else"}, 404), ({"fen": chess.STARTING_FEN}, 409)])
def test_refused(monkeypatch, kw, status):
    doc = game(LOST)
    with pytest.raises(HTTPException) as e:
        call(monkeypatch, Sessions(doc), **kw)
    assert e.value.status_code == status and len(doc["move_history"]) == 6


def test_refused_when_a_move_landed_meanwhile(monkeypatch):
    doc = game(LOST)
    with pytest.raises(HTTPException):
        call(monkeypatch, Sessions(doc, moved_meanwhile=True))
    assert len(doc["move_history"]) == 6


def took(fen, san, reply):
    board = chess.Board(fen)
    move = board.parse_san(san)
    board.push(move)
    return _what_took_it({"fen_before": fen, "uci": move.uci()},
                         {"uci": board.parse_san(reply).uci()})


@pytest.mark.parametrize("fen,san,reply", [
    # The student takes my queen straight back.
    ("4rrk1/pbp1bpp1/1pn4p/3q4/1P1p4/5N2/PBP1QPPP/RN2R1K1 w - - 3 14", "Bxd4", "Qxd4"),
    # The student takes my other queen instead.
    ("r3r1k1/p4pp1/1p5p/1Q6/2b5/7P/PPq2PP1/2R2RK1 b - - 1 20", "Qxc1", "Rxc1"),
    # A check wins my queen.
    ("r2q1rk1/pp3ppp/2nbp3/8/3PB3/8/PP3PPP/R1BQ1RK1 b - - 0 13", "Nxd4", "Qxd4"),
    # The bishop was lost whatever the student played.
    ("6R1/b3k2R/8/3B1p2/p1P5/P5P1/1r3PK1/8 b - - 3 37", "Kf6", "Rxa7"),
    # The new queen was only ever a pawn.
    ("1r4k1/P7/8/8/8/8/8/7K w - - 0 1", "a8=Q", "Rxa8+"),
])
def test_a_piece_that_is_not_really_lost_by_this_move(fen, san, reply):
    assert took(fen, san, reply) is None


def test_taking_with_another_piece_can_still_win_it():
    assert took("4rrk1/pbp1bpp1/1pn4p/3q4/1P1p4/5N2/PBP1QPPP/RN2R1K1 w - - 3 14",
                "Bxd4", "Nxd4") == "My knight took your bishop on d4."
