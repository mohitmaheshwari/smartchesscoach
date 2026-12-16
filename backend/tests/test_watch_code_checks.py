"""Code checks built from what the Sonnet checker caught (chessguru_tasks\\WATCH\\sonnet_catches.md).

Mohit, 2026-12-16: "please track all these checks that sonnet is grabbing, we would have to fix
them, sonnet would not stay for long". Each test is the shape of a real catch, on made-up positions
(student games stay on the local copy). Measured there: these checks find 14 of the 25 catches
(all 10 wrong verdicts) and flag 1 of 227 scripts that passed.
"""
from services.watch_session import writer as w

START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


def _line(label, moves, end, happened=False, **kw):
    return {"label": label, "san": moves[0], "line_san": list(moves), "cp_at_end_for_mover": end,
            "happened": happened, **kw}


def _stop(played_end=30, other_end=300, other=("d4", "d5", "c4", "e6"), played=("e4", "e5", "Nf3", "Nc6"),
          label="stronger", is_user=True, fen=START, **pkw):
    return {"ply": 0, "move_number": 1, "fen": fen, "mover": "white", "is_user": is_user,
            "kinds": ["played_vs_stronger"],
            "branches": [_line("played", played, played_end, happened=True, **pkw), _line(label, other, other_end)]}


def _say(*beats, remember=""):
    return {"beats": [{"say": b, "board": "position", "upto": 0} for b in beats], "remember": remember}


def _checks(ps):
    return [p["check"] for p in ps]


# --- checker_verdict: 10 of 10 ----------------------------------------------------------------

def test_a_move_whose_line_ends_level_is_not_called_a_mistake():
    # Shape of "You played h4, and it was a mistake." (the h4 line ends about level).
    assert _checks(w.claim_problems(_say("You played e4, and it was a mistake."), _stop())) == [
        "mistake_but_line_not_worse"]
    # "That was a mistake." names no move: it is about the move played.
    assert _checks(w.claim_problems(_say("That was a mistake."), _stop())) == ["mistake_but_line_not_worse"]


def test_punish_is_a_mistake_word_too():
    # Shape of "here Ke3 could have punished h4" (the h4 line ends level).
    assert _checks(w.claim_problems(_say("Here Nf3 could have punished e4."), _stop())) == [
        "mistake_but_line_not_worse"]


def test_a_mistake_is_fine_when_its_line_ends_worse_or_it_threw_a_win_away():
    assert w.claim_problems(_say("You played e4, and it was a mistake."), _stop(played_end=-300)) == []
    # A win thrown away to a level line (lost at least WON_AWAY) is still a mistake.
    assert w.claim_problems(_say("It was a mistake."), _stop(played_end=0, other_end=650)) == []


def test_not_a_mistake_is_never_flagged():
    assert w.claim_problems(_say("e4 was not a mistake."), _stop()) == []


def test_a_rule_for_later_games_is_not_about_this_move():
    assert w.claim_problems(_say("Good.", remember="When they make a mistake, look for d4."), _stop()) == []
    assert w.claim_problems(_say("If they blunder, punish it."), _stop()) == []


def test_the_stronger_move_must_not_end_worse_than_the_game():
    # Shape of "Suppose your opponent plays the stronger Nxf8" (its line ends worse for them).
    assert _checks(w.claim_problems(_say("Suppose you play the stronger d4."), _stop(other_end=-300))) == [
        "stronger_but_line_worse"]
    # "X was stronger than Y" is about X, the game's move here: nothing to flag.
    assert w.claim_problems(_say("e4 was stronger than d4."), _stop(other_end=-300)) == []
    assert w.claim_problems(_say("A stronger move was d4."), _stop(other_end=300)) == []


# --- checker_who: 2 of 5 -----------------------------------------------------------------------

def test_a_move_is_told_as_played_by_the_side_that_plays_it():
    # Shape of "Then they played Re8" (Re8 is the viewer's move: sides alternate from the first move).
    assert _checks(w.who_problems(_say("Then they played Nf3."), _stop())) == ["wrong_side_for_move"]
    assert w.who_problems(_say("You played e4, and they answered e5."), _stop()) == []


def test_answer_x_with_y_is_about_y():
    assert w.who_problems(_say("You would answer e5 with Nf3."), _stop()) == []
    assert w.who_problems(_say("Your opponent answered Nf3 with Nc6."), _stop()) == []


def test_the_games_real_reply_counts_for_a_missed_punishment():
    stop = _stop(played=("e4", "d5", "exd5"), missed=True, game_reply_san="e5")
    assert w.who_problems(_say("Your opponent answered e5."), stop) == []


def test_a_piece_named_as_yours_or_theirs_is_that_sides_piece_in_the_line_named():
    # Shape of "leaving their queen on c8 open" (the queen on c8 was the viewer's).
    assert _checks(w.board_word_problems(_say("After e4, their queen on d1 is safe."), _stop())) == [
        "piece_not_theirs"]
    assert w.board_word_problems(_say("After e4, your queen on d1 is safe."), _stop()) == []


# --- checker_invented: 2 of 8 ------------------------------------------------------------------

def test_a_capture_takes_on_the_square_it_lands_on():
    # Shape of "Bxf7 would take your knight on e5" (Bxf7 lands on f7).
    stop = _stop(played=("e4", "d5", "exd5", "Qxd5"))
    assert _checks(w.board_word_problems(_say("Then exd5 would take their pawn on e7."), stop)) == [
        "takes_on_wrong_square"]
    assert w.board_word_problems(_say("Then exd5 would take their pawn on d5."), stop) == []


# --- checker_happened: 0 of 2 on the real catches (see the limits) -----------------------------

def test_the_move_played_is_not_told_as_if_it_did_not_happen():
    assert _checks(w.tense_problems(_say("Here e4 would have attacked their pawn."), _stop())) == [
        "game_move_told_as_if"]
    # A consequence that did not happen is fine English: "e4 could have let them play d5".
    assert w.tense_problems(_say("Here e4 could have let them play d5."), _stop()) == []
    # A move name another line also holds may mean that line: left alone.
    assert w.tense_problems(_say("Then e4 would attack their pawn."), _stop(other=("d4", "d5", "e4", "dxe4"))) == []


def test_the_new_checks_run_inside_code_checks(monkeypatch):
    monkeypatch.setattr(w, "verify_caption", lambda *a, **k: [])
    monkeypatch.setattr(w, "board_problem", lambda stop, beats: None)
    for name in ("framing_problems", "name_problems", "mistake_problems"):
        monkeypatch.setattr(w, name, lambda ans, stop: [])
    ans = _say("What would you play here?", "You played e4, and it was a mistake.")
    assert "mistake_but_line_not_worse" in _checks(w.code_checks(ans, _stop(), "white"))
