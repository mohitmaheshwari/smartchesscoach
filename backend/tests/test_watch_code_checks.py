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
    for name in ("framing_problems", "name_problems", "mistake_problems", "reason_problems"):
        monkeypatch.setattr(w, name, lambda ans, stop: [])
    ans = _say("What would you play here?", "You played e4, and it was a mistake.")
    assert "mistake_but_line_not_worse" in _checks(w.code_checks(ans, _stop(), "white"))


# --- checker_invented: reasons from the closed list (reason_problems) ----------------------------

def _br(label, moves, end, mover_lost=(), other_lost=(), happened=False):
    return {"label": label, "san": moves[0], "line_san": list(moves), "cp_at_end_for_mover": end,
            "happened": happened, "events": [], "captures": [], "mover_lost": list(mover_lost),
            "other_lost": list(other_lost), "material_for_mover": 0, "ends_in_mate": False}


BISHOP_HIT = "4k3/8/p7/1B6/8/8/8/4K3 w - - 0 1"        # their pawn on a6 attacks your bishop on b5


def _rstop(fen, *branches, is_user=True):
    return {"ply": 0, "move_number": 1, "fen": fen, "mover": "white", "is_user": is_user,
            "kinds": ["played_vs_stronger"], "branches": list(branches)}


def test_a_because_must_be_a_proved_reason():
    # Shape of "Qg3+ would be stronger because it gives check" (no reason is proved here).
    stop = _rstop(START, _br("played", ["e4", "e5"], 30, happened=True), _br("stronger", ["d4", "d5"], 60))
    assert _checks(w.reason_problems(_say("d4 is stronger because it gives check."), stop)) == ["reason_not_proved"]
    assert w.reason_problems(_say("d4 is stronger, and you would be a little better."), stop) == []


def test_a_because_may_name_what_only_the_better_move_does():
    better = _br("stronger", ["Be2"], 0)
    stop = _rstop(BISHOP_HIT, _br("played", ["Ke2"], -300, happened=True), better)
    assert w.reason_problems(_say("Be2 is better because it moves your bishop out of attack."), stop) == []
    # Shape of "Be7 is best because it moves your bishop out of attack" when Bd6 did that too.
    stop = _rstop(BISHOP_HIT, _br("played", ["Bc4"], -100, happened=True), better)
    assert _checks(w.reason_problems(_say("Be2 is better because it moves your bishop out of attack."), stop)) == [
        "reason_not_proved"]


def test_a_move_only_does_what_the_facts_say_it_does():
    # Shape of "here f3 would block the attack on your pawn" (the facts say that of a later move).
    stop = _rstop(BISHOP_HIT, _br("played", ["Ke2"], -300, happened=True), _br("stronger", ["Be2"], 0))
    assert _checks(w.reason_problems(_say("Here Ke2 would block the attack."), stop)) == ["action_not_this_move"]
    assert w.reason_problems(_say("You would move your bishop out of attack with Be2."), stop) == []


def test_a_count_of_pieces_is_the_lines_count():
    # Shape of "You would give a queen and two knights, and get a pawn and a bishop back" (a queen too).
    stop = _rstop(START, _br("played", ["e4", "d5", "exd5", "Qxd5"], 0, ["pawn"], ["pawn"], happened=True),
                  _br("stronger", ["d4", "d5"], 30))
    say = _say("You would give a pawn and get a knight back.")
    say["beats"][0]["board"] = "played"
    assert _checks(w.reason_problems(say, stop)) == ["pieces_not_the_lines"]
    say["beats"][0]["say"] = "Your opponent would take back, so you would give a pawn and get a pawn back."
    assert w.reason_problems(say, stop) == []


def test_nothing_back_is_the_material_and_not_hiding_who_is_better():
    stop = _rstop(START, _br("played", ["e4", "e5"], -300, ["pawn"], [], happened=True))
    assert w.reason_problems(_say("You lose a pawn and get nothing back."), stop) == []
    # "... and your opponent gets nothing back" about that line is false_claims' to hold
    # (test_watch_same_piece.py), so it is said once.
    assert w.reason_problems(_say("You lose a pawn, and your opponent gets nothing back."), stop) == []
    # Shape of "Your opponent loses a pawn and gets nothing back" when they are better at the end.
    stop = _rstop(START, _br("played", ["e4", "e5"], -300, [], ["pawn"], happened=True))
    assert _checks(w.reason_problems(_say("Your opponent loses a pawn and gets nothing back."), stop)) == [
        "nothing_back_but_better"]
    assert w.reason_problems(_say("Your opponent loses a pawn and gets nothing back, but is still better."),
                             stop) == []


def test_that_piece_is_the_one_just_named():
    # Shape of "Bd3 protects your knight on e4, but they later took that knight with Qxd4".
    stop = _rstop(START, _br("played", ["e4", "e5"], 0, happened=True))
    assert _checks(w.reason_problems(_say("You protect your knight on e4, but they took that knight with Qxd4."),
                                     stop)) == ["that_piece_elsewhere"]
    assert w.reason_problems(_say("You protect your knight on d4, but they took that knight with Qxd4."), stop) == []


def test_the_piece_that_moves_is_the_piece_taken_next():
    # Shape of "they would move the bishop, you would take it" when the other bishop moved.
    fen = "4k3/B7/8/4p3/8/3B4/8/4K3 b - - 0 1"
    stop = _rstop(fen, _br("played", ["Kd7"], 0, happened=True),
                  _br("stronger", ["e4", "Bd4", "exd3"], 300, [], ["bishop"]))
    stop["mover"] = "black"
    assert _checks(w.reason_problems(_say("Your opponent would move the bishop, and you would take it."), stop)) == [
        "took_another_piece"]


def test_reason_checks_run_inside_code_checks(monkeypatch):
    monkeypatch.setattr(w, "verify_caption", lambda *a, **k: [])
    monkeypatch.setattr(w, "board_problem", lambda stop, beats: None)
    for name in ("framing_problems", "name_problems", "mistake_problems"):
        monkeypatch.setattr(w, name, lambda ans, stop: [])
    stop = _rstop(START, _br("played", ["e4", "e5"], 30, happened=True), _br("stronger", ["d4", "d5"], 60))
    ans = _say("What would you play here?", "d4 is stronger because it gives check.")
    assert "reason_not_proved" in _checks(w.code_checks(ans, stop, "white"))


# --- checker_who and checker_happened: the rest (when_problems) -------------------------------

def _on(say, board):
    ans = _say(say)
    ans["beats"][0]["board"] = board
    return ans


def test_a_move_really_played_is_not_told_as_here_would_have():
    # Shape of "here Nxc5 would have taken their bishop" (Nxc5 was the game's real reply).
    played = _br("played", ["e5", "Nf3"], 0, happened=True)
    played.update(missed=True, game_reply_san="d4")
    stop = _rstop(START, played, _br("best", ["c5"], 0), is_user=False)
    assert _checks(w.when_problems(_say("Here d4 would have taken their pawn."), stop)) == ["game_move_told_as_if"]
    assert w.when_problems(_say("Here Nf3 would have attacked their pawn."), stop) == []   # the chance missed
    assert w.when_problems(_say("Here d4 could have let them play c5."), stop) == []        # a result, not a move


def test_advice_to_look_for_a_move_names_a_move_the_student_plays():
    # Shape of "look for a king move that keeps things level: here Ke3" (Ke3 is the opponent's).
    stop = _rstop(START, _br("played", ["Nf3"], 0, happened=True), _br("best", ["Ke2", "Ke7"], 0), is_user=False)
    assert _checks(w.when_problems(_say("Good.", remember="When they give check, look for a king move that keeps it "
                                                          "level: here Ke2 would have kept it level."), stop)) == [
        "advice_names_their_move"]
    assert w.when_problems(_say("Good.", remember="Look for a king move that attacks your rook: here Ke2."), stop) == []


def test_a_free_piece_is_left_by_the_side_the_lines_show():
    # Shape of "When they leave a free piece, look for the capture: here Bxc1 would have taken your rook".
    best = _br("best", ["Bxc1", "Ke7"], 500)
    best["events"] = [{"i": 0, "san": "Bxc1", "by": "mover", "motifs": ["free piece"]}]
    stop = _rstop(START, _br("played", ["Nf3"], 0, happened=True), best, is_user=False)
    assert _checks(w.when_problems(_say("When they leave a free piece, look for the capture."), stop)) == [
        "wrong_side_for_move"]
    assert w.when_problems(_say("When you leave a free piece, they take it."), stop) == []


def test_after_your_king_moves_means_your_king_moved_just_before():
    # Shape of "After your king moves, you would give check with Rc4+" (it was their king).
    line = ["Ke3", "Rc6", "Nf3", "Rc3+", "Kf4", "Rc4+"]
    stop = _rstop(START, _br("played", ["Nd2"], 0, happened=True), _br("best", line, 0), is_user=False)
    assert _checks(w.when_problems(_say("After your king moves, you would give check with Rc4+."), stop)) == [
        "wrong_side_for_move"]
    assert w.when_problems(_say("After their king moves, you would give check with Rc4+."), stop) == []


def test_moves_told_as_back_to_back_leave_out_no_move_of_that_side():
    # Shape of "Suppose your opponent plays Ke4 instead of Nd2. You would play Rc6" (you play h4 first).
    stop = _rstop(START, _br("played", ["Nd2"], 0, happened=True), _br("stronger", ["Ke4", "h4", "Kf3", "Rc6"], 0),
                  is_user=False)
    assert _checks(w.when_problems(_on("Suppose your opponent plays Ke4 instead of Nd2. You would play Rc6.",
                                       "stronger"), stop)) == ["skips_moves"]
    assert w.when_problems(_on("Suppose your opponent plays Ke4. Later you would play Rc6.", "stronger"), stop) == []
    # Leaving out the other side's quiet reply is fine: "Suppose you play Nb3. Then Rd1 ..."
    stop = _rstop(START, _br("played", ["a3"], 0, happened=True), _br("stronger", ["Nb3", "h6", "Rd1"], 0))
    assert w.when_problems(_on("Suppose you play Nb3. Then Rd1 would bring your rook in.", "stronger"), stop) == []
