"""Fixes from the re-rate of 18 Dec evening (chessguru_tasks\\WATCH\\luna_rating.md, "Re-rate after
the fixes"). Luna rewrote 120 stops through the new checks; these are the faults still shown, or
the true lessons still held. Positions are hand-built and checked on a real board.
"""
import chess

from services.watch_session import writer as w
from services.watch_session.false_claims import false_claims


def _checks(ps):
    return sorted({p["check"] for p in ps})


# --- fix 1: the two false claims still shown --------------------------------------------------

# White to move. The king walks f1, e1; Black's king answers f8, e8.
KINGS = "6k1/8/8/8/8/8/8/6K1 w - - 0 1"


def _kings_stop():
    return {"fen": KINGS, "is_user": True, "kinds": ["played_vs_stronger"],
            "branches": [{"label": "stronger", "san": "Kf1", "line_san": ["Kf1", "Kf8", "Ke1", "Ke8"],
                          "cp_at_end_for_mover": 0, "happened": False}]}


def _say(text):
    return {"beats": [{"say": text, "board": "stronger", "upto": 4}], "remember": ""}


def test_a_move_carried_on_by_and_then_belongs_to_the_same_side():
    # Shape of "You would answer with Be4+, giving check, and then play Kg3" (Kg3 was theirs).
    assert _checks(w.who_problems(_say("You would answer with Ke1, giving room, and then play Ke8."),
                                  _kings_stop())) == ["wrong_side_for_move"]


def test_a_new_subject_after_and_is_not_carried():
    assert w.who_problems(_say("You would answer with Ke1, and they would play Ke8."), _kings_stop()) == []
    assert w.who_problems(_say("You would answer with Ke1, and they then play Ke8."), _kings_stop()) == []
    assert w.who_problems(_say("You play Kf1 and then play Ke1."), _kings_stop()) == []


# Black to move. a6, then the white bishop goes to c5, the d7 knight takes it, and the b4 pawn takes back.
BISHOP_FOR_KNIGHT = "6k1/p2n4/8/8/1P6/4B3/8/6K1 b - - 0 1"
# The same, with no b4 pawn: the bishop on c5 is simply lost.
BISHOP_LOST = "6k1/p2n4/8/8/8/4B3/8/6K1 b - - 0 1"


def _bishop_stop(fen, line):
    return {"fen": fen, "is_user": False,
            "branches": [{"label": "played", "san": line[0], "line_san": line, "cp_at_end_for_mover": -300}]}


def _left(stop, text):
    return _checks(false_claims({"beats": [{"say": text, "board": "played", "upto": 4}], "remember": ""}, stop))


def test_a_piece_said_to_be_left_to_be_taken_when_it_was_traded_is_held():
    # Shape of "Nxc5 took your bishop, and your bxc5 took their knight. Your bishop was left where it
    # could be taken" (S04 move 15): a bishop for a knight is a trade, not a piece left.
    stop = _bishop_stop(BISHOP_FOR_KNIGHT, ["a6", "Bc5", "Nxc5", "bxc5"])
    assert chess.Board(BISHOP_FOR_KNIGHT).is_valid()
    assert _left(stop, "Nxc5 took your bishop, and your bxc5 took their knight. "
                       "Your bishop was left where it could be taken.") == ["trade_told_as_lost"]


def test_a_piece_really_left_to_be_taken_passes():
    stop = _bishop_stop(BISHOP_LOST, ["a6", "Bc5", "Nxc5"])
    assert _left(stop, "Nxc5 took your bishop. Your bishop was left where it could be taken.") == []


# --- fix 2: true lessons held by the square, board and reason checks ---------------------------

from services.watch_session.board_steps import moves_named  # noqa: E402


def _square(text, token, landed):
    m = next(x for x in w.SAN_RE.finditer(text) if x.group(0) == token)
    return w._names_a_square(text, m, set(landed))


def test_a_square_a_piece_is_heading_for_is_a_square_not_a_move():
    # Shapes from the re-rate: G-S01-32 move 12 "before your knight reaches g2", "ready for c2", "on g5 and e5".
    assert _square("Qxf4 moves their queen away before your knight reaches g2 and attacks it.", "g2", {"g2"})
    assert _square("Nxd4 gets your knight ready for c2, where it would attack their rook.", "c2", {"c2"})
    assert _square("You would also take their pawns on g5 and e5.", "e5", {"g5", "e5"})
    assert [m["san"] for m in moves_named("Nxd4 gets your knight ready for c2.")] == ["Nxd4"]
    assert [m["san"] for m in moves_named("You would also take their pawns on g5 and e5.")] == []


def test_a_pawn_move_is_still_a_move():
    assert not _square("Then you play e5, attacking the knight.", "e5", {"e5"})
    assert [m["san"] for m in moves_named("Then you play e5 and g5.")] == ["e5", "g5"]


# White: Qa4 attacks the rook on e8; Nd6 attacks the queen on f5 and the rook on e8.
TARGETS = "4r1k1/1N6/8/5q2/8/8/8/3Q2K1 w - - 0 1"
_FIELDS = {"material_for_mover": 0, "mover_lost": [], "other_lost": [], "ends_in_mate": False, "events": []}


def _targets_stop():
    return {"fen": TARGETS, "is_user": True, "ply": 0, "move_number": 1, "mover": "white",
            "kinds": ["played_vs_stronger"],
            "branches": [{"label": "played", "san": "Qa4", "line_san": ["Qa4", "Rd8"], "cp_at_end_for_mover": -100,
                          "happened": True, **_FIELDS},
                         {"label": "stronger", "san": "Nd6", "line_san": ["Nd6", "Qe6"], "cp_at_end_for_mover": 0,
                          **_FIELDS}]}


def _because(text):
    return _checks(w.reason_problems({"beats": [{"say": text, "board": "stronger", "upto": 1}], "remember": ""},
                                     _targets_stop()))


def test_attacking_a_piece_the_played_move_does_not_attack_is_a_reason():
    # Shape from the re-rate: "Nd6 was stronger because it attacks their queen on f5" (the move played attacked a rook).
    assert _because("Nd6 was stronger because it attacks their queen on f5.") == []


def test_attacking_the_same_piece_the_played_move_attacks_is_no_reason():
    assert _because("Nd6 was stronger because it attacks their rook on e8.") == ["reason_not_proved"]


def test_the_proved_reason_in_plain_words_passes(monkeypatch):
    # Shape of "That was a mistake because you lose more than you get" (the proved reason itself).
    monkeypatch.setattr(w, "_reasons", lambda stop: [
        {"why": "in its line you lose more than you get: you lose knight, and get pawn", "words": ["knight"],
         "moves": ["Qe6"]}])
    assert _because("Qa4 was a mistake because you lose more than you get.") == []
    assert _because("Qa4 was a mistake because it leaves the king open.") == ["reason_not_proved"]


# --- fix 3: "missed the chance" only when the chance wins material or mates ----------------------

QUIET = "4k3/8/8/8/8/8/8/R3K3 w - - 0 1"


def _chance_stop(material, mate=False, is_user=True):
    return {"fen": QUIET, "is_user": is_user,
            "branches": [{"label": "played", "san": "Ra2", "line_san": ["Ra2", "Kd7", "Ra7+", "Kc6"], "missed": True,
                          "cp_at_end_for_mover": -200, "material_for_mover": material, "ends_in_mate": mate,
                          "game_line_san": ["Ra2", "Kf8"]}]}


def _chance(stop, text):
    return _checks(false_claims({"beats": [{"say": text, "board": "played", "upto": 2}], "remember": ""}, stop))


def test_a_missed_chance_that_wins_nothing_is_held():
    # Shape from the re-rate: "b6, missing the chance to attack your queen with c6" (the c6 line wins nothing).
    assert _chance(_chance_stop(0), "Your opponent played Kf8, missing the chance.") == ["chance_wins_nothing"]
    # Shape of "f5 gave you a chance ... you missed it".
    assert _chance(_chance_stop(0, is_user=False),
                   "Their move gave you a chance, and you played Kf8 instead.") == ["chance_wins_nothing"]


def test_a_missed_chance_that_wins_material_or_mates_passes():
    assert _chance(_chance_stop(-1), "Your opponent played Kf8, missing the chance.") == []
    assert _chance(_chance_stop(0, mate=True), "Your opponent played Kf8, missing the chance.") == []


# --- fix 4: no Remember line when no habit is proved ---------------------------------------------

def _habit_line(label, sans, *, mat=0, cp=0, mate=False, **kw):
    return {"label": label, "san": sans[0], "line_san": list(sans), "events": [], "captures": [],
            "mover_lost": [], "other_lost": [], "material_for_mover": mat, "ends_in_mate": mate,
            "cp_at_end_for_mover": cp, **kw}


def _habit_stop(lines):
    return {"fen": QUIET, "is_user": True, "kinds": ["played_vs_stronger"], "branches": lines, "ply": 0,
            "move_number": 1, "mover": "white"}


NO_HABIT = [_habit_line("played", ["Ra2", "Kd7"], cp=-80, happened=True), _habit_line("stronger", ["Ra8+", "Kd7"], cp=-20)]


def test_the_remember_line_is_dropped_when_no_habit_is_proved():
    # Re-rate: 15 shown stops had a Remember line that only said "look at Kc4: its line ends about level".
    ans = {"beats": [{"say": "What would you play?", "board": "position", "upto": 0}],
           "remember": "Before you move, look at Ra8+: its line ends about level."}
    assert w.finish_script(ans, _habit_stop(NO_HABIT))["remember"] == ""


def test_a_saved_stop_without_a_proved_habit_is_served_without_its_remember_line():
    from services.watch_session.view import public_stop
    stop = {**_habit_stop(NO_HABIT), "script": {"beats": [{"say": "What would you play?", "board": "position",
                                                           "upto": 0}],
                                                "remember": "Before you move, look at Ra8+."}}
    assert public_stop(stop)["remember"] == ""


def test_the_remember_line_stays_when_a_habit_is_proved():
    from services.watch_session.habit import habit_to_teach
    stop = _habit_stop([_habit_line("played", ["Ra2", "Kd7"], cp=0, happened=True),
                        _habit_line("stronger", ["Rxa8", "Kd7"], mat=3, cp=300, other_lost=["knight"],
                                    captures=[{"i": 0, "san": "Rxa8", "by": "mover", "took": "knight"}])])
    assert habit_to_teach(stop) is not None
    ans = {"beats": [], "remember": "Before you settle on a move, look for a capture: here Rxa8 takes a knight."}
    assert w.finish_script(ans, stop)["remember"] == ans["remember"]



# --- fix 5: a Remember line written from the other side ------------------------------------------

from services.watch_session.lesson_checks import remember_problems  # noqa: E402

# Black (the opponent) to move; White is the viewer. Their king moves, then the white rook checks.
THEIR_MOVE = "4k3/8/8/8/8/8/8/R3K3 b - - 0 1"


def _their_stop():
    return {"fen": THEIR_MOVE, "is_user": False, "branches": [
        {"label": "played", "san": "Kd7", "line_san": ["Kd7", "Ra7+", "Kc6"], "cp_at_end_for_mover": -300,
         "material_for_mover": 0},
        {"label": "stronger", "san": "Kf7", "line_san": ["Kf7", "Ra7+", "Kg6"], "cp_at_end_for_mover": -100,
         "material_for_mover": 0}]}


def _rem(text):
    return _checks(remember_problems({"remember": text}, _their_stop()))


def test_a_remember_line_that_tells_the_viewer_to_look_for_their_move_is_held():
    # Shapes from the re-rate: "When they play Qd2, look for Bg5", "look at Ra6" (both the opponent's move).
    assert "remember_wrong_side" in _rem("When they move their king, look for Kf7: it keeps the king near.")
    assert "remember_wrong_side" in _rem("Before you move, look at Kf7.")
    # Played by both sides ("Qxe6 Qxe6" in the re-rate): the lesson means the first, theirs here.
    # Black to move takes on d4 with the queen, and the white queen takes back: Qxd4 Qxd4.
    both = {"fen": "3qk3/8/8/8/3P4/8/8/3QK3 b - - 0 1", "is_user": False, "branches": [
        {"label": "played", "san": "Kf7", "line_san": ["Kf7", "Qf3+"], "cp_at_end_for_mover": -300,
         "material_for_mover": 0},
        {"label": "stronger", "san": "Qxd4", "line_san": ["Qxd4", "Qxd4"], "cp_at_end_for_mover": -100,
         "material_for_mover": 0}]}
    assert "remember_wrong_side" in _checks(remember_problems({"remember": "Look for Qxd4."}, both))
    assert "remember_wrong_side" in _rem("When they move their king, look for a safe square: here Kf7 would "
                                        "attack the rook.")


def test_their_move_told_as_a_threat_to_the_viewer_passes():
    # "Bxg7 would win your pawn", "Qxf5 would take your bishop": the viewer's side, rightly.
    assert "remember_wrong_side" not in _rem("Before you move, check what they can do: here Kf7 would attack "
                                            "your rook.")
    assert "remember_wrong_side" not in _rem("When they move their king, look for a check: here Ra7+ would give "
                                            "check.")
    # Shape from the re-rate: "look for what they can take back: here Bxd1 would take back on d1".
    assert "remember_wrong_side" not in _rem("When they move their king, look for what they can do: here Kf7 "
                                            "would attack the rook.")
    # "h5 would lead to g4 attacking it": what follows, a threat to the viewer.
    assert "remember_wrong_side" not in _rem("When they push a pawn, look at your rook: here Kf7 would lead to "
                                            "Kg6 attacking it.")
