"""The board plays the moves the coach names (docs/coach_session_engine_scope.md section 18)."""
import chess
import pytest

from services.watch_session.board_steps import Unplayable, board_steps, moves_named
from services.watch_session.view import public_session

# A Pirc like 93caa134 move 11: White takes on e5, Black's knight hits the bishop on f4.
PIRC = "rnbq1rk1/ppp2pbp/5np1/4p3/3PPB2/2N2N2/PPPQ1PPP/R3KB1R w KQ - 0 11"
LINE = ["Nxe5", "Nh5", "g3", "Be6", "Be2", "Nxf4", "gxf4"]
Q = ("What would you play here?", "position", 0)


def _stop(*beats, ply=20, line=LINE, reply="Nh5", fen=PIRC):
    def branch(label, sans, **kw):
        return {"label": label, "san": sans[0], "line_san": sans, "happened": False, **kw}
    return {"ply": ply, "move_number": ply // 2 + 1, "fen": fen, "mover": "white", "is_user": True,
            "kinds": ["played_vs_stronger"], "status": "passed", "trap": None,
            "branches": [branch("played", line, missed=True, game_reply_san=reply), branch("best", ["dxe5", "Qxd2+"])],
            "script": {"beats": [{"say": s, "board": b, "upto": u} for s, b, u in beats],
                       "remember": "Look at what they can take."}}


def _session(*stops):
    return public_session({"game_id": "g", "user_color": "white", "moves_uci": [], "stops": list(stops)})


PIRC_STOP = _stop(
    Q,
    ("You played Nxe5, so your bishop on f4 was safe again. But Nxe5 was a mistake.", "played", 1),
    # Not "but missed the chance to continue": Nh5 IS the punishing line's move, so that sentence
    # is false and false_claims holds the stop (Mohit's S01 m11 stop, 18 Dec).
    ("Your opponent played Nh5, attacking your bishop on f4.", "played", 2),
    ("Suppose you answered with g3, protecting your bishop. After the moves in between, Nxf4 would take it, "
     "as gxf4 would take their knight.", "position", 0))


def test_the_pirc_stop_plays_every_move_it_names_one_at_a_time():
    beats = _session(PIRC_STOP)["stops"][0]["beats"]
    board, played = chess.Board(PIRC), []
    for b in beats:
        for s in b["steps"]:
            move = chess.Move.from_uci("".join(s["move"]))
            assert move in board.legal_moves
            played.append(board.san(move))
            board.push(move)
            assert s["fen"] == board.fen()
    assert played == LINE
    assert [len(b["steps"]) for b in beats] == [0, 1, 1, 5]
    last = beats[3]
    words = [last["say"][s["at"]:].split()[0] for s in last["steps"]]
    assert words == ["g3,", "After", "After", "Nxf4", "gxf4"]        # the moves in between play before Nxf4
    # What really happened is never called what could have been, and the other way round.
    assert [s["line"] for b in beats for s in b["steps"]] == ["game", "game"] + ["played"] * 5


def test_a_move_that_is_not_possible_there_hides_the_stop():
    bad = _stop(Q, ("You played Nxe5. Suppose they answered with Qxh2, taking your pawn.", "played", 2), ply=30)
    assert [s["ply"] for s in _session(PIRC_STOP, bad)["stops"]] == [20]
    # A line with an illegal move in it is only good up to that move.
    broken = _stop(Q, ("You played Nxe5. Then Nh5 and g3, and Rxa1 wins.", "played", 4), ply=40,
                   line=["Nxe5", "Nh5", "g3", "Rxa1"])
    assert _session(broken)["stops"] == []


def test_a_lesson_with_nothing_playable_has_no_stops():
    bad = _stop(Q, ("Suppose you played Qxh7.", "played", 1))
    out = _session(bad)
    assert out["stops"] == [] and out["game_id"] == "g"


def test_going_to_another_line_takes_the_board_back_first():
    stop = _stop(Q, ("You played Nxe5, and they played Nh5.", "played", 2),
                 ("Suppose you play dxe5 instead.", "best", 1))
    steps = _session(stop)["stops"][0]["beats"][2]["steps"]
    assert steps[0] == {"at": 0, "fen": PIRC, "move": None, "line": "position"}
    assert steps[1]["move"] == ["d4", "e5"] and steps[1]["line"] == "best"


def test_a_move_named_as_not_played_stays_off_the_board():
    stop = _stop(Q, ("Suppose you play dxe5 instead of Nxe5.", "best", 1))
    assert [s["move"] for s in _session(stop)["stops"][0]["beats"][1]["steps"]] == [["d4", "e5"]]
    stop["script"]["beats"][0]["say"] = "Why didn't you play dxe5?"
    assert _session(stop)["stops"][0]["beats"][0]["steps"] == []


def test_the_board_waits_for_a_move_the_next_beat_names():
    # The writer asked for four moves, but the third belongs to the next sentence.
    stop = _stop(Q, ("You played Nxe5.", "played", 4), ("Suppose they play Nh5 and you play g3.", "played", 4))
    beats = _session(stop)["stops"][0]["beats"]
    assert [len(b["steps"]) for b in beats] == [0, 1, 3]


def test_a_move_two_lines_give_differently_is_not_guessed():
    lines = {"a": {"moves": ["e4", "e5", "Nf3"]}, "b": {"moves": ["d4", "d5", "Nf3"]}}
    with pytest.raises(Unplayable):
        board_steps(chess.STARTING_FEN, lines, [{"say": "?"}, {"say": "Then Nf3.", "board": "position", "upto": 0}])


# Nf3 is what was played, and also comes up later in the better line.
TWO_WAYS = {"played": {"moves": ["Nf3", "d5"], "happened": True},
            "stronger": {"moves": ["e4", "e5", "Nf3"], "happened": False}}


@pytest.mark.parametrize("say", ["Instead, you played Nf3 and missed the chance.",
                                 "But they really played Nf3.", "Your opponent played Nf3 here."])
def test_a_move_the_words_say_was_played_is_the_one_that_happened(say):
    beats = board_steps(chess.STARTING_FEN, TWO_WAYS, [
        {"say": "?"}, {"say": "Suppose you play e4.", "board": "stronger", "upto": 1},
        {"say": say, "board": "position", "upto": 0}])
    assert beats[2]["board"] == "played" and beats[2]["steps"][-1]["move"] == ["g1", "f3"]


@pytest.mark.parametrize("say", ["If you played Nf3, what then?", "Had they played Nf3, it was lost.", "Then Nf3."])
def test_a_move_that_is_only_supposed_is_still_not_guessed(say):
    with pytest.raises(Unplayable):
        board_steps(chess.STARTING_FEN, TWO_WAYS, [{"say": "?"}, {"say": say, "board": "position", "upto": 0}])


def test_squares_are_not_moves():
    assert moves_named("Your bishop on f4 hits the e5 pawn and attacks d6.") == []
    assert [m["san"] for m in moves_named("You play e5, then O-O and cxd4.")] == ["e5", "O-O", "cxd4"]


BAD_STOP = _stop(Q, ("Suppose you played Qxh7.", "played", 1), ply=30)


def _doc(game_id, *stops, **kw):
    return {"game_id": game_id, "schema_version": 99, "created_at": game_id, "user_color": "white", "moves_uci": [],
            "stops": list(stops), "counts": {"shown": len(stops), "stops": len(stops)}, **kw}


def test_a_game_with_every_stop_hidden_never_says_there_was_no_mistake(monkeypatch):
    import asyncio

    from routes import coach_watch as r
    from test_watch_games import _DB
    docs = [_doc("part", PIRC_STOP, BAD_STOP), _doc("none", BAD_STOP), _doc("clean")]
    monkeypatch.setattr(r, "db", _DB(watch_sessions=docs, watch_queue=[]))
    states = {g: asyncio.run(r._state(g)) for g in ("part", "none", "clean")}
    assert [states[g]["state"] for g in ("part", "none", "clean")] == ["ready", "no_lesson", "no_moment"]
    assert len(states["part"]["session"]["stops"]) == 1


def test_the_games_list_counts_the_stops_a_student_will_see(monkeypatch):
    import asyncio

    from routes import coach_watch as r
    from test_watch_games import _db, _User
    docs = [_doc("ready", PIRC_STOP, BAD_STOP), _doc("new", BAD_STOP)]
    monkeypatch.setattr(r, "db", _db(watch_sessions=docs))
    monkeypatch.setattr(r, "user_scope_filter", lambda u: {"user_id": u.user_id})
    r._speed_cache.update(at=0.0, speed=None)
    games = {g["game_id"]: g for g in asyncio.run(r.watch_games(_User()))["games"]}
    assert (games["ready"]["state"], games["ready"]["stops"]) == ("ready", 1)
    assert games["new"]["state"] == "no_lesson"


def test_a_hidden_stop_is_logged_once(caplog):
    for _ in range(2):
        public_session(_doc("logged", PIRC_STOP, BAD_STOP))
    rows = [m for m in caplog.messages if "watch_stop_dropped" in m and "game=logged" in m]
    assert len(rows) == 1 and "ply=30" in rows[0] and "dropped=1 of=2" in rows[0]


def test_new_words_the_board_cannot_play_go_back_to_the_writer():
    from services.watch_session.writer import board_problem
    assert board_problem(PIRC_STOP, PIRC_STOP["script"]["beats"]) is None
    assert "Qxh7" in board_problem(PIRC_STOP, BAD_STOP["script"]["beats"])


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))


# 2026-12-16, Step 7 review: two passed stops were dropped with no word to the student.
SICILIAN = "r2qk1nr/pp2ppb1/2n3p1/4P2p/3P2bP/2N2N2/PP2BPP1/R1BQK2R b KQkq - 2 11"
SICILIAN_LINES = {"played": {"moves": ["e6", "Ne4", "Nh6", "Nd6+", "Kf8", "Nxb7"], "happened": False},
                  "best": {"moves": ["Nh6", "Bxh6", "Bxh6", "O-O", "O-O", "Re1"], "happened": False},
                  "game": {"moves": ["e6", "Be3"], "happened": True}}


def test_a_beat_that_says_stronger_plays_the_best_line_when_that_is_the_only_one():
    beats = board_steps(SICILIAN, SICILIAN_LINES, [
        {"say": "What would you play here?", "board": "position", "upto": 0},
        {"say": "You played e6. Suppose your opponent could have played Ne4 after e6.", "board": "played", "upto": 2},
        {"say": "Then you would play Nh6, and your opponent would answer Nd6+.", "board": "played", "upto": 4},
        {"say": "Suppose you play Nh6 instead. Your opponent would answer Bxh6, and you would reply Bxh6.",
         "board": "stronger", "upto": 3}])
    last = beats[-1]
    assert [s["line"] for s in last["steps"] if s.get("move")] == ["best", "best", "best"]
    assert chess.Board(last["steps"][-1]["fen"]).board_fen() == chess.Board(
        "r2qk2r/pp2pp2/2n3pb/4P2p/3P2bP/2N2N2/PP2BPP1/R2QK2R w KQkq - 0 13").board_fen()


ENDGAME = "2kr1b1r/Bp3pp1/2p2n2/4pP1p/8/2PB3P/P1P2P2/R2K3R w - - 0 15"


def test_suppose_you_play_takes_the_line_that_shares_what_is_on_the_board():
    """Rb1 g6 is on the board; "Suppose you play e4" means e4 instead of g6, the line that
    begins with Rb1, not the one where e4 comes five moves later."""
    lines = {"played": {"moves": ["Rb1", "e4", "Bb6", "Rd7", "c4", "exd3"], "happened": False},
             "best": {"moves": ["Ke1", "Nd5", "a4", "Nxc3", "Rg1", "e4"], "happened": False},
             "game": {"moves": ["Rb1", "g6"], "happened": True}}
    beats = board_steps(ENDGAME, lines, [
        {"say": "What would you expect your opponent to play?", "board": "position", "upto": 0},
        {"say": "Your opponent played Rb1, and you played g6.", "board": "played", "upto": 1},
        {"say": "Suppose you play e4, attacking their bishop.", "board": "your_level", "upto": 2}])
    assert beats[-1]["board"] == "played" and beats[-1]["upto"] == 2
