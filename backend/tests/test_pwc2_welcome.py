"""What the coach says before a game on the second Play with Coach page."""
import asyncio
import os
import sys
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import chess
import pytest
from fastapi import HTTPException

from routes import coach_play as route
from services import pwc2_welcome as welcome
from services.unified_pwc_coaching_2 import UNIFIED_DECISION_SOURCE

NOW = datetime(2026, 12, 10, tzinfo=timezone.utc)
RULE = " Before each move today, check what it leaves behind."
AGAIN = " Ready for another game?"


def _game(fen=None, played=None, reply=None, result="loss", quality="blunder",
          before=0.0, days=1, **more):
    start = chess.STARTING_FEN
    moves = [{"by": "player", "move": "e4", "uci": "e2e4", "fen_before": start},
             {"by": "coach", "move": "e5", "uci": "e7e5", "fen_before": start}]
    decisions = []
    if fen:
        board = chess.Board(fen)
        mine = board.parse_san(played)
        moves.append({"by": "player", "move": played, "uci": mine.uci(), "fen_before": fen})
        board.push(mine)
        theirs = board.parse_san(reply)
        moves.append({"by": "coach", "move": reply, "uci": theirs.uci(), "fen_before": board.fen()})
        decisions.append({
            "source": UNIFIED_DECISION_SOURCE, "layer": "advisory", "caption_verified": True,
            "text": "x", "move_key": f"2:{mine.uci()}", "move_index": 2, "move_quality": quality,
            "cp_loss": 400, "eval_before": before, "outcome": "continued"})
    return {"game_mode": "coach", "result": result, "move_history": moves,
            "coaching_decisions": decisions,
            "created_at": (NOW - timedelta(days=days)).isoformat(), **more}


def _words(*args, **kwargs):
    return welcome.welcome_words(_game(*args, **kwargs), NOW)


# A pawn steps off the long diagonal and my bishop sees the rook behind it.
OPENS = ("6k1/1b6/8/8/8/8/6PP/3K3R w - - 0 1", "g4", "Bxh1")
# A rook stops guarding the knight in front of it.
LEAVES = ("6k1/8/1b6/8/3N4/8/6PP/3R3K w - - 0 1", "Re1", "Bxd4")


def test_a_line_that_was_opened_comes_with_the_rule():
    fen, played, reply = OPENS
    assert _words(fen, played, reply) == "Last time, g4 let me take your rook." + RULE


def test_a_piece_left_unguarded_comes_with_the_rule():
    fen, played, reply = LEAVES
    assert _words(fen, played, reply) == "Last time, Re1 let me take your knight." + RULE


def test_a_piece_put_where_it_could_be_taken_left_nothing_behind():
    fen = "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2"
    assert _words(fen, "Ba6", "bxa6") == "Last time, Ba6 let me take your bishop." + AGAIN


def test_a_piece_already_in_danger_was_left_there():
    fen = "6k1/8/1b6/8/3N4/8/6PP/4R2K w - - 0 1"
    assert _words(fen, "h3", "Bxd4") == (
        "Last time, h3 left your knight where I could take it." + AGAIN)


@pytest.mark.parametrize("change", [
    {"quality": "inaccuracy"},      # not a real mistake
    {"before": -6.0},               # already lost by then
    {"days": 45},                   # too long ago to call it last time
    {"result": "draw"},
    {"game_mode": "play"},          # the coach was asked to stay quiet
])
def test_nothing_is_said_when_it_would_not_be_fair(change):
    mode = change.pop("game_mode", "coach")
    game = {**_game(*OPENS, **change), "game_mode": mode}
    assert welcome.welcome_words(game, NOW) is None


def test_a_mistake_the_coach_was_silent_about_still_counts():
    game = _game(*OPENS)
    game["coaching_decisions"][0].update(text=None, layer="silent", caption_verified=False)
    assert welcome.welcome_words(game, NOW) == "Last time, g4 let me take your rook." + RULE


def test_a_move_they_took_back_is_not_one_they_played():
    game = _game(*OPENS)
    game["coaching_decisions"][0].update(outcome="revised")
    assert welcome.welcome_words(game, NOW) is None


def test_nothing_is_said_when_the_coach_did_not_take_it():
    assert _words(OPENS[0], OPENS[1], "Kf8") is None


def test_a_guarded_rook_for_a_bishop_is_a_swap():
    assert _words("6k1/1b6/8/8/8/8/6PP/6KR w - - 0 1", "g4", "Bxh1") is None


def test_an_even_trade_is_not_a_lost_piece():
    assert _words("3qk3/8/8/3n4/8/8/8/3QK3 w - - 0 1", "Qxd5", "Qxd5") is not None
    assert _words("3rk3/8/8/3r4/8/8/8/3RK3 w - - 0 1", "Rxd5", "Rxd5") is None


def test_winning_and_never_having_played():
    assert _words(result="win") == "You beat me last time. I’d like another go."
    assert _words(result="win", days=45) is None
    assert welcome.welcome_words(None, NOW) is None
    practice = _game(result="win")
    practice["move_history"][0]["fen_before"] = OPENS[0]
    assert welcome.welcome_words(practice, NOW) is None


def test_a_broken_game_is_silence_not_an_error():
    game = _game(*OPENS)
    game["move_history"][3]["uci"] = "zz"
    assert welcome.welcome_words(game, NOW) is None
    assert welcome.welcome_words({"game_mode": "coach", "result": "win"}, NOW) is None


class _Sessions:
    def __init__(self, games):
        self.games, self.query = games, None

    def find(self, query, _fields):
        self.query = query
        return self

    def sort(self, *_):
        return self

    limit = sort

    async def to_list(self, _n):
        return self.games


def _ask(monkeypatch, email, games):
    sessions = _Sessions(games)
    monkeypatch.setattr(route, "db", type("db", (), {"coach_sessions": sessions}))
    user = type("User", (), {"user_id": "u", "email": email})()
    return asyncio.run(route.get_coach_welcome(user=user)), sessions


def test_only_the_second_page_may_ask(monkeypatch):
    monkeypatch.setenv("PAGE_TWO_EMAILS", "me@example.com")
    out, sessions = _ask(monkeypatch, "me@example.com", [])
    assert out == {"words": None}
    assert sessions.query["user_id"] == "u"
    with pytest.raises(HTTPException) as refused:
        _ask(monkeypatch, "somebody@example.com", [])
    assert refused.value.status_code == 404


def test_a_lost_position_is_judged_from_the_students_side():
    fen, played, reply = LEAVES
    # Scores are saved from White's side: this one says Black is far behind.
    assert _words(fen, played, reply, before=9.0)
    assert _words(fen, played, reply, before=9.0, user_color="black") is None
    assert "user_color" in welcome.GAME_FIELDS
