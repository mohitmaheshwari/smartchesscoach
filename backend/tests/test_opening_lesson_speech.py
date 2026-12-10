"""What the coach says in an opening lesson (services/opening_lesson_speech.py)."""
import re
from datetime import datetime, timezone

import chess

from services import opening_lesson_speech as sp
from services.opening_lesson_plan import build_lesson_plan

NOW = datetime(2026, 12, 10, 12, tzinfo=timezone.utc)      # a Thursday


def _lines():
    return [(key, i, step) for key, lesson in sp._written().items()
            for i, step in enumerate(lesson["steps"])]


def test_every_written_line_is_a_legal_game():
    for key, lesson in sp._written().items():
        board = chess.Board()
        for step in lesson["steps"]:
            board.push_san(step["move"])


def test_the_coach_speaks_in_sentences():
    for key, i, step in _lines():
        for text in filter(None, (step["speak"], step.get("question"))):
            assert text[-1] in ".?!", (key, text)
            assert not re.search(r"[—–]", text), (key, text)
            assert step["move"].rstrip("+") not in text.split(), (key, text)


async def _plan(key):
    return await build_lesson_plan(None, "", key, speak=True)


def test_the_written_lines_still_match_the_lessons():
    import asyncio
    for key in sp._written():
        plan = asyncio.run(_plan(key))
        chapter = next(c for c in plan["chapters"] if c["key"] == "main_line")
        assert chapter["speak_end"], f"{key}: the lesson's moves changed"
        assert all(step["speak"] for step in chapter["play"]), key


def test_every_lesson_asks_and_only_on_the_students_move():
    import asyncio
    for key in sp._written():
        plan = asyncio.run(_plan(key))
        play = next(c for c in plan["chapters"] if c["key"] == "main_line")["play"]
        asked = [i for i, step in enumerate(play) if step.get("ask")]
        assert asked, key
        assert {i % 2 for i in asked} == {0 if plan["player_color"] == "white" else 1}, key
        assert all(play[i]["question"] for i in asked), key


def test_todays_lesson_asks_nothing_new():
    import asyncio
    plan = asyncio.run(build_lesson_plan(None, "", "sicilian_najdorf"))
    play = next(c for c in plan["chapters"] if c["key"] == "main_line")["play"]
    assert not any(step.get("ask") for step in play)


def test_a_note_becomes_a_sentence():
    assert sp.spoken("Nf3 — develops, attacks e5.") == "Develops, attacks e5."
    assert sp.spoken("d5. You challenge the middle.") == "You challenge the middle."
    assert sp.spoken("Take the center.") == "Take the center."


def test_when_it_was():
    def on(day, month=12):
        return sp.when_words(datetime(2026, month, day, 6, tzinfo=timezone.utc), NOW)
    assert on(10) == "Today"
    assert on(9) == "Yesterday"
    assert on(8) == "On Tuesday"
    assert on(1) == "Last Tuesday"
    assert on(10, 11) == "A few weeks ago"
    assert sp.when_words(None) == "In one of your games"


def test_a_lesson_from_their_own_game_says_so_first():
    board = chess.Board()
    for san in "e4 e5 Nf3 Nc6 Bc4 Nf6".split():
        board.push_san(san)
    chapter = {"play": [{"move": "x"}, {"move": "d3", "ask": "?"}]}
    sp.add_own_game_speech(
        chapter,
        {"fen": board.fen(), "played_san": "h3", "better_san": "d3", "reply_san": "Nxe4",
         "kind": "early_decision", "games": 3, "line_san": "e4 e5 Nf3 Nc6 Bc4 Nf6".split()},
        datetime(2026, 12, 1, 6, tzinfo=timezone.utc), NOW)
    assert chapter["speak_start"].startswith(
        "Last Tuesday, in one of your games, you pushed your pawn to h3 here. It wasn’t the first time.")
    assert "d3" not in chapter["speak_start"]
    assert chapter["play"][-1]["question"] == "What would you play this time?"
    assert chapter["play"][-1]["speak"].startswith("Yes, that’s the move.")


def test_a_trade_under_attack_says_why():
    """"It takes a knight" alone does not say the bishop was about to be lost."""
    fen = "rnbqkb1r/pp3pp1/2p2n1p/3p2B1/3P4/2N2N2/PP2PPPP/R2QKB1R w KQkq - 0 7"
    chapter = {"play": [{"move": "Bxf6"}]}
    sp.add_own_game_speech(chapter, {
        "fen": fen, "better_san": "Bxf6", "played_san": "a3", "kind": "one_game",
        "moment": {"type": "material"},
    }, datetime(2026, 12, 9, 6, tzinfo=timezone.utc), NOW)
    said = chapter["play"][-1]["speak"]
    assert said == "Yes, that’s the move. Their pawn was attacking your bishop. So you swap it for their knight and lose nothing."


def test_a_game_that_starts_at_move_one_is_offered_as_a_game():
    from services import opening_practice_play as op
    assert op._ask({"fen": chess.STARTING_FEN, "user_color": "white"}) == "Let’s play it. I’m Black."
