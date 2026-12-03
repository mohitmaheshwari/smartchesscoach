"""Watch with coach: the checks and the view (docs/coach_session_engine_scope.md).

No engine, no Maia, no model: these cover the code that decides what is shown.
"""
import chess
import pytest

from services.watch_session.lines import walk
from services.watch_session.picker import UnsupportedGame, game_moves
from services.watch_session.view import public_session
from services.watch_session.writer import code_checks, framing_problems, packet

FEN = "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 2 3"


def _line(label, san, moves, cp_end, **kw):
    base = {"label": label, "uci": "", "san": san, "line_san": moves, "events": [], "mover_lost": [],
            "other_lost": [], "ends_in_mate": False, "material_for_mover": 0, "cp_at_end_for_mover": cp_end,
            "happened": label == "played"}
    base.update(kw)
    return base


def _stop(is_user=True, played_cp=-300, stronger_cp=40):
    return {"ply": 4, "move_number": 3, "fen": FEN, "mover": "white", "is_user": is_user,
            "kinds": ["played_vs_stronger"], "weight": 300, "levels": [1300, 1700], "best_san": "Bc4",
            "branches": [_line("played", "Nc3", ["Nc3", "Nf6"], played_cp),
                         _line("stronger", "Bc4", ["Bc4", "Bc5"], stronger_cp)],
            "trap": None}


def _ans(*beats, remember="Look at Bc4 first."):
    return {"beats": [{"say": s, "board": b, "upto": u} for s, b, u in beats], "remember": remember}


def test_framing_catches_wrong_verdict():
    ans = _ans(("What would you play here?", "position", 0),
               ("After Nc3 you are better.", "played", 2))
    probs = framing_problems(ans, _stop(played_cp=-300))
    assert [p["check"] for p in probs] == ["verdict_mismatch"]


def test_framing_accepts_true_verdict():
    ans = _ans(("What would you play here?", "position", 0),
               ("After Nc3 your opponent is better.", "played", 2),
               ("Suppose you play Bc4 instead. It stays about level.", "stronger", 2))
    assert framing_problems(ans, _stop(played_cp=-300, stronger_cp=40)) == []


def test_framing_verdict_is_for_the_viewer_on_the_opponents_move():
    # The opponent moves; their line ends with them +300, so "they are better" is true.
    ans = _ans(("What would you expect them to play?", "position", 0),
               ("After Nc3 they are better.", "played", 2))
    assert framing_problems(ans, _stop(is_user=False, played_cp=300)) == []
    ans = _ans(("What would you expect them to play?", "position", 0),
               ("After Nc3 you are better.", "played", 2))
    assert framing_problems(ans, _stop(is_user=False, played_cp=300))


def test_framing_catches_a_denied_pattern():
    ans = _ans(("What would you play here?", "position", 0),
               ("The knight is not really free.", "played", 1))
    assert [p["check"] for p in framing_problems(ans, _stop())] == ["denied_pattern"]


def test_first_beat_must_fit_whose_move():
    ans = _ans(("What would you play here?", "position", 0))
    checks = {p["check"] for p in code_checks(ans, _stop(is_user=False), "white")}
    assert "wrong_side_question" in checks


def test_moves_and_numbers_are_checked():
    ans = _ans(("What would you play here?", "position", 0),
               ("Suppose you play Qh5 and win 3 pawns.", "stronger", 1))
    checks = {p["check"] for p in code_checks(ans, _stop(), "white")}
    assert {"move_not_in_facts", "number"} <= checks


def test_packet_says_who_is_better_for_the_viewer():
    p = packet(_stop(played_cp=-300))
    played = next(v for k, v in p.items() if k.startswith("line starting Nc3"))
    assert played["who is better at the end of this line"] == "your opponent"
    assert played["this is what was played in the game, and the line is the real game"] is True


def test_packet_says_which_move_took_which_piece():
    # 2026-12-03 read: "they get your bishop and a pawn with Nxd5" when Qxd3+ took the bishop.
    stop = _stop()
    stop["branches"][0]["captures"] = [{"i": 1, "san": "Qxd3+", "by": "other", "took": "bishop"},
                                       {"i": 2, "san": "cxd3", "by": "mover", "took": "queen"}]
    played = next(v for k, v in packet(stop).items() if k.startswith("line starting Nc3"))
    assert played["captures in this line, in order"] == ["Qxd3+ by your opponent takes your bishop",
                                                         "cxd3 by you takes their queen"]
    stop["is_user"] = False
    played = next(v for k, v in packet(stop).items() if k.startswith("line starting Nc3"))
    assert played["captures in this line, in order"] == ["Qxd3+ by you takes their bishop",
                                                         "cxd3 by your opponent takes your queen"]


def test_public_session_sends_only_passed_stops_and_no_internals():
    passed = {**_stop(), "status": "passed", "packet": {"x": 1}, "problems": [], "cost_usd": 0.1,
              "script": _ans(("What would you play here?", "position", 0), ("Bc4.", "stronger", 99))}
    held = {**_stop(), "ply": 20, "status": "held", "script": _ans(("Hidden.", "position", 0))}
    out = public_session({"game_id": "g", "user_color": "white", "moves_uci": ["e2e4"], "stops": [passed, held]})
    assert [s["ply"] for s in out["stops"]] == [4]
    s = out["stops"][0]
    assert set(s) == {"ply", "move_number", "fen", "mover", "is_user", "kinds", "lines", "beats", "remember"}
    assert s["beats"][1]["upto"] == 2          # clamped to the line's length
    assert s["lines"]["stronger"]["moves"] == ["Bc4", "Bc5"]


def test_walk_never_stops_mid_trade_and_a_recapture_is_not_free():
    board = chess.Board("4k3/8/4p3/3p4/4P3/8/8/4K3 w - - 0 1")  # exd5 exd5: a pawn trade
    moves = [chess.Move.from_uci(u) for u in ("e4d5", "e6d5", "e1d2", "e8d7")]
    w = walk(board, moves, chess.WHITE, max_plain=1)
    assert w["shown_plies"] == 2                                # the recapture is shown
    assert w["mover_lost"] == ["pawn"] and w["other_lost"] == ["pawn"]
    assert not any("free piece" in e["motifs"] for e in w["events"] if e["i"] == 1)
    w = walk(chess.Board("4k3/8/2n5/3p4/4P3/8/8/4K3 w - - 0 1"),
             [chess.Move.from_uci("e4d5"), chess.Move.from_uci("c6b4")], chess.WHITE, max_plain=1)
    assert w["other_lost"] == ["pawn"]


RACING_KINGS = """[Event "Hourly Racing Kings Arena"]
[Variant "Racing Kings"]

1. Nxc2 Nc3 2. Nd3 Kb3 *"""


def test_variant_games_are_refused_before_the_engine_sees_them():
    # 2026-12-03: a Racing Kings game read as chess left no white king; Stockfish died.
    with pytest.raises(UnsupportedGame):
        game_moves(RACING_KINGS)


def test_a_standard_game_reads():
    assert len(game_moves('[Event "x"]\n\n1. e4 e5 2. Nf3 Nc6 *')) == 4


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))
