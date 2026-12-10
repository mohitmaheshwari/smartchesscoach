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


# ── why their move was not the best one ────────────────────────────────────

def _lesson(fen, played, better, line=None, row=None, **more):
    chapter = {"play": [{"move": better}]}
    sp.add_own_game_speech(chapter, {
        "fen": fen, "better_san": better, "played_san": played, "kind": "one_game",
        "moment": {"type": "develop"}, "line_san": line or [], **more,
    }, datetime(2026, 12, 9, 6, tzinfo=timezone.utc), NOW, row=row)
    last = chapter["play"][-1]
    start = chapter["speak_start"].split(" here. ", 1)[1]
    return start.replace("Let’s find something better.", "").strip(), last["speak"].split("move. ", 1)[-1]


SCOTCH = "r1bqkbnr/pppp1ppp/2n5/8/3pP3/5N2/PPP2PPP/RNBQKB1R w KQkq - 0 4"


def test_the_same_piece_twice_while_others_wait():
    assert _lesson(SCOTCH, "Ng5", "Bc4") == (
        "That knight had moved before, and other pieces were still waiting to come out.",
        "It brings out your bishop, so you can castle next.")


def test_the_king_in_the_middle():
    fen = "r2qk2r/pp1nbppp/3p1n2/1NpP2B1/2B3b1/5N2/PPP2PPP/R2QR1K1 b kq - 9 11"
    assert _lesson(fen, "Qb6", "O-O") == ("Your king was still in the middle.", "Now your king is safe.")


def test_the_queen_out_first():
    fen = "rnbqkbnr/pp2pppp/8/3P4/8/8/PP1P1PPP/RNBQKBNR b KQkq - 0 4"
    assert _lesson(fen, "Qd6", "Nf6") == (
        "Your queen came out before your other pieces were ready.",
        "It brings out your knight, and it attacks the pawn on d5.")


def test_a_pawn_already_under_attack():
    fen = "rnbqkb1r/pppp1ppp/5n2/4p3/2B1P3/8/PPPP1PPP/RNBQK1NR w KQkq - 2 3"
    start, yes = _lesson(fen, "g4", "d3")
    assert start == "Your pawn on e4 was already under attack."
    assert yes == "It saves your pawn."


def test_two_pieces_at_once():
    fen = "r1bqkb1r/pppp1ppp/2n2n2/1B2p3/4P3/5Q2/PPPP1PPP/RNB1K1NR b KQkq - 5 4"
    row = {"move": "a6", "best_move": "Nd4", "pv_after_played": ["Bxc6", "bxc6"],
           "pv_after_best": ["Qd3", "c6", "Ba4"]}
    start, yes = _lesson(fen, "a6", "Nd4", row=row)
    assert start == "You had a chance to attack two pieces at once."
    assert yes == "It attacks the queen on f3 and the bishop on b5 at once."


def test_a_free_pawn_passed_by():
    line = "e4 e5 Nc3 c6 d4 Bb4".split()
    fen = "rnbqk1nr/pp1p1ppp/2p5/4p3/1b1PP3/2N5/PPP2PPP/R1BQKBNR w KQkq - 1 4"
    assert _lesson(fen, "Ne2", "dxe5", line) == (
        "There was a pawn you could take for free.", "It takes a pawn for free.")


def test_nothing_is_made_up_when_the_board_shows_no_reason():
    fen = "r1bq1rk1/pppp1ppp/2n2n2/2b1p3/2BPP3/2P2N2/PP3PPP/RNBQ1RK1 b - - 0 6"
    assert _lesson(fen, "exd4", "Bb6") == ("", "Now your bishop is safe.")


def test_the_reason_never_gives_the_move_away():
    for fen, played, better in ((SCOTCH, "Ng5", "Bc4"),
                                ("rnbqkb1r/pppp1ppp/5n2/4P3/2Bp4/8/PPP2PPP/RNBQK1NR b KQkq - 0 4", "Bb4+", "d5")):
        assert better not in _lesson(fen, played, better)[0]
