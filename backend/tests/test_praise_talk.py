"""The praise talk: a good move said back to the student, only when the board
says why and the engine agrees (services/praise_talk.py)."""
import asyncio

import pytest

from services import home_two_student as h2
from services import praise_talk as pt

# 18.Bxd8: the bishop takes a queen that could be won.
BXD8 = ("1rbq1rk1/p2p1pbp/2nQ2p1/1pP1P1B1/3P4/8/PP3PPP/R3K2R w KQ - 3 18", "g5d8")
# 7.Qe2: the pawn on g6 attacks the queen on h5, and the queen steps away to safety.
QE2 = ("r1bqk1nr/pppp1p1p/6p1/4P2Q/1bn5/8/PPPP1PPP/RNB1K2R w KQkq - 0 7", "h5e2")
# 3.Nxe5: takes a pawn the knight on c6 protects -- nothing could be won.
NXE5 = ("r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3", "f3e5")
# 1.d3: a quiet move with nothing attacked.
D3 = ("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1", "d2d3")


def test_why_is_read_off_the_board():
    assert pt.why_line("punished_opponent_blunder", *BXD8) == (
        "They left their queen on d8 where it could be won, and you took it with Bxd8.")
    assert pt.why_line("responded_to_threat", *QE2) == (
        "Their pawn on g6 was attacking your queen on h5, and Qe2 kept it safe.")


def test_no_why_on_the_board_means_no_praise_talk():
    assert pt.why_line("punished_opponent_blunder", *NXE5) is None
    assert pt.why_line("responded_to_threat", *D3) is None
    assert pt.why_line("found_best_in_critical", *BXD8) is None
    assert pt.why_line("punished_opponent_blunder", "not a fen", "g5d8") is None


class _Cursor:
    def __init__(self, rows):
        self.rows = rows

    def sort(self, *_a, **_k):
        return self

    async def to_list(self, length=None):
        return list(self.rows)[:length]


class _Obs:
    def __init__(self, rows):
        self.rows = rows

    def find(self, query, _proj=None):
        def keep(row):
            if row["game_id"] not in query["game_id"]["$in"]:
                return False
            return all(row.get(k) == v for k, v in query.items()
                       if k not in ("user_id", "game_id", "fen_before"))
        return _Cursor([r for r in self.rows if keep(r)])

    async def find_one(self, query, _proj=None):
        for r in self.rows:
            if r["game_id"] == query["game_id"] and r["ply"] == query["ply"] and all(
                    r.get(k) == v for k, v in query.items()
                    if k not in ("user_id", "game_id", "ply", "fen_before")):
                return r
        return None


class _Games:
    async def find_one(self, *_a, **_k):
        return {"game_id": "g1", "played_at_utc": "2026-12-07T10:00:00+00:00"}


class _Db:
    def __init__(self, rows):
        self.move_observations = _Obs(rows)
        self.games = _Games()


ROWS = [
    {"game_id": "g1", "ply": 35, "move_number": 18, "fen_before": BXD8[0], "move_uci": BXD8[1],
     "move_san": "Bxd8", "punished_opponent_blunder": True},
    {"game_id": "g1", "ply": 13, "move_number": 7, "fen_before": QE2[0], "move_uci": QE2[1],
     "move_san": "Qe2", "responded_to_threat": True},
]


@pytest.fixture
def engine_agrees(monkeypatch):
    from services import objective_practice as op

    async def yes(_db, _row):
        return True
    monkeypatch.setattr(op, "engine_agrees_it_was_good", yes)


def test_the_topic_being_worked_on_comes_first(engine_agrees):
    got = asyncio.run(pt.praise_moves(_Db(ROWS), "u1", ["g1"], objective_key="piece_safety"))
    assert [g["kind"] for g in got] == ["responded_to_threat", "punished_opponent_blunder"]
    got = asyncio.run(pt.praise_moves(_Db(ROWS), "u1", ["g1"], objective_key=None))
    assert got[0]["kind"] == "punished_opponent_blunder"
    first = got[0]
    assert first["ply"] == 35 and first["topic_key"] == "missed_tactic" and first["when"] == "7 December"


def test_only_moves_the_engine_agrees_with(monkeypatch):
    from services import objective_practice as op

    async def no(_db, _row):
        return False
    monkeypatch.setattr(op, "engine_agrees_it_was_good", no)
    assert asyncio.run(pt.praise_moves(_Db(ROWS), "u1", ["g1"])) == []


def test_only_the_new_games(engine_agrees):
    assert asyncio.run(pt.praise_moves(_Db(ROWS), "u1", ["g2"])) == []


def test_the_talk_and_its_reply(engine_agrees):
    one = asyncio.run(pt.good_move_at(_Db(ROWS), "u1", "g1", "35"))
    turns = pt.turns(one)
    assert turns[0]["lines"][0] == "I have just been through the game you played a while ago."  # no date (22 Dec)
    assert turns[1]["last_move"] == ["g5", "d8"]
    assert turns[2]["lines"] == [one["why"]]
    assert turns[3]["id"] == pt.ASK and [c["id"] for c in turns[3]["choices"]] == [
        "praise_quick", "praise_looked", "unsure"]
    reply = h2._reply(one, {"turn_id": pt.ASK, "choice": "praise_looked"})
    words = str(reply)
    assert "I had to look for it" in words and pt.HEARD["praise_looked"] in words
    # One rule, and the game it opens works on it.
    assert one["habit"] in words and "lesson=captures" in words
    assert h2._label("praise_quick", one) == "Yes, straight away"
    # Any other turn id gets nothing: the praise talk has one question.
    assert h2._reply(one, {"turn_id": h2.ASK, "choice": "missed"}) == []


def test_the_answer_endpoint_reads_the_good_move_again(engine_agrees):
    got = asyncio.run(h2.answer(_Db(ROWS), "u1", {"conversation_id": "mine:g1:35",
                                                   "turn_id": pt.ASK, "choice": "unsure"}))
    assert got["turns"] and got["turns"][0]["said"] == "I am not sure"
    # A move that no longer qualifies gets no reply rather than a made-up one.
    assert asyncio.run(h2.answer(_Db(ROWS), "u1", {"conversation_id": "mine:g1:99",
                                                    "turn_id": pt.ASK, "choice": "unsure"})) == {"turns": []}


def test_an_unanswered_praise_talk_carries_on(engine_agrees, monkeypatch):
    from services import coaching_relationship as cr
    from services import progress_two as p2

    async def nxt(*_a, **_k):
        return {"pick": "unfinished", "moment": {"game_id": "g1", "ply": 35},
                "topic": {"key": "missed_tactic"}}

    async def no_moments(*_a, **_k):
        return []

    async def no_objective(*_a, **_k):
        return None

    from services import coaching_objective
    monkeypatch.setattr(cr, "next_conversation", nxt)
    monkeypatch.setattr(p2, "read_moments", no_moments)
    monkeypatch.setattr(coaching_objective, "active_objective", no_objective)
    db = _Db(ROWS)
    db.reflection_sessions = None          # read fails, caught: no answers yet
    got = asyncio.run(h2.talk(db, "u1"))
    assert got["id"] == "mine:g1:35" and "Bxd8" in str(got["turns"])


def test_typed_words_are_read_on_the_board_not_thanked(engine_agrees):
    """The Qd4 bug (14 Dec) was on this talk too: any typed words got "Thank
    you. That tells me more than the move does." They are read now."""
    one = asyncio.run(pt.good_move_at(_Db(ROWS), "u1", "g1", "35"))
    took = h2._reply(one, {"turn_id": pt.ASK, "said": "I wanted to take their queen"})
    assert took[0]["read"] == "aim_take"
    assert "Yes. Bxd8 took their queen." in str(took)
    assert h2.HEARD_TYPED not in str(took)
    # Nothing to check: this talk's own question once more, then kept.
    vague = h2._reply(one, {"turn_id": pt.ASK, "said": "it just felt right"})
    assert [t["kind"] for t in vague] == ["student", "ask"]
    assert vague[-1]["id"] == pt.FOLLOW and vague[-1]["choices"] == pt.CHOICES
    kept = h2._reply(one, {"turn_id": pt.FOLLOW, "said": "hard to say"})
    assert h2.KEPT in str(kept) and one["habit"] in str(kept)
    tapped = h2._reply(one, {"turn_id": pt.FOLLOW, "choice": "praise_quick"})
    assert pt.HEARD["praise_quick"] in str(tapped)
