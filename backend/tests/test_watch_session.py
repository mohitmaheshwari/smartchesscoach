"""Watch with coach: the checks and the view (docs/coach_session_engine_scope.md).

No engine, no Maia, no model: these cover the code that decides what is shown.
"""
import chess
import pytest

from services.watch_session.lines import _lost_later, loss_shows_early, walk
from services.watch_session.opening import departures, opening_name, trap_encounters, trap_to_know
from services.watch_session.picker import UnsupportedGame, _candidates, game_moves, looks_free
from services.watch_session.view import public_session
from services.watch_session.writer import (_describe, _facts_for, _moves_in_packet, code_checks, framing_problems,
                                           mate_transition, name_problems, packet)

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
    assert played["who is better at the end of this line"] == "your opponent is better"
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


def _moves(sans):
    b = chess.Board()
    out = []
    for s in sans.split():
        mv = b.parse_san(s)
        out.append(mv)
        b.push(mv)
    return out


def test_the_opening_is_named_from_the_moves():
    assert opening_name(_moves("e4 c5 Nf3 Nc6 d4 cxd4"))["name"].startswith("Sicilian Defense")


def test_leaving_the_named_lines_is_found_without_an_engine():
    # 96f6017e (Round 2): 4.c3 where Nxd4 is the named move.
    deps = departures(_moves("e4 c5 Nf3 Nc6 d4 cxd4 c3 e5"))
    white = [d for d in deps if d["fen"].split()[1] == "w"][0]
    assert white["ply"] == 6
    b = chess.Board(white["fen"])
    assert b.san(white["played"]) == "c3" and "Nxd4" in {b.san(m) for m in white["named"]}


def test_a_known_trap_is_seen_avoided_or_fallen_into():
    avoided = [e for e in trap_encounters(_moves("e4 e5 Nf3 Nf6 Nxe5 d6")) if e["trap"]["name"] == "Petroff Marshall Trap"]
    assert avoided and avoided[0]["kind"] == "avoided" and avoided[0]["ply"] == 5
    fell = [e for e in trap_encounters(_moves("e4 e5 Nf3 Nf6 Nxe5 Nxe4")) if e["trap"]["name"] == "Petroff Marshall Trap"]
    assert fell and fell[0]["kind"] == "fell"


def test_a_trap_to_know_comes_from_the_games_own_opening():
    t = trap_to_know(_moves("e4 c6 d4 d5 exd5 cxd5 c4 Nf6 Nc3"), "black")
    assert t and t["name"] == "Caro-Kann Smothered Mate" and t["victim"] == "black"
    # 2026-12-04 smoke run: 1.e4 e5 2.Nf3 Nc6 alone offered an Italian trap to a Ponziani.
    assert trap_to_know(_moves("e4 e5 Nf3 Nc6 c3 Bc5 d4"), "black") is None


def test_an_opening_or_trap_name_must_be_in_the_facts():
    stop = {**_stop(), "opening": {"name": "Sicilian Defense: Open"}}
    ok = _ans(("What would you play here?", "position", 0), ("This is the Sicilian Defense.", "played", 1))
    assert name_problems(ok, stop) == []
    bad = _ans(("What would you play here?", "position", 0), ("This is like Scholar's Mate.", "played", 1))
    assert [p["check"] for p in name_problems(bad, stop)] == ["name_not_in_facts"]


def test_public_session_carries_the_opening_note_and_the_trap_to_know():
    note = {"ply": 6, "move_number": 4, "name": "Sicilian Defense: Open", "main_san": "Nxd4", "played_san": "c3",
            "is_user": True}
    ttk = {"key": "k", "name": "Caro-Kann Smothered Mate", "setter": "white", "victim": "black",
           "moves": ["e4", "c6"], "setup_plies": 1, "family": "Caro-Kann Defense"}
    out = public_session({"game_id": "g", "moves_uci": [], "stops": [], "opening": {"name": "Sicilian Defense: Open"},
                          "opening_note": note, "trap_to_know": ttk})
    assert out["opening"] == "Sicilian Defense: Open" and out["opening_note"] == note
    assert set(out["trap_to_know"]) == {"name", "family", "moves", "setup_plies"}


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-q"]))


# --- Section 9: the viewer's costly moves and captures that look free but lose ---

PANOV = "r2qkb1r/pp2pppp/2n2n2/3p1b2/2PP4/1QN5/PP3PPP/R1B1KBNR w KQkq - 5 7"       # Qxb7, the poisoned pawn
QUEEN_TRAP = "r1b1r1k1/1p3ppp/p4n2/2Q5/1BBR4/4PN2/1PPK1PPP/q6R b - - 3 19"       # Qxb2? Bc3 shuts the queen in
MATE_TRAP = "r2q1rk1/pb1n1pb1/1p2p2p/6N1/3p4/2PQ1NP1/PPB2PP1/R3R1K1 b - - 0 17"   # hxg5? Qh7#


def _walk_san(fen, sans):
    b = chess.Board(fen)
    moves = []
    for san in sans:
        mv = b.parse_san(san)
        moves.append(mv)
        b.push(mv)
    board = chess.Board(fen)
    return walk(board, moves, board.turn, max_plain=len(moves)), board.turn


def test_every_capture_that_loses_nothing_on_the_exchange_is_tried():
    # 9.10 (Mohit, 2026-12-09): any capture, whether or not Maia finds it natural; the
    # engine decides whether its line is bad for the taker. Maia's probability rides along.
    free = looks_free(chess.Board(PANOV), [("b3b7", 0.49), ("c4d5", 0.25), ("g1f3", 0.12)])
    assert sorted(free) == [("b3b7", 0.49), ("c3d5", 0.0), ("c4d5", 0.25)]
    # A capture that loses material on the exchange is left out: Qxd5 exd5.
    assert looks_free(chess.Board("4k3/8/4p3/3p4/8/8/8/3QK3 w - - 0 1"), []) == []
    # An even trade is tried (Nxd5 Nxd5): it can still fail later in the line.
    assert looks_free(chess.Board("4k3/8/5n2/3n4/8/2N5/8/4K3 w - - 0 1"), []) == [("c3d5", 0.0)]


def test_the_loss_must_show_within_three_replies():
    w, mover = _walk_san(QUEEN_TRAP, ["Qxb2", "Bc3", "Qxc3+", "Kxc3", "b5", "Bxf7+"])
    assert loss_shows_early(w, mover)                 # the queen goes for a bishop and a pawn
    w, mover = _walk_san(MATE_TRAP, ["hxg5", "Qh7#"])
    assert loss_shows_early(w, mover)
    w, mover = _walk_san(PANOV, ["Qxb7", "Nxd4", "c5", "Nc2+", "Kd1", "Qc8"])
    assert not loss_shows_early(w, mover)             # nothing lost yet in the first three replies


def test_a_trapped_piece_is_named_when_the_line_wins_it():
    # Mohit, 2026-12-09: "you take a piece but it traps your bigger piece". Qxb2? Bc3: the queen
    # has no safe square, and the line goes on to win her.
    w, mover = _walk_san(QUEEN_TRAP, ["Qxb2", "Bc3", "Qa2", "Bxa2"])
    trapped = [t for e in w["events"] if e["by"] == "other" for t in e.get("trapped", [])]
    assert trapped == [{"piece": "queen", "square": "b2"}]
    assert loss_shows_early(w, mover)


def test_a_trapped_piece_that_gets_out_is_not_named():
    # e61fceff move 8: the board rule called the queen trapped, and the next move was Qxg2, out.
    b = chess.Board(QUEEN_TRAP)
    b.push_san("Qxb2"); b.push_san("Bc3")
    assert _lost_later(b, [b.parse_san("Qa2"), chess.Move.from_uci("c4a2")], chess.B2)
    assert not _lost_later(b, [b.parse_san("Qa2")], chess.B2)          # the line never takes her


def test_a_trap_inside_three_replies_counts_even_before_the_piece_falls():
    w = {"shown_plies": 5, "ends_in_mate": False, "end_fen": chess.STARTING_FEN,
         "captures": [{"i": 0, "by": "mover", "took": "pawn"}],
         "events": [{"i": 1, "san": "Bc3", "by": "other", "motifs": ["trapped piece"],
                     "trapped": [{"piece": "queen", "square": "b2"}]}]}
    assert loss_shows_early(w, chess.BLACK)
    w["events"][0]["trapped"] = [{"piece": "knight", "square": "a8"}]
    w["captures"] = [{"i": 0, "by": "mover", "took": "rook"}]
    assert not loss_shows_early(w, chess.BLACK)        # a knight for a rook already won is no loss


def test_the_writer_says_which_piece_is_trapped():
    w, mover = _walk_san(QUEEN_TRAP, ["Qxb2", "Bc3", "Qa2", "Bxa2"])
    w.update(line_san=["Qxb2", "Bc3", "Qa2", "Bxa2"], cp_at_end_for_mover=-600)
    d = _describe(w, False)
    assert ("Bc3 by you traps their queen on b2: it is attacked and has no safe square"
            in d["named_patterns"])                   # Black (your opponent) took on b2


def test_a_trade_in_progress_is_not_a_loss():
    w = {"shown_plies": 6, "ends_in_mate": False, "end_fen": chess.STARTING_FEN,
         "captures": [{"i": 0, "by": "mover", "took": "pawn"}, {"i": 3, "by": "other", "took": "queen"},
                      {"i": 4, "by": "mover", "took": "queen"}]}
    assert not loss_shows_early(w, chess.WHITE)
    w["captures"] = w["captures"][:2]
    assert loss_shows_early(w, chess.WHITE)


def _row(ply, is_user, played, loss, looks=(), best_cp=50):
    return {"ply": ply, "fen": FEN, "mover": "white", "is_user": is_user, "played": played, "T": "f1c4",
            "H": "f1c4", "nat": [["f1c4", 0.5]], "looks_free": [list(x) for x in looks], "B": "f1c4",
            "best_cp": best_cp, "loss": loss, "levels": [1300, 1700]}


def test_stops_are_both_sides_costly_moves_and_avoided_looks_free_captures():
    rows = [
        _row(20, False, "d2d4", {"f1c4": 0, "d2d4": 300}),                     # opponent's mistake: stop (2026-12-09)
        _row(24, True, "d2d4", {"f1c4": 0, "d2d4": 300}),                      # your costly move: stop
        _row(30, True, "f1c4", {"f1c4": 0, "f3e5": 400}, looks=[("f3e5", 0.3)]),   # avoided, played well
        _row(36, False, "d2d4", {"f1c4": 0, "d2d4": 200, "f3e5": 400}, looks=[("f3e5", 0.3)]),  # not avoided well: its own costly move
        _row(40, True, "f1c4", {"f1c4": 0, "f3e5": 120}, looks=[("f3e5", 0.3)]),   # costs too little
    ]
    c = _candidates(rows)
    assert [(r["ply"], r["kinds"]) for r in c] == [(30, ["looks_free"]), (20, ["played_vs_stronger"]),
                                                   (24, ["played_vs_stronger"]), (36, ["played_vs_stronger"])]
    assert c[0]["free_move"] == "f3e5"
    assert [r["is_user"] for r in c[1:]] == [False, True, False]


def test_a_costly_move_stronger_players_would_make_too_shows_the_best_move():
    # 70d16650 move 45: Ne4 threw away a winning position, and Maia's stronger players play it too.
    r = _row(88, True, "f3e5", {"f3e5": 300}, best_cp=310)
    r["H"] = "f3e5"
    r["B"] = "f1c4"
    c = _candidates([r])
    assert [(x["ply"], x["good_move"], x["good_label"]) for x in c] == [(88, "f1c4", "best")]



def _looks_free_stop():
    # 4098c3d1 move 17: Black did not play hxg5, because Qh7 is mate.
    return {"ply": 33, "move_number": 17, "fen": MATE_TRAP, "mover": "black", "is_user": False,
            "kinds": ["looks_free"], "weight": 0.61, "levels": [1300, 1700], "best_san": "Nf6",
            "branches": [_line("played", "Nf6", ["Nf6", "Nf3"], 0),
                         _line("looks_free", "hxg5", ["hxg5", "Qh7#"], -1000, ends_in_mate=True,
                               events=[{"i": 0, "san": "hxg5", "by": "mover", "motifs": ["free piece"]},
                                       {"i": 1, "san": "Qh7#", "by": "other", "motifs": ["mate"]}],
                               captures=[{"i": 0, "san": "hxg5", "by": "mover", "took": "knight"}],
                               other_lost=["knight"])],
            "trap": None}


def test_an_even_trade_capture_is_told_as_a_trade_never_as_free():
    # 9.10: a capture that wins nothing on the exchange is still taught, but not as "free".
    stop = {**_looks_free_stop(), "capture_gain": 0}
    line = packet(stop)["line starting hxg5 (board: looks_free)"]
    assert any("looks like a fair trade" in k for k in line)
    assert not any("looks free" in k for k in line)
    old = packet(_looks_free_stop())["line starting hxg5 (board: looks_free)"]   # stops made before 9.10
    assert any("this capture looks free" in k for k in old)


def test_a_looks_free_line_that_ends_in_mate_is_mate_allowed():
    assert mate_transition(MATE_TRAP, ["hxg5", "Qh7#"], ["Nf6"]) == "allowed"
    facts = _facts_for(_looks_free_stop(), "looks_free", "white")
    assert facts["best_move_san"] == "Nf6"                       # compared with the game move
    assert facts["mate_threat_evidence"] == {"transition": "allowed"}


def test_a_looks_free_stop_may_say_not_free_and_name_the_square():
    stop = _looks_free_stop()
    p = packet(stop)
    line = next(v for k, v in p.items() if k.startswith("line starting hxg5"))
    assert any("looks free" in n for n in line["named_patterns"])
    assert not any("is a free piece" in n for n in line["named_patterns"])
    ans = {"beats": [{"say": "Why didn't your opponent play hxg5?", "board": "position", "upto": 0},
                     {"say": "The knight on g5 was not free.", "board": "looks_free", "upto": 0}],
           "remember": "Check for a queen check before you take."}
    checks = [c["check"] for c in code_checks(ans, stop, "white")]
    assert "denied_pattern" not in checks and "move_not_in_facts" not in checks


PAWN_LOST = {"captures": [{"i": 1, "san": "exd4", "by": "other", "took": "pawn"}], "mover_lost": ["pawn"],
             "material_for_mover": -1}


def test_a_costly_move_the_opponent_did_not_punish_shows_the_punishment(monkeypatch):
    # 8d8b53b1 move 18 (Rf1) and 227b774d 15...Qxe7: the move cost at depth, but the
    # game's line did not show it. Mohit 2026-12-08: teach every mistake. The stop
    # stays, and its played line is the punishment that was there, not the game.
    from services.watch_session import picker

    calls = []

    def fake_branch(eng, board, move, label, depth, game_line=None, took_on=None):
        calls.append((label, game_line is not None))
        if label == "played" and game_line is not None:
            cp, end = 300, 587          # the game: the opponent gave it back
        elif label == "played":
            cp, end = 300, -300         # the punishment that was there
        else:
            cp, end = 500, -62
        return _line(label, board.san(move), [board.san(move)] + (["exd4"] if label == "played" else []), end,
                     cp_for_mover=cp, happened=game_line is not None, **PAWN_LOST if label == "played" else {})

    monkeypatch.setattr(picker, "branch", fake_branch)
    monkeypatch.setattr(picker, "best", lambda eng, board, depth: (None, 500, []))
    monkeypatch.setattr(picker, "score_move", lambda eng, board, move, depth: (0, [move]))
    row = _row(0, True, "d2d4", {"f1c4": 0, "d2d4": 200})
    game = [chess.Move.from_uci("d2d4"), chess.Move.from_uci("d7d5")]
    stops, dropped = picker.pick_stops([row], game, None)
    assert dropped == [] and len(stops) == 1
    played = stops[0]["branches"][0]
    assert played["missed"] is True and played["happened"] is False
    assert ("played", False) in calls


def test_a_topic_is_taught_twice_and_the_rest_are_listed_not_hidden(monkeypatch):
    """Was test_every_costly_move_is_a_stop_with_no_cap_and_no_gap (Mohit, 2026-12-08: no cap).
    Step 8 (Mohit, 2026-12-16: "avoid 21 repetitive safety lectures") limits a topic to two
    stops a game; the others stay on the session as over-limit moments. Still no gap rule."""
    from services.watch_session import picker

    def fake_branch(eng, board, move, label, depth, game_line=None, took_on=None):
        cp, end = (300, -400) if label == "played" else (500, 100)
        return _line(label, board.san(move), [board.san(move)], end, cp_for_mover=cp, captures=[], events=[])

    monkeypatch.setattr(picker, "branch", fake_branch)
    monkeypatch.setattr(picker, "best", lambda eng, board, depth: (None, 500, []))
    rows = [_row(p, True, "d2d4", {"f1c4": 0, "d2d4": 200 + p}) for p in (20, 22, 24, 30, 40)]
    stops, dropped = picker.pick_stops(rows, [], None)
    # Five costly moves with quiet lines: one topic ("a stronger quiet move"). The two
    # costliest stay; the other three are kept as over-limit moments with their topic.
    assert [s["ply"] for s in stops] == [30, 40]
    assert all(s["topic"] == "plan" for s in stops)
    assert [(d["ply"], d["topic"]) for d in dropped] == [(20, "plan"), (22, "plan"), (24, "plan")]
    assert all(d["why"] == "topic plan already taught 2 times" and d["is_user"] for d in dropped)


def test_a_missed_punishment_is_told_as_not_happened_and_its_reply_is_allowed():
    stop = _looks_free_stop()
    stop["kinds"] = ["played_vs_stronger"]
    stop["is_user"] = True
    stop["branches"][0]["missed"] = True
    stop["branches"][0]["game_reply_san"] = "Kh1"
    p = packet(stop)
    played = next(v for k, v in p.items() if k.startswith("line starting Nf6"))
    assert not any("the line is the real game" in k for k in played)
    assert any("did NOT happen" in k for k in played)
    assert "Kh1" in _moves_in_packet(stop)


# --- Section 19: what may be said about a missed punishment, and about a mistake ---

LINE = ["d4", "exd4", "Nxd4", "Bc5"]             # the punishment the engine shows after White's d4 (from FEN)


def _unpunished(monkeypatch, game_sans, reply_cp=-400, best_cp=100, **line_kw):
    """pick_stops on one costly move (d4) whose real game line does not show the cost."""
    from services.watch_session import picker

    def fake_branch(eng, board, move, label, depth, game_line=None, took_on=None):
        cp, end = (500, 100) if label != "played" else (300, 587 if game_line is not None else -300)
        moves = LINE if label == "played" else [board.san(move)]
        return _line(label, board.san(move), moves, end, cp_for_mover=cp, happened=game_line is not None,
                     **(line_kw if label == "played" else {}))

    # The stop position is White's and is worth 500; the reply's position is Black's.
    monkeypatch.setattr(picker, "branch", fake_branch)
    monkeypatch.setattr(picker, "best", lambda eng, board, depth: (None, 500 if board.turn else best_cp, []))
    monkeypatch.setattr(picker, "score_move", lambda eng, board, move, depth: (reply_cp, [move]))
    board, game = chess.Board(FEN), []
    for san in game_sans:
        game.append(board.push_san(san))
    stops, dropped = picker.pick_stops([_row(0, True, "d2d4", {"f1c4": 0, "d2d4": 200})], game, None)
    return (stops[0] if stops else None), dropped


def _played_facts(stop):
    return next(v for k, v in packet(stop).items() if k.startswith(f"line starting {stop['branches'][0]['san']}"))


def test_a_real_miss_is_told_as_a_miss(monkeypatch):
    stop, _ = _unpunished(monkeypatch, ["d4", "d6", "Bc4"], **PAWN_LOST)
    played = stop["branches"][0]
    assert played["missed"] and played["game_line_san"] == ["d4", "d6"] and played["game_reply_missed"]
    assert _played_facts(stop)["what your opponent really played next in the game"] == "d6, which missed this"


def test_a_reply_that_gave_nothing_back_is_never_told_as_a_miss(monkeypatch):
    stop, _ = _unpunished(monkeypatch, ["d4", "d6"], reply_cp=80, **PAWN_LOST)
    facts = _played_facts(stop)
    assert stop["branches"][0]["game_reply_missed"] is False
    assert "missed this" not in str(facts) and "never say it did" in str(facts)


def test_a_miss_later_in_the_line_is_the_move_that_left_it(monkeypatch):
    stop, _ = _unpunished(monkeypatch, ["d4", "exd4", "Nxd4", "h6", "Bc4"], **PAWN_LOST)
    played = stop["branches"][0]
    assert played["game_line_san"] == ["d4", "exd4", "Nxd4", "h6"] and played["game_reply_san"] == "h6"
    assert _played_facts(stop)["what your opponent really played after Nxd4 in the game"] == "h6, which missed this"
    assert "h6" in _moves_in_packet(stop)


def test_when_the_mover_leaves_the_line_the_other_side_did_punish_it(monkeypatch):
    stop, _ = _unpunished(monkeypatch, ["d4", "exd4", "Bc4", "Bc5"], **PAWN_LOST)
    played = stop["branches"][0]
    assert played["game_line_san"] == ["d4", "exd4", "Bc4"] and played["game_reply_missed"] is False
    facts = str(_played_facts(stop))
    assert "did start to punish d4" in facts and "missed this" not in facts
    assert "instead of Nxd4': 'Bc4'" in facts
    assert "Bc4" in _moves_in_packet(stop)


def test_a_line_the_game_played_to_its_end_is_the_real_game(monkeypatch):
    stop, _ = _unpunished(monkeypatch, LINE + ["Be3"], **PAWN_LOST)
    played = stop["branches"][0]
    assert played["happened"] is True and not played.get("missed") and played["game_line_san"] == LINE
    assert _played_facts(stop)["this is what was played in the game, and the line is the real game"] is True


def test_a_missed_punishment_that_shows_no_cost_is_dropped(monkeypatch):
    stop, dropped = _unpunished(monkeypatch, ["d4", "d6"])
    assert stop is None and "no cost the board can prove" in dropped[0]["why"]
    # The same when the line ends with the student ahead (the live Pirc lesson: a bishop for a knight and a pawn).
    stop, dropped = _unpunished(monkeypatch, ["d4", "exd4", "Bc4"], mover_lost=["bishop"],
                                other_lost=["pawn", "knight"], material_for_mover=1)
    assert stop is None and len(dropped) == 1


PIRC = "rnbqkb1r/ppp2ppp/3p1n2/4p3/4PB2/2N2N2/PPP2PPP/R2QKB1R w KQkq - 0 6"


def test_a_saved_row_whose_reply_starts_the_line_never_says_it_was_missed():
    # The live Pirc lesson: "Your opponent played Nh5 ... but missed the chance", and the line began Nxe5 Nh5.
    line = _line("played", "Nxe5", ["Nxe5", "Nh5", "g3", "Nxf4", "gxf4"], 0, happened=False, missed=True,
                 game_reply_san="Nh5", mover_lost=["bishop"], other_lost=["pawn", "knight"], material_for_mover=1,
                 captures=[{"i": 0, "san": "Nxe5", "by": "mover", "took": "pawn"},
                           {"i": 3, "san": "Nxf4", "by": "other", "took": "bishop"},
                           {"i": 4, "san": "gxf4", "by": "mover", "took": "knight"}])
    stop = {**_stop(), "fen": PIRC, "branches": [line, _line("stronger", "Bg3", ["Bg3"], 60)]}
    facts = str(_played_facts(stop))
    assert "missed this" not in facts and "never say anything was missed" in facts
    assert "no reason is proved" in packet(stop)["why Nxe5 cost something"]
    # Any other saved reply: this line ends level and wins nothing, so it was no chance (20 Dec); one
    # that ends better for them still reads as it did before.
    line["game_reply_san"] = "d5"
    assert "never that a chance was missed" in _played_facts(stop)["what your opponent really played next in the game"]
    line.update(cp_at_end_for_mover=-200, material_for_mover=-1)
    assert _played_facts(stop)["what your opponent really played next in the game"] == "d5, which missed this"


def _mistakes(stop, say, remember="Look at Bc4 first."):
    ans = _ans(("What would you play here?", "position", 0), (say, "played", 2), remember=remember)
    return [p["check"] for p in code_checks(ans, stop, "white") if p["check"].startswith("mistake")]


def test_mistake_without_a_proved_reason_fails():
    stop = _stop()                                   # worse at the end, and nothing else: not a reason
    for say in ("Nc3 was a mistake.", "That was a blunder.", "Nc3 was a bad move.", "That was an error."):
        assert _mistakes(stop, say) == ["mistake_without_reason"]
    assert _mistakes(stop, "Bc4 was stronger.", remember="When they make a mistake, look for Bc4."
                     ) == ["mistake_without_reason"]
    assert _mistakes(stop, "Bc4 was stronger. Nc3 was not a mistake.") == []


def test_mistake_passes_only_when_a_beat_gives_the_reason():
    stop = _stop()
    stop["branches"][0].update(captures=[{"i": 1, "san": "Nxe4", "by": "other", "took": "pawn"}],
                               line_san=["Nc3", "Nxe4"], mover_lost=["pawn"], material_for_mover=-1)
    assert packet(stop)["why Nc3 cost something"] == [
        "in its line you lose more than you get: you lose pawn to Nxe4, and get nothing"]
    assert _mistakes(stop, "Nc3 was a mistake.") == ["mistake_reason_not_said"]
    assert _mistakes(stop, "Nc3 was a mistake. You lose a pawn.") == []
    assert _mistakes(stop, "Nc3 was a mistake, because of Nxe4.") == []
    assert _mistakes(stop, "Bc4 was stronger.") == []


def test_the_reasons_come_only_from_the_lines():
    from services.watch_session.lines import cost_reasons
    plain, better = _line("played", "Nc3", ["Nc3", "Nf6"], -300), _line("stronger", "Bc4", ["Bc4", "Bc5"], 40)

    def whys(p=None, b=None):
        return [r["why"] for r in cost_reasons({**plain, **(p or {})}, {**better, **(b or {})})]

    def ev(by, motif, **kw):
        return [{"i": 1, "san": "Nd4", "by": by, "motifs": [motif], **kw}]

    assert whys() == []
    assert whys({"ends_in_mate": True, "line_san": ["Nc3", "Qh4#"]}) == ["it allows mate: Qh4# by your opponent"]
    assert whys({"ends_in_mate": True, "line_san": ["Qh5#"]}) == []                   # the mover gives mate
    assert whys({"events": ev("other", "fork")}) == ["it lets your opponent play Nd4, a fork"]
    assert whys({"events": ev("other", "fork"), "material_for_mover": 2}) == []       # ahead all the same
    assert whys({"events": ev("other", "trapped piece", trapped=[{"piece": "queen", "square": "b2"}]),
                 "material_for_mover": 1}) == ["it lets your opponent play Nd4, which traps the queen"]
    assert whys({"events": ev("mover", "fork")}) == []
    assert whys(b={"events": ev("mover", "skewer")}) == ["Bc4 instead leads to Nd4 by you, which is a skewer"]
    assert whys({"events": ev("mover", "skewer")}, {"events": ev("mover", "skewer")}) == []   # in both lines
    assert whys(b={"material_for_mover": 3, "other_lost": ["knight"]}) == [
        "Bc4 instead leaves you with more: you take knight and lose nothing"]
    assert whys({"material_for_mover": 3}, {"material_for_mover": 3, "other_lost": ["knight"]}) == []


def test_a_looks_free_stop_gives_the_captures_reason():
    assert packet(_looks_free_stop())["why hxg5 would cost something"] == ["it allows mate: Qh7# by you"]


def test_a_looks_free_remember_line_is_checked_on_the_capture_line():
    stop = _looks_free_stop()
    ans = {"beats": [{"say": "Why didn't your opponent play hxg5?", "board": "position", "upto": 0},
                     {"say": "Suppose your opponent plays hxg5. That allows mate: Qh7#.", "board": "looks_free",
                      "upto": 2}],
           "remember": "Before you take near your king, look for a queen check: hxg5 allows mate with Qh7#."}
    checks = [c["check"] for c in code_checks(ans, stop, "white")]
    assert "mate_direction" not in checks, checks


def test_a_beat_with_no_moves_shown_is_the_stop_position():
    from services.watch_session.writer import _settle
    ans = _settle({"beats": [{"say": "Why didn't you play Rxa5?", "board": "looks_free", "upto": 0}]})
    assert ans["beats"][0]["board"] == "position"


def test_a_square_naming_the_piece_on_it_is_not_a_move():
    # 227b774d 15...Qxe7 was held for "your d5 pawn" while Nxd5 was in the facts.
    stop = _stop()                                  # lines: Nc3 Nf6 / Bc4 Bc5
    ok = {"beats": [{"say": "What would you play here?", "board": "position", "upto": 0},
                    {"say": "Then they hit your f6 knight.", "board": "position", "upto": 0}],
          "remember": "Watch your c5 bishop."}
    bad = {"beats": [{"say": "What would you play here?", "board": "position", "upto": 0},
                     {"say": "Then they hit your d4 pawn.", "board": "position", "upto": 0}],
           "remember": "Watch your d4 pawn."}
    assert not [c for c in code_checks(ok, stop, "white") if c["check"] == "move_not_in_facts"]
    assert len([c for c in code_checks(bad, stop, "white") if c["check"] == "move_not_in_facts"]) == 2


def test_taking_back_after_the_game_s_capture_is_a_trade_not_a_free_piece():
    # 227b774d: 15.Bxe7, then 15...Nxe7 was told as "takes the bishop as a free piece".
    board = chess.Board("r2q1rk1/3nBppp/p1n1p1b1/1p1p4/3P2P1/1BN2N1P/PPP2P2/R2QR1K1 b - - 0 15")
    line = [board.parse_san("Nxe7")]
    alone = walk(board, line, chess.BLACK)
    after_capture = walk(board, line, chess.BLACK, took_on=chess.E7)
    assert any("free piece" in e["motifs"] for e in alone["events"])       # what the stop used to say
    assert not any("free piece" in e["motifs"] for e in after_capture["events"])
    assert after_capture["other_lost"] == ["bishop"]                       # the capture is still counted


def test_the_packet_says_a_take_back_is_a_trade():
    stop = _stop()
    stop["branches"][1]["takes_back_on"] = "c4"
    p = packet(stop)
    line = next(v for k, v in p.items() if k.startswith("line starting Bc4"))
    assert any("it is a trade, not a piece won" in k for k in line)


def test_a_pawn_down_is_a_little_worse_not_about_level():
    # 227b774d move 21: Qf6's line ends -93 for the viewer and was told "about level".
    level = _ans(("What would you play here?", "position", 0),
                 ("After Nc3 the game is about level.", "played", 2))
    plain = _ans(("What would you play here?", "position", 0),
                 ("After Nc3 your opponent is better.", "played", 2))
    right = _ans(("What would you play here?", "position", 0),
                 ("After Nc3 your opponent is a little better.", "played", 2))
    stop = _stop(played_cp=-93)
    assert [p["check"] for p in framing_problems(level, stop)] == ["verdict_mismatch"]
    assert [p["check"] for p in framing_problems(plain, stop)] == ["verdict_mismatch"]
    assert framing_problems(right, stop) == []
    p = packet(stop)
    played = next(v for k, v in p.items() if k.startswith("line starting Nc3"))
    assert played["who is better at the end of this line"] == "your opponent is a little better"


def test_within_half_a_pawn_is_about_level_and_a_big_edge_is_not_a_little():
    assert framing_problems(_ans(("What would you play here?", "position", 0),
                                 ("It stays about level.", "played", 2)), _stop(played_cp=-40)) == []
    big = _ans(("What would you play here?", "position", 0),
               ("After Nc3 your opponent is a little better.", "played", 2))
    assert [p["check"] for p in framing_problems(big, _stop(played_cp=-300))] == ["verdict_mismatch"]
