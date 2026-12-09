"""Practising an opening on the Play With Coach board (T1 section 7)."""
import asyncio
import os
import random
import sys
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import chess
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import opening_coach as oc  # noqa: E402
from services import opening_practice_play as op  # noqa: E402


def fen_after(*sans):
    board = chess.Board()
    for san in sans:
        board.push_san(san)
    return board.fen()


# Bishop's Opening, White: a lesson in the library, student to move.
LESSON = "bishops-opening"
START = fen_after("e4", "e5")


class Sessions:
    """Just enough of the collection to see what was written."""

    def __init__(self, doc):
        self.doc = doc

    async def update_one(self, query, update):
        practice = self.doc["opening_practice"]
        unique = query.get("opening_practice.grades.uci")
        if unique and unique["$ne"] in [g["uci"] for g in practice.get("grades") or []]:
            return SimpleNamespace(modified_count=0)
        for key, value in (update.get("$set") or {}).items():
            practice[key.split(".", 1)[1]] = value
        for key, value in (update.get("$push") or {}).items():
            practice.setdefault(key.split(".", 1)[1], []).append(value)
        return SimpleNamespace(modified_count=1)


def game(fen, *moves, **practice):
    board, history = chess.Board(fen), []
    for i, san in enumerate(moves):
        before, move = board.fen(), board.parse_san(san)
        board.push(move)
        history.append({"by": "coach" if i % 2 else "player", "move": san, "uci": move.uci(),
                        "fen_before": before, "fen_after": board.fen()})
    doc = {"session_id": "s", "user_id": "u", "move_history": history, "coaching_decisions": [],
           "opening_practice": {"fen": fen, "user_color": "white", "lesson_key": LESSON,
                                "ready": True, "replies": [], **practice}}
    return doc, SimpleNamespace(coach_sessions=Sessions(doc))


OBJECTIVE = {"key": "opening:white:x", "kind": "early_decision", "title": "t", "player_color": "white",
             "fen": START, "played_san": "Qh5", "better_san": "Nf3", "lesson_key": LESSON}


@pytest.fixture
def evidence(monkeypatch):
    seen = []

    async def record(db, user_id, opening_key, snap, event, now=None):
        seen.append((opening_key, event))
        return True

    async def not_shown(*a, **k):
        return False

    monkeypatch.setattr("services.opening_learning.record_objective_evidence", record)
    monkeypatch.setattr("services.opening_learning.answer_was_just_shown", not_shown)
    return seen


def engine_says(monkeypatch, loss):
    async def verdict(board, move):
        return None if loss is None else {"cp_loss": loss}
    monkeypatch.setattr("services.opening_practice_evidence.evaluate_practice_alternative", verdict)


def card(doc, db, **k):
    return asyncio.run(op.card(db, doc, **k))


# ── the link ────────────────────────────────────────────────────────────────

def test_the_coach_links_the_position_and_the_decision():
    links = oc._practice_links(
        START, "Nf3", "white",
        f"/openings/{LESSON}?player_color=white&objective=opening%3Awhite%3Ax&practice=1")
    got = links["play_with_coach"]
    q = {k: v[0] for k, v in parse_qs(urlparse(got["href"]).query).items()}
    assert got["available"] is True and got["reason"] is None
    assert urlparse(got["href"]).path == "/play-with-coach"
    assert q == {"mode": "practice", "opening_fen": START, "color": "white",
                 "lesson": LESSON, "objective": "opening:white:x"}


def test_no_position_means_no_link():
    for fen in (None, "", "not a position"):
        got = op.play_link(fen, "white", "/openings")
        assert got == {"available": False, "reason": "no position", "href": None}


def test_the_board_opens_with_the_student_to_move():
    """The lesson preview stops with White to move; a Black student would
    otherwise open the board on the coach's move."""
    preview = oc._lesson_preview_fen("alekhine-defense")
    got = op.play_link(preview, "black", "/openings/alekhine-defense?player_color=black")
    fen = parse_qs(urlparse(got["href"]).query)["opening_fen"][0]
    assert chess.Board(fen).turn == chess.BLACK


def test_a_review_link_is_not_mistaken_for_a_lesson():
    q = parse_qs(urlparse(op.play_link(START, "white", "/game/abc")["href"]).query)
    assert "lesson" not in q and "objective" not in q


# ── starting ────────────────────────────────────────────────────────────────

def test_an_ordinary_game_keeps_nothing():
    assert op.session_fields(None, START, "white") is None
    assert op.session_fields({"lesson": LESSON}, None, "white") is None


def test_an_unknown_lesson_is_dropped():
    got = op.session_fields({"lesson": "no-such", "objective": "k"}, START, "white")
    assert got["lesson_key"] is None and got["objective_key"] == "k"


# ── the opponent ────────────────────────────────────────────────────────────

def reply(practice, fen, n=0, seed=1):
    return op.realistic_reply(practice, fen, n, random.Random(seed))


def test_the_opponent_plays_what_the_students_opponents_played():
    pgn = "1. e4 e5 2. Nf3 f6 3. Nxe5 1-0"
    rows = op.replies_in_games([pgn, pgn, None, "junk"], START, "white")
    after = fen_after("e4", "e5", "Nf3")
    assert op.known_replies({"replies": rows}, after) == {"f7f6": 2}
    got = {reply({"replies": rows}, after, seed=s) for s in range(12)}
    assert "f6" in got


def test_replies_vary_and_are_always_legal():
    after = fen_after("e4", "e5", "Bc4")
    practice = {"lesson_key": LESSON, "replies": []}
    board = chess.Board(after)
    got = {reply(practice, after, seed=s) for s in range(40)} - {None}
    assert len(got) >= 2, "one answer every time is the book line, not practice"
    for san in got:
        board.parse_san(san)


def test_a_stale_reply_that_is_not_legal_here_is_never_played():
    after = fen_after("e4", "e5", "Nf3")
    rows = [{"pos": " ".join(after.split()[:4]), "uci": "e2e4", "n": 9}]
    assert op.known_replies({"replies": rows}, after) == {}


def test_the_ordinary_opponent_takes_over():
    after = fen_after("e4", "e5", "Bc4")
    assert reply({"lesson_key": LESSON}, after, n=op.GUIDED_REPLIES) is None
    assert reply(None, after) is None


def test_a_game_from_a_set_up_position_is_not_read():
    pgn = f'[FEN "{START}"]\n[SetUp "1"]\n\n2. Nf3 f6 *'
    assert op.replies_in_games([pgn], START, "white") == []


def test_the_scripted_first_moves_are_off_in_a_practice(monkeypatch):
    from coach_play.coach_opponent import PedagogicalOpponent
    opponent = PedagogicalOpponent(user_rating=1000, move_history=["e4"], user_color="white")
    monkeypatch.setattr(opponent, "_get_opening_guided_move",
                        lambda fen: pytest.fail("scripted reply in a practice"))
    opponent.opening_practice = {"fen": START, "lesson_key": LESSON, "replies": [
        {"pos": " ".join(fen_after("e4", "e5", "Bc4").split()[:4]), "uci": "f8c5", "n": 500}]}
    assert asyncio.run(opponent.get_move(fen_after("e4", "e5", "Bc4"))) is not None


# ── the words ───────────────────────────────────────────────────────────────

def test_the_question_never_gives_the_move_away():
    doc, db = game(START, objective=OBJECTIVE, hint="Bring out a piece, not the queen")
    got = card(doc, db)
    assert got["ask"] == op.ASK_OWN and got["can_hint"] and got["hint"] is None
    assert "Nf3" not in str(got) and not any(c.isdigit() for c in str(got["ask"]))


def test_finding_it_alone_counts_as_alone(evidence):
    doc, db = game(START, "Nf3", objective=OBJECTIVE)
    assert card(doc, db)["verdict"]["kind"] == "found"
    card(doc, db)
    assert evidence == [("bishops_opening", "independent")], "one move, one note"


def test_finding_it_after_a_hint_counts_as_helped(evidence):
    doc, db = game(START, objective=OBJECTIVE, hint="Think")
    assert card(doc, db, want_hint=True)["hint"] == "Think"
    doc["move_history"] = game(START, "Nf3")[0]["move_history"]
    card(doc, db)
    assert evidence == [("bishops_opening", "assisted")]


def test_finding_it_after_the_coach_held_a_move_back_counts_as_helped(evidence):
    doc, db = game(START, "Nf3", objective=OBJECTIVE)
    doc["coaching_decisions"] = [{"layer": "critical_interrupt", "move_index": 0}]
    card(doc, db)
    assert evidence == [("bishops_opening", "assisted")]


def test_a_move_the_engine_rates_as_good_is_not_called_wrong(evidence, monkeypatch):
    engine_says(monkeypatch, 5)
    doc, db = game(START, "Nc3", objective=OBJECTIVE)
    assert card(doc, db)["verdict"]["kind"] == "sound"
    assert evidence == [("bishops_opening", "independent")]


def test_a_miss_then_a_better_try_is_a_miss_then_help(evidence, monkeypatch):
    engine_says(monkeypatch, 200)
    doc, db = game(START, "Qh5", objective=OBJECTIVE)
    got = card(doc, db)["verdict"]
    assert got["kind"] == "missed" and "Nf3" in got["text"]
    doc["move_history"] = game(START, "Nf3")[0]["move_history"]
    assert card(doc, db)["verdict"]["kind"] == "found"
    assert [e for _, e in evidence] == ["missed", "assisted"]


def test_when_the_engine_is_silent_so_is_the_coach(evidence, monkeypatch):
    engine_says(monkeypatch, None)
    doc, db = game(START, "Nc3", objective=OBJECTIVE)
    assert card(doc, db)["verdict"] is None and evidence == []


def test_without_a_decision_to_make_nothing_is_marked(evidence):
    doc, db = game(START, "Bc4")
    got = card(doc, db)
    assert got["verdict"] is None and evidence == []


def test_the_opponents_answer_is_explained_in_the_lessons_words():
    doc, _ = game(START, "Bc4", "Nc6")
    assert op.position_note(doc, doc["opening_practice"]).startswith("They defend the pawn")


def test_the_lessons_words_may_name_a_square_but_never_a_figure():
    assert op._clean("They attack your pawn on e4.") == "They attack your pawn on e4."
    assert op._clean("They win 0.8 here.") is None
    assert op._clean("Our games: 14 of 20.") is None
    assert op._clean("They prop up e5. Nine of our players lost here.") == "They prop up e5."


def test_the_coach_says_one_thing_at_a_time(evidence, monkeypatch):
    engine_says(monkeypatch, 200)
    doc, db = game(START, "Qh5", "a6", objective=OBJECTIVE)
    got = card(doc, db)
    assert got["verdict"] and got["note"] is None


def test_the_lessons_words_stay_on_the_lessons_side():
    doc, _ = game(START, "Bc4", "Nc6", user_color="black")
    assert op.position_note(doc, doc["opening_practice"]) is None


def test_an_answer_met_before_is_named_as_such():
    after = fen_after("e4", "e5", "Bc4")
    doc, _ = game(START, "Bc4", "a6", replies=[
        {"pos": " ".join(after.split()[:4]), "uci": "a7a6", "n": 1}])
    note = op.position_note(doc, doc["opening_practice"])
    assert note.startswith("You have met this reply in your own games.") and "past the lesson" in note


def test_a_capture_comes_before_any_lesson():
    doc, _ = game(START, "d4", "exd4", "Nf3", "a6")
    doc["move_history"] = doc["move_history"][:2]
    note = op.position_note(doc, doc["opening_practice"])
    assert note == "exd4 takes your pawn on d4. You can take back with your queen."
    # Once the student has answered it, it is old news.
    doc, _ = game(START, "d4", "exd4", "Nf3")
    assert op.position_note(doc, doc["opening_practice"]) is None


def test_a_threat_is_not_lost_behind_the_opening_card():
    fen = fen_after("e4", "e5", "Nf3", "Nc6", "d4", "exd4")
    doc, _ = game(fen, "Nxd4", "Bc5", lesson_key="scotch-game")
    assert "Bc5 attacks your knight on d4." in op.position_note(doc, doc["opening_practice"])


def test_the_miss_says_what_the_better_move_does_and_what_yours_allows():
    # Scotch Game: Black has just taken on d4.
    fen = fen_after("e4", "e5", "Nf3", "Nc6", "d4", "exd4")
    assert op._why_better(fen, "h3", "Nxd4", []) == ("It takes a pawn.", None)
    # A queen left where a pawn can take it.
    fen = fen_after("e4", "e5")
    said = op._why_better(fen, "Qg4", "Nf3", ["Nf6"])
    assert said == ("It brings out your knight.",
                    "After Qg4 comes Nf6, and the knight on f6 hits your queen.")


def test_the_better_move_is_not_just_said_twice():
    fen = fen_after("e4", "e5", "Nf3", "Nc6", "Bc4", "Bc5", "Nc3", "Nf6", "d3", "d6")
    assert "puts your" not in (op._why_better(fen, "a3", "Nd5", [])[0] or "")


def test_leaving_the_lesson_is_said_once():
    doc, _ = game(START, "Bc4", "a6", "Nf3", "h6")
    assert op.position_note(doc, doc["opening_practice"]) is None


def test_an_ordinary_game_has_no_card():
    assert asyncio.run(op.card(None, {"session_id": "s", "user_id": "u"})) is None
