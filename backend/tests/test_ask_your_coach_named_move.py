"""A move he names from his own games is opened in Game Review, or he is
asked which game it was. Never a bare "I don't know that yet".

Loop check, 17 Dec (F10): all 22 cohort questions like "Why did I lose the
game where I played Rd2 on move 26?" got "I don't know that yet", even about
the move the coach had just named as the one that decided his last game.
Coordinator's decision: one match links the move, several or none ask which
game and link his games list. The chat itself still does not judge the move.
"""
import asyncio
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("OPENAI_API_KEY", "")

from services import coach_chat as cc  # noqa: E402
from services.student_evidence import his_moves_named  # noqa: E402

# g1 (he is White): 3.Bb5 is his. g2 (White): 2.Nf3 again. g3 (he is Black).
G1 = {"game_id": "g1", "user_color": "white", "platform": "chess.com",
      "pgn": "1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 *"}
G2 = {"game_id": "g2", "user_color": "white", "platform": "chess.com",
      "pgn": "1. d4 d5 2. Nf3 Nf6 3. c4 e6 *"}
G3 = {"game_id": "g3", "user_color": "black", "platform": "lichess",
      "pgn": "1. e4 c5 2. Nf3 d6 3. d4 cxd4 *"}
GAMES = [G1, G2, G3]


@pytest.mark.parametrize("question,named", [
    ("Was Rh3 on move 36 a mistake?", (["Rh3"], 36)),
    ("Why did I lose the game where I played Bxe7 on move 9?", (["Bxe7"], 9)),
    ("Was d4 on move 6 a mistake?", (["d4"], 6)),
    ("Was O-O on move 9 a mistake?", (["O-O"], 9)),
    ("Why was Nd3+ bad?", (["Nd3"], None)),
    ("I played e4 and lost quickly, why?", (["e4"], None)),
    ("Is the d4 pawn weak in the Caro Kann?", ([], None)),          # a square, not a move
    ("Why do I keep losing?", ([], None)),
    ("Do you remember what I told you about my move d4?", ([], None)),  # coach memory
])
def test_what_counts_as_naming_one_of_his_moves(question, named):
    assert cc.named_own_move(question) == named


def test_only_his_own_moves_are_matched():
    assert his_moves_named(GAMES, ["Bb5"]) == [{"game_id": "g1", "move": 3}]
    assert his_moves_named(GAMES, ["Nf3"]) == [{"game_id": "g1", "move": 2},
                                               {"game_id": "g2", "move": 2}]
    assert his_moves_named(GAMES, ["Nc6"]) == []            # his opponent's move in g1
    assert his_moves_named(GAMES, ["cxd4"]) == [{"game_id": "g3", "move": 3}]
    assert his_moves_named(GAMES, ["Nf3"], 3) == []         # the number has to match too


def test_one_match_gives_the_link():
    out = cc.own_move_reply(his_moves_named(GAMES, ["Bb5"], 3))
    assert out == {"text": cc.OWN_MOVE_FOUND, "link": "/game/g1?move=3", "link_label": None}


def test_two_matches_give_the_question():
    out = cc.own_move_reply(his_moves_named(GAMES, ["Nf3"]))
    assert out["text"] == "Which game was it?" and out["link"] == "/games"
    assert out["link_label"] == "Your games"


def test_no_match_gives_the_question():
    out = cc.own_move_reply(his_moves_named(GAMES, ["Qh5"]))
    assert out["text"] == "Which game was it?" and out["link"] == "/games"


# ------------------------------------------------ through answer_student
class _Cursor:
    def __init__(self, docs):
        self.docs = docs

    def sort(self, *a, **k):
        return self

    def limit(self, *a, **k):
        return self

    async def to_list(self, *a, **k):
        return list(self.docs)


class _Games:
    def __init__(self, docs):
        self.docs = docs

    def find(self, query, projection=None):
        return _Cursor([{**d, "is_analyzed": True} for d in self.docs
                        if d.get("user_id", "u1") == query.get("user_id")])


class _DB:
    def __init__(self, docs):
        self.games = _Games(docs)


async def _never(*a, **k):
    raise AssertionError("the model is not asked about a move it cannot see")


def _ask(question, db):
    return asyncio.run(cc.answer_student(db, user_id="u1", question=question,
                                         llm=_never, student=cc.StudentContext()))


def test_the_chat_opens_his_move_and_never_says_it_does_not_know():
    out = _ask("Why did I lose the game where I played Bb5 on move 3?", _DB(GAMES))
    assert out["source"] == "own_move" and out["link"] == "/game/g1?move=3"
    assert out["text"] == cc.OWN_MOVE_FOUND
    assert "don't know" not in out["text"].lower()


def test_the_chat_asks_which_game_when_it_cannot_tell():
    for question in ("Was Nf3 a mistake?", "Was Qh5 on move 4 a mistake?"):
        out = _ask(question, _DB(GAMES))
        assert out["source"] == "own_move", question
        assert out["text"] == "Which game was it?" and out["link"] == "/games"


def test_his_games_unavailable_still_asks_which_game():
    out = _ask("Was Bb5 on move 3 a mistake?", None)               # db missing
    assert out["text"] == "Which game was it?" and out["link"] == "/games"


def test_a_question_with_no_move_still_goes_to_the_coach():
    seen = {}

    async def llm(system, user, *, model, max_tokens):
        seen["asked"] = True
        return "Look at what your opponent can take before you move."

    out = asyncio.run(cc.answer_student(_DB(GAMES), user_id="u1", question="Why do I keep losing?",
                                        llm=llm, student=cc.StudentContext()))
    assert seen.get("asked") and out["source"] != "own_move"
