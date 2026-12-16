"""Step 8, point 4 (Mohit, 2026-12-16): "Watch with Coach must become a teaching experience,
not a narrated game analysis. Select meaningful moments, including good decisions ... Avoid
21 repetitive safety lectures. Different students should learn different things."

  stop_topic      the one idea a stop teaches, from what the board proves (lines.cost_reasons)
  teach_once      a topic at most twice a game; quiet engine-only moves left out; the rest kept
  _good_finds     a good move praised only when the natural move at the student's rating fails
  more_moments    the left-out moments named at the end of the game, so nothing is hidden
  EnginePool.run  the hash is cleared before every job, so the same game gives the same stops
"""
import chess

from services.watch_session import picker, view, writer
from services.watch_session.pool import EnginePool


def _br(label, san, *, net=0, mate=False, line=None, events=(), mover_lost=(), other_lost=(), captures=()):
    return {"label": label, "san": san, "line_san": list(line or [san]), "material_for_mover": net,
            "ends_in_mate": mate, "events": list(events), "captures": list(captures),
            "mover_lost": list(mover_lost), "other_lost": list(other_lost), "happened": label == "played"}


def _stop(ply, kind="played_vs_stronger", *, is_user=True, weight=200, played=None, other=None):
    return {"ply": ply, "move_number": ply // 2 + 1, "is_user": is_user, "kinds": [kind], "weight": weight,
            "branches": [played or _br("played", "a3"), other or _br("stronger", "d4")]}


# --- the topic of a stop, from what the board proves -------------------------------------

def test_a_move_that_loses_material_is_a_safety_topic():
    bad = _br("played", "Qf5", net=-1, mover_lost=["pawn"], other_lost=[],
              captures=[{"i": 1, "san": "Nxa7", "by": "other", "took": "pawn"}])
    assert picker.stop_topic(_stop(53, played=bad)) == "safety"


def test_a_better_move_that_wins_more_is_a_missed_win():
    better = _br("stronger", "Bxe7", net=3, other_lost=["bishop"],
                 captures=[{"i": 0, "san": "Bxe7", "by": "mover", "took": "bishop"}])
    assert picker.stop_topic(_stop(99, other=better)) == "missed_win"


def test_a_line_that_allows_mate_is_a_mate_topic():
    bad = _br("played", "Qxe4", mate=True, line=["Qxe4", "Qxe1#"])
    assert picker.stop_topic(_stop(72, played=bad)) == "mate"


def test_nothing_taken_or_mated_is_a_quiet_plan_topic():
    assert picker.stop_topic(_stop(80)) == "plan"


def test_the_other_kinds_are_their_own_topic():
    assert picker.stop_topic(_stop(10, "their_gift")) == "punish"
    assert picker.stop_topic(_stop(10, "good_find")) == "good_find"
    assert picker.stop_topic(_stop(10, "looks_free")) == "looks_free"


# --- at most twice a topic -------------------------------------------------------------------

def test_a_topic_is_kept_twice_the_students_own_moves_first_then_the_costliest():
    stops = [_stop(20, weight=500, is_user=False), _stop(22, weight=150), _stop(24, weight=300),
             _stop(26, weight=200)]
    kept, over = picker.teach_once(stops)
    assert [s["ply"] for s in kept] == [24, 26]           # the student's two costliest
    assert [s["ply"] for s in over] == [20, 22]
    assert all(s["over_why"] == "topic plan already taught 2 times" for s in over)


def test_a_quiet_move_only_the_engine_plays_is_left_out():
    engine_only = _stop(36, other=_br("best", "Ne2"))
    kept, over = picker.teach_once([engine_only])
    assert kept == [] and over[0]["over_why"].startswith("a quiet move only the engine plays")


def test_opening_and_known_trap_stops_are_not_limited():
    stops = [_stop(p, "opening") for p in (4, 6, 8)]
    kept, over = picker.teach_once(stops)
    assert len(kept) == 3 and over == []


def test_pick_stops_keeps_one_stop_per_position(monkeypatch):
    rows = [{"ply": 30}, {"ply": 30}]
    monkeypatch.setattr(picker, "_candidates", lambda rows: rows)
    first = {**_stop(30, "looks_free"), "move_number": 16}
    second = {**_stop(30, "good_find"), "move_number": 16}
    out = iter([("stop", first), ("stop", second)])
    monkeypatch.setattr(picker, "_judge", lambda eng, r, game, took: next(out))
    stops, dropped = picker.pick_stops(rows, [], None)
    assert [s["kinds"] for s in stops] == [["looks_free"]] and dropped == []


# --- a good move, praised from proof -------------------------------------------------------------

def _row(ply, is_user, played, T, loss, best_cp=0):
    return {"ply": ply, "fen": chess.STARTING_FEN, "mover": "white", "is_user": is_user, "played": played,
            "T": T, "H": played, "B": played, "nat": [], "looks_free": [], "best_cp": best_cp, "loss": loss,
            "levels": [580, 980]}


def test_a_good_move_where_the_natural_move_fails_is_a_good_find():
    r = _row(55, True, "a5b7", "f6e5", {"a5b7": 0, "f6e5": 257})
    [c] = picker._good_finds([r])
    assert c["kinds"] == ["good_find"] and c["good_move"] == "f6e5" and c["good_label"] == "your_level"
    assert c["weight"] == 257 and c["took_chance"] is False


def test_no_praise_when_the_natural_move_is_the_move_played_or_fine_or_not_scored():
    assert picker._good_finds([_row(55, True, "a5b7", "a5b7", {"a5b7": 0})]) == []       # natural = played
    assert picker._good_finds([_row(55, True, "a5b7", "f6e5", {"a5b7": 0, "f6e5": 90})]) == []  # natural is fine
    assert picker._good_finds([_row(55, True, "a5b7", "f6e5", {"a5b7": 0})]) == []       # screened before T
    assert picker._good_finds([_row(55, False, "a5b7", "f6e5", {"a5b7": 0, "f6e5": 257})]) == []  # opponent
    assert picker._good_finds([_row(55, True, "a5b7", "f6e5", {"a5b7": 100, "f6e5": 400})]) == []  # not good


def test_a_good_find_right_after_their_costly_move_took_the_chance():
    their = _row(54, False, "e2e4", "e2e4", {"e2e4": 300}, best_cp=0)
    mine = _row(55, True, "a5b7", "f6e5", {"a5b7": 0, "f6e5": 400}, best_cp=300)
    [c] = picker._good_finds([their, mine])
    assert c["took_chance"] is True


def test_the_writer_is_told_the_move_played_was_good_and_the_natural_move_costs(monkeypatch):
    monkeypatch.setattr(writer, "_describe", lambda *a, **k: {"named_patterns": []})
    fen = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"
    natural = _br("your_level", "e4", net=-3, mover_lost=["knight"],
                  captures=[{"i": 1, "san": "Nxe4", "by": "other", "took": "knight"}])
    stop = {"ply": 12, "move_number": 7, "fen": fen, "mover": "white", "is_user": True, "kinds": ["good_find"],
            "took_chance": True, "their_move": {"san": "Bh6", "piece": "bishop", "to": "h6", "took": None},
            "branches": [_br("played", "d4"), natural], "trap": None}
    bad, better = writer._bad_and_better(stop)
    assert bad["san"] == "e4" and better["san"] == "d4"
    facts = writer.packet(stop)
    played = next(v for k, v in facts.items() if k.startswith("line starting d4"))
    assert any(k.startswith("this was a good move") for k in played)
    assert "and you took it" in facts["your opponent's last move"]
    assert "why e4 would cost something" in facts
    assert writer.gift_question(stop) == "Your opponent just moved their bishop to h6. Is there something here for you?"
    assert "GOOD MOVE stops" in writer.SYSTEM


# --- the moments over the limit, named at the end --------------------------------------------

def test_the_end_of_the_game_names_the_students_own_moments_over_the_limit():
    doc = {"dropped": [
        {"ply": 49, "move_number": 25, "is_user": True, "topic": "safety", "why": "topic safety already taught 2 times"},
        {"ply": 59, "move_number": 30, "is_user": True, "topic": "safety", "why": "topic safety already taught 2 times"},
        {"ply": 60, "move_number": 31, "is_user": False, "topic": "safety", "why": "topic safety already taught 2 times"},
        {"ply": 31, "move_number": 16, "is_user": True, "topic": "missed_win", "why": "topic missed_win already taught 2 times"},
        {"ply": 21, "kind": "played_vs_stronger", "why": "no verdict survives at line depth"},
    ]}
    assert view.more_moments(doc) == [
        {"topic": "safety", "words": "a piece or pawn left to be taken", "moves": [25, 30]},
        {"topic": "missed_win", "words": "a chance to win material", "moves": [16]},
    ]


# --- the same game, the same stops ---------------------------------------------------------------

def test_every_engine_job_starts_with_a_cleared_hash():
    calls = []

    class Eng:
        def configure(self, opts):
            calls.append(("configure", dict(opts)))

        def quit(self):
            pass

    pool = EnginePool([Eng()])
    try:
        assert pool.run(lambda e, x: calls.append(("job", x)) or x, 1) == 1
        assert pool.submit(lambda e, x: calls.append(("job", x)) or x, 2).result() == 2
    finally:
        pool.close()
    assert calls == [("configure", {"Clear Hash": None}), ("job", 1), ("configure", {"Clear Hash": None}), ("job", 2)]


# --- coach memory picks which moments are taught (Step 8, point 5) -------------------------------

def _forky(ply, kind="played_vs_stronger", weight=200, is_user=True, motif="fork", topic_bad=True):
    """A stop whose better line has `motif` for the mover (so the stop proves that idea)."""
    better = _br("stronger", "Nd6", net=3, other_lost=["rook"],
                 events=[{"i": 0, "san": "Nd6", "by": "mover", "motifs": [motif]}],
                 captures=[{"i": 2, "san": "Nxe8", "by": "mover", "took": "rook"}])
    return _stop(ply, kind, is_user=is_user, weight=weight, other=better)


def test_a_stop_proves_the_theme_ideas_its_lines_name():
    assert picker.stop_ideas(_forky(30)) == ["fork"]
    assert picker.stop_ideas(_forky(30, motif="free piece")) == ["hanging_piece"]
    allowed = _br("played", "Qf5", net=-5, mover_lost=["queen"],
                  events=[{"i": 1, "san": "Nd6", "by": "other", "motifs": ["fork"]}])
    assert picker.stop_ideas(_stop(31, played=allowed)) == ["fork"]          # a fork the other side gets
    assert picker.stop_ideas(_stop(32)) == []                                 # quiet: no idea


def test_without_memory_the_choice_is_the_one_the_game_gives():
    stops = [_forky(20, weight=500), _forky(22, weight=400), _forky(24, weight=100, motif="free piece")]
    plain, _ = picker.teach_once([dict(s) for s in stops])
    empty, _ = picker.teach_once([dict(s) for s in stops], {})
    assert [s["ply"] for s in plain] == [s["ply"] for s in empty] == [20, 22]


def test_an_idea_the_student_is_still_working_on_is_taught_first():
    stops = [_forky(20, weight=500), _forky(22, weight=400), _forky(24, weight=100, motif="free piece")]
    kept, over = picker.teach_once(stops, {"hanging_piece": "with_help"})
    assert [s["ply"] for s in kept] == [20, 24]          # the cheaper hanging-piece stop wins a slot
    assert [s["ply"] for s in over] == [22]


def test_an_idea_the_student_does_alone_is_shown_once_and_last():
    stops = [_forky(20, weight=500), _forky(22, weight=400), _forky(24, weight=100, motif="free piece")]
    kept, over = picker.teach_once(stops, {"fork": "solid_alone"})
    assert [s["ply"] for s in kept] == [20, 24]
    assert over[0]["ply"] == 22 and over[0]["over_why"].startswith("an idea the student already finds alone")


def test_an_alone_idea_counts_as_shown_only_when_its_stop_is_kept():
    # Ply 20 (fork, alone) loses its topic slot to two needs-work stops; ply 30's fork must still show.
    stops = [_forky(20, weight=900), _forky(22, weight=100, motif="free piece"),
             _forky(24, weight=100, motif="free piece"), _forky(30, "their_gift", weight=50)]
    kept, over = picker.teach_once(stops, {"fork": "solid_alone", "hanging_piece": "struggling"})
    assert [s["ply"] for s in kept] == [22, 24, 30]
    assert over[0]["over_why"] == "topic missed_win already taught 2 times"


