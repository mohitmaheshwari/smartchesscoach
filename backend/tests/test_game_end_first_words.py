"""The coach's first words after a live game: true, short, and no numbers.

Mohit asked for "some things from coach" on the end-of-game card. These words
are produced from the finished board and the local openings list only, so the
one thing to hold hard is that nothing here can be a judgement of how he
played -- that needs the engine, arrives later, and goes through the review.
"""
import re

import chess
import pytest

from services import game_end_first_words as words


# A real four-move mate, so the final position is a genuine checkmate.
SCHOLARS = "e2e4 e7e5 f1c4 b8c6 d1h5 g8f6 h5f7"


def say(**over):
    base = dict(
        status="mate", winner="white", our_color="white",
        initial_fen="startpos", moves=SCHOLARS,
    )
    base.update(over)
    return words.first_words(**base)


# ------------------------------------------------------------ what it says

def test_it_names_the_piece_that_gave_mate():
    said = say()
    assert "queen" in said["text"], said["text"]
    assert said["lines"][0] == "You finished it with the queen."


def test_losing_to_mate_is_said_plainly_and_without_blame():
    said = say(our_color="black")
    assert said["lines"][0] == "They mated you with the queen."
    for ugly in ("blunder", "terrible", "should have", "mistake", "careless"):
        assert ugly not in said["text"].lower()


def test_the_mating_piece_is_read_off_the_board_not_guessed():
    board = words.final_board("startpos", SCHOLARS)
    assert board.is_checkmate()
    assert words.mating_pieces(board) == ["queen"]


def test_a_double_check_mate_names_both_pieces():
    """Two checkers is a real thing on a board and must not read as one.

    This position is not hand-made: it came out of a search for a legal
    position that is mate with exactly two checkers, and the assertions below
    re-prove both facts rather than trusting the comment.
    """
    board = chess.Board("5R1k/R7/8/2K5/8/8/1B6/8 b - - 1 1")
    assert board.is_checkmate()
    assert len(board.checkers()) == 2
    assert sorted(words.mating_pieces(board)) == ["bishop", "rook"]


def test_a_position_that_is_not_mate_names_no_piece():
    """Check is not mate, and neither is a quiet position."""
    assert words.mating_pieces(chess.Board()) == []
    # Black king in check from the rook, but it can simply step away.
    assert words.mating_pieces(chess.Board("4k3/8/8/8/8/8/8/4R1K1 b - - 0 1")) == []


def test_resigning_and_running_out_of_time_each_get_their_own_words():
    assert say(status="resign")["lines"][0] == "They gave up."
    assert say(status="resign", our_color="black")["lines"][0] == "You gave that one up."
    assert say(status="outoftime")["lines"][0] == "Their clock ran out."
    assert say(status="outoftime", our_color="black")["lines"][0] == "Your clock ran out."


def test_a_draw_is_not_called_a_win_or_a_loss():
    assert say(status="draw", winner=None)["lines"][0] == "It ended level."
    assert say(status="stalemate", winner=None)["lines"][0] == "It ended in stalemate."


def test_it_names_the_opening():
    said = say()
    assert said["opening"], "a normal king's pawn game has a name"
    assert said["lines"][-1].startswith("That was the ")


def test_the_opening_name_is_cut_to_the_family():
    """Full Lichess names run long. The family is what a student can carry."""
    assert ":" not in (say()["opening"] or "")
    assert "," not in (say()["opening"] or "")


# ------------------------------------------------- when it says nothing

def test_a_game_called_off_gets_no_words():
    for status in ("aborted", "noStart", "created", "started", "", None):
        assert say(status=status) is None, status


def test_a_board_we_cannot_replay_gets_no_words():
    """Saying nothing beats saying something that is not true."""
    assert say(moves="e2e4 zzzz") is None
    assert words.final_board("not a fen", "") is None


def test_two_moves_is_not_a_game_to_talk_about():
    assert say(moves="e2e4") is None


# ------------------------------------------------------------- the rules

def test_no_digit_ever_reaches_the_player():
    """Mohit's standing rule: compute with numbers, never render them."""
    for status in ("mate", "resign", "outoftime", "draw", "stalemate"):
        for colour in ("white", "black"):
            said = say(status=status, our_color=colour,
                       winner=None if status in ("draw", "stalemate") else "white")
            if said is None:
                continue
            assert not re.search(r"\d", said["text"]), said["text"]
            assert "%" not in said["text"]


def test_it_stays_to_two_sentences():
    """The coach's first words, not a stats box."""
    for colour in ("white", "black"):
        said = say(our_color=colour)
        assert len(said["lines"]) <= 2, said["lines"]


def test_the_words_stay_simple():
    """Short sentences, common words. The opening's NAME is exempt: a name is
    a name, the same way a square or a move is."""
    said = say()
    outcome = said["lines"][0]
    assert len(outcome.split()) <= 12, outcome
    for word in re.findall(r"[A-Za-z]+", outcome):
        assert len(word) <= 10, word


def test_the_opponent_is_never_given_a_gender():
    """We do not know who they are."""
    for status in ("mate", "resign", "outoftime"):
        for colour in ("white", "black"):
            said = say(status=status, our_color=colour)
            low = f" {said['text'].lower()} "
            for gendered in (" he ", " she ", " him ", " her ", " his ", " hers "):
                assert gendered not in low, said["text"]


def test_it_never_judges_how_the_student_played():
    """Everything here is a fact of the board. A judgement needs the engine,
    and the engine's answer arrives later, through the review."""
    import inspect

    source = inspect.getsource(words)
    for engine_word in ("stockfish", "cp_loss", "centipawn", "evaluation", "best_move"):
        assert engine_word not in source.lower(), engine_word


def test_it_asks_nothing_of_the_network_or_the_database():
    import inspect

    source = inspect.getsource(words)
    for reach in ("httpx", "requests", "aiohttp", "db.", "motor", "await "):
        assert reach not in source, reach


# ------------------------------------------------- where the words are served

def test_the_words_ride_the_sealed_route_not_the_live_one():
    """/live/state is on the guard's allowlist, so it is reachable WHILE a game
    is live. /live/review is deliberately not. The coach's words must travel on
    the sealed one, so they cannot reach a player mid-game even if someone
    later wires them wrongly."""
    import os
    os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27017")
    os.environ.setdefault("DB_NAME", "test_database")
    from services import live_play_guard as guard

    assert "/api/coach/play/live/state" in guard.PLAY_ALLOWLIST
    assert "/api/coach/play/live/review/{lichess_game_id}" not in guard.PLAY_ALLOWLIST
    assert guard.is_blocked_during_live_game(
        "/api/coach/play/live/review/{lichess_game_id}"
    )

    import inspect
    from services import lichess_board_play as play
    # The live board payload must carry no coaching text of any kind.
    assert "first_words" not in inspect.getsource(play.LiveGame.as_payload)


def test_an_unfinished_or_missing_game_gets_no_words():
    import os
    os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27017")
    os.environ.setdefault("DB_NAME", "test_database")
    import importlib
    from services import lichess_board_play as play

    route = importlib.import_module("routes.live_play")
    play._GAMES.clear()
    try:
        # Nothing in memory at all: after a restart, or after New game.
        assert route._first_words("u", "abc123") is None

        # A game that is still being played says nothing, whatever asks.
        live = play.LiveGame(user_id="u", game_id="abc123", color="white",
                             moves="e2e4 e7e5", status="started")
        play._GAMES["u"] = live
        assert route._first_words("u", "abc123") is None

        # A finished game, but somebody asking about a different one.
        live.status = "mate"
        live.winner = "white"
        assert route._first_words("u", "someotherid") is None
    finally:
        play._GAMES.clear()


def test_a_finished_game_in_memory_gets_its_words():
    import os
    os.environ.setdefault("MONGO_URL", "mongodb://127.0.0.1:27017")
    os.environ.setdefault("DB_NAME", "test_database")
    import importlib
    from services import lichess_board_play as play

    route = importlib.import_module("routes.live_play")
    play._GAMES.clear()
    try:
        play._GAMES["u"] = play.LiveGame(
            user_id="u", game_id="abc123", color="white",
            moves=SCHOLARS, status="mate", winner="white",
        )
        said = route._first_words("u", "abc123")
        assert said is not None
        assert "queen" in said["text"]
    finally:
        play._GAMES.clear()
