"""Model games for an opening objective (scope section 16): picked from the masters database,
told with board-proved words only. The source is faked here; no network."""
import chess

from services.watch_session import model_game as mg

# Philidor: 1.e4 e5 2.Nf3 d6 3.d4, Black to move. The lesson move is exd4.
FEN = "rnbqkbnr/ppp2ppp/3p4/4p3/3PP3/5N2/PPP2PPP/RNBQKB1R b KQkq - 0 3"
MOVES = ("1. e4 e5 2. Nf3 d6 3. d4 exd4 4. Nxd4 Nf6 5. Nc3 Be7 6. Be2 O-O 7. O-O Re8 8. f3 c6 "
         "9. Be3 d5 10. exd5 Nxd5 11. Nxd5 cxd5 12. c3 Nc6 13. Nxc6 bxc6 14. Qd2 Bf5 15. Rfe1 Qb6 "
         "16. Bd4 Qc7 17. Bd3 Bxd3 18. Qxd3 Bd6 19. h3 h6 20. Rxe8+ Rxe8")


def _pgn(event="Test Classical", result="0-1", moves=MOVES):
    return (f'[Event "{event}"]\n[Date "2020.06.20"]\n[White "Alpha, A"]\n[Black "Beta, B"]\n'
            f'[Result "{result}"]\n\n{moves} {result}\n')


def _fetch(games):
    """games: id -> (explorer winner, pgn)."""
    def fetch(url, params):
        if url == mg.MASTERS_URL:
            return {"topGames": [{"id": gid, "winner": w} for gid, (w, _) in games.items()]}
        gid = url.rsplit("/", 1)[-1]
        return games[gid][1]
    return fetch


def test_session_starts_at_the_lesson_move_and_names_the_master():
    s = mg.build_model_session(FEN, "exd4", "black", _fetch({"g1": ("black", _pgn())}))
    assert s and s["game_id"] == mg.model_id(FEN, "exd4", "black")
    first = s["stops"][0]
    assert first["ply"] == 5 and first["lines"]["played"]["san"] == "exd4"
    assert first["kinds"] == ["model"] and first["is_user"] is True
    assert "Beta played exd4" in " ".join(b["say"] for b in first["beats"])
    assert s["model"]["black"] == "Beta, B" and s["model"]["year"] == "2020"
    assert s["model"]["learn_san"] == "exd4" and s["model"]["plan"].startswith("The plan in this game")
    # every move in the session is legal from the start
    b = chess.Board()
    for u in s["moves"]:
        b.push_uci(u)


def test_stops_are_in_order_and_apart():
    s = mg.build_model_session(FEN, "exd4", "black", _fetch({"g1": ("black", _pgn())}))
    plies = [st["ply"] for st in s["stops"]]
    assert plies == sorted(plies) and len(plies) <= 1 + mg.PLAN_STOPS
    assert all(b - a >= mg.GAP for a, b in zip(plies, plies[1:]))
    # the plan is said once, at the last stop
    assert [bool(st["remember"]) for st in s["stops"]] == [False] * (len(plies) - 1) + [True]


def test_a_game_the_learning_side_lost_is_never_used():
    assert mg.build_model_session(FEN, "exd4", "black", _fetch({"g1": ("white", _pgn(result="1-0"))})) is None


def test_a_blitz_game_is_never_used():
    assert mg.build_model_session(FEN, "exd4", "black",
                                  _fetch({"g1": ("black", _pgn(event="World Blitz 2020"))})) is None


def test_a_game_that_stops_soon_after_is_skipped():
    short = "1. e4 e5 2. Nf3 d6 3. d4 exd4 4. Nxd4 Nf6 5. Nc3 Be7"
    assert mg.build_model_session(FEN, "exd4", "black",
                                  _fetch({"g1": ("black", _pgn(moves=short))})) is None


def test_a_game_that_never_played_the_lesson_move_is_skipped():
    # the game reached the position but played exd4, not the lesson's Nf6
    assert mg.build_model_session(FEN, "Nf6", "black", _fetch({"g1": ("black", _pgn())})) is None


def test_the_wrong_side_to_move_gets_nothing():
    assert mg.build_model_session(FEN, "exd4", "white", _fetch({"g1": ("black", _pgn())})) is None


def test_a_classical_game_beats_a_rapid_one():
    games = {"r": ("black", _pgn(event="Rapid Open")), "c": ("black", _pgn(event="Classical Open"))}
    s = mg.build_model_session(FEN, "exd4", "black", _fetch(games))
    assert s["model"]["source_id"] == "c"
