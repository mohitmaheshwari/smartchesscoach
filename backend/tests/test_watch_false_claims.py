"""Watch never shows a chess claim its own lines prove false (rated 18 Dec, WATCH\\luna_rating.md).

9 of 120 stops shown to students were false, all passed by the Sonnet checker:
trades told as a lost piece, "missed the chance" on lines that end worse, a
punishing move that was not legal yet, and "when THEY leave a piece" about the
viewer's own piece. Positions here are hand-built and checked on a real board.
"""
import chess

from services.watch_session.false_claims import false_claims
from services.watch_session.view import playable_stops

# White knight d5 takes the black knight on f6 (check), the g7 pawn takes it back: an even trade.
TRADE = "4k3/6p1/5n2/3N4/8/8/8/4K3 w - - 0 1"
# The black g7 pawn can take a white knight on f6 that nothing guards: a real loss.
HANGING = "4k3/6p1/5N2/8/8/8/8/4K3 b - - 0 1"
# White to move; after Ra2, Black's king can go to d7 but there is no queen to take on e6.
QUIET = "4k3/8/8/8/8/8/8/R3K3 w - - 0 1"


def _stop(fen, lines, *, is_user=True):
    return {"fen": fen, "is_user": is_user, "branches": lines}


def _checks(stop, *, beats=(), remember=""):
    return sorted({p["check"] for p in false_claims({"beats": list(beats), "remember": remember}, stop)})


# ------------------------------------------------------------- trades

def test_a_trade_told_as_a_lost_piece_is_held():
    stop = _stop(TRADE, [{"label": "played", "san": "Nxf6+", "line_san": ["Nxf6+", "gxf6"]}])
    assert _checks(stop, remember="Before you take, check whether a pawn can take it: here gxf6 would take "
                                  "your knight.") == ["trade_told_as_lost"]


def test_the_same_trade_told_as_a_trade_passes():
    stop = _stop(TRADE, [{"label": "played", "san": "Nxf6+", "line_san": ["Nxf6+", "gxf6"]}])
    assert _checks(stop, remember="Before you take, count the pieces: here gxf6 takes your knight back.") == []
    assert _checks(stop, beats=[{"say": "You take with Nxf6+, and gxf6 takes your knight.", "board": "played"}]) == []


def test_a_piece_that_is_really_left_to_be_taken_passes():
    stop = _stop(HANGING, [{"label": "best", "san": "gxf6", "line_san": ["gxf6"]}], is_user=False)
    assert _checks(stop, remember="Before you move a knight, check whether a pawn can take it: here gxf6 "
                                  "would take your knight.") == []


def test_a_take_back_on_the_first_move_counts_as_a_trade():
    stop = _stop(HANGING, [{"label": "best", "san": "gxf6", "line_san": ["gxf6"], "takes_back_on": "f6"}],
                 is_user=False)
    assert _checks(stop, remember="Before you take, check whether a pawn can take it: here gxf6 would take "
                                  "your knight.") == ["trade_told_as_lost"]


# ------------------------------------------------------------- missed chances

def _missed(cp, game_line=None):
    return [{"label": "played", "san": "Ra2", "line_san": ["Ra2", "Kd7", "Ra7+", "Kc6"], "missed": True,
             "cp_at_end_for_mover": cp, "game_line_san": game_line or ["Ra2", "Kf8"]}]


def test_a_missed_chance_on_a_line_that_does_not_end_better_for_the_punisher_is_held():
    stop = _stop(QUIET, _missed(54))
    assert _checks(stop, beats=[{"say": "Your opponent missed the chance to punish it.", "board": "played"}]) \
        == ["punish_not_proved"]


def test_a_missed_chance_on_a_line_that_ends_better_for_the_punisher_passes():
    stop = _stop(QUIET, _missed(-200))
    assert _checks(stop, beats=[{"say": "Your opponent missed the chance to punish it.", "board": "played"}]) == []


def test_nothing_was_missed_when_the_game_followed_the_punishing_reply():
    stop = _stop(QUIET, _missed(-200, game_line=["Ra2", "Kd7", "Rb2"]))
    assert _checks(stop, beats=[{"say": "Your opponent missed the chance to punish it.", "board": "played"}]) \
        == ["punish_not_proved"]


# ------------------------------------------------------------- legality

def test_a_punishing_move_that_is_not_legal_after_the_move_is_held():
    stop = _stop(QUIET, _missed(-200))
    assert _checks(stop, beats=[{"say": "Your opponent could have punished it with Qxe6+.", "board": "played"}]) \
        == ["move_not_legal_there"]


def test_a_check_sign_on_a_move_that_gives_no_check_is_held():
    stop = _stop(QUIET, _missed(-200))
    board = chess.Board(QUIET)
    board.push_san("Ra2")
    assert not board.gives_check(board.parse_san("Kd7"))
    assert _checks(stop, beats=[{"say": "Your opponent could have punished it with Kd7+.", "board": "played"}]) \
        == ["move_not_legal_there"]


def test_a_legal_punishing_move_passes():
    stop = _stop(QUIET, _missed(-200))
    assert _checks(stop, beats=[{"say": "Your opponent could have punished it with Kd7.", "board": "played"}]) == []


# ------------------------------------------------------------- whose piece

def test_when_they_leave_a_piece_about_his_own_piece_is_held():
    stop = _stop(QUIET, [])
    assert _checks(stop, remember="When they leave a piece where it can be taken, look for a capture: here "
                                  "Nxc1 would take your bishop.") == ["wrong_side"]
    assert _checks(stop, remember="When they leave a piece where it can be taken, look for a capture: here "
                                  "Nxc1 would take their bishop.") == []


# ------------------------------------------------------------- serving a saved lesson

def _saved(remember):
    return {"game_id": "g", "created_at": "t", "stops": [{
        "ply": 0, "move_number": 1, "fen": TRADE, "mover": "white", "is_user": True, "kinds": ["played_vs_stronger"],
        "status": "passed",
        "branches": [{"label": "played", "san": "Nxf6+", "line_san": ["Nxf6+", "gxf6"], "happened": True}],
        "script": {"beats": [{"say": "What would you play here?", "board": "position", "upto": 0}],
                   "remember": remember}}]}


def test_a_saved_stop_with_a_false_claim_is_not_served():
    assert playable_stops(_saved("Before you take, check whether a pawn can take it: here gxf6 would take "
                                 "your knight.")) == []


def test_a_saved_stop_without_one_is_served():
    assert len(playable_stops(_saved("Before you take, count the pieces: here gxf6 takes your knight back."))) == 1


# ------------------------------------------------------------- not held (sampled 18 Dec: 7 wrong holds in 40)

def test_a_trade_with_both_captures_told_is_not_held():
    stop = _stop(TRADE, [{"label": "played", "san": "Nxf6+", "line_san": ["Nxf6+", "gxf6"]}])
    assert _checks(stop, remember="Before you take, check whether they can take one of your pieces: here "
                                  "Nxf6+ took their knight, and gxf6 took your knight.") == []


def test_naming_the_other_capture_without_telling_it_is_still_held():
    stop = _stop(TRADE, [{"label": "played", "san": "Nxf6+", "line_san": ["Nxf6+", "gxf6"]}])
    assert _checks(stop, remember="Before you take, check whether a pawn can take it: here gxf6 would take "
                                  "your knight after Nxf6+.") == ["trade_told_as_lost"]


def test_a_recapture_lesson_is_not_held():
    # The viewer is Black: gxf6 is his, and the knight it takes is theirs.
    stop = _stop(TRADE, [{"label": "played", "san": "Nxf6+", "line_san": ["Nxf6+", "gxf6"]}], is_user=False)
    assert _checks(stop, remember="When they take your knight, look for your recapture: here gxf6 took "
                                  "their knight.") == []


def test_another_piece_doing_the_taking_is_not_pinned_on_the_named_move():
    stop = _stop(TRADE, [{"label": "played", "san": "Nxf6+", "line_san": ["Nxf6+", "gxf6"]}])
    assert _checks(stop, remember="Before you take, check: here gxf6 would lead to your rook taking their "
                                  "pawn.") == []


def test_a_could_have_played_move_inside_a_suppose_line_is_not_checked_for_legality():
    stop = _stop(QUIET, _missed(-200))
    assert _checks(stop, beats=[{"say": "If you had played Rb1, your opponent could have played Qa5.",
                                 "board": "played"}]) == []


def test_a_pawn_capture_is_not_mistaken_for_the_piece_capture_with_the_same_letters():
    # Bxc6+ bxc6: "bxc6 took their bishop" must not be read as naming Bxc6+.
    fen = "4k3/1p6/2n5/8/4B3/8/8/4K3 w - - 0 1"
    board = chess.Board(fen)
    assert board.san(board.parse_san("Bxc6+")) == "Bxc6+"
    stop = _stop(fen, [{"label": "played", "san": "Bxc6+", "line_san": ["Bxc6+", "bxc6"]}], is_user=False)
    # Called free, the take-back is still held, and Bxc6+ is not taken for the pawn's bxc6.
    assert _checks(stop, remember="When they give check with a bishop, look for a pawn that can take it: here "
                                  "bxc6 took their bishop for free.") == ["trade_told_as_lost"]
    # Plain "took their bishop" is a piece the viewer wins: no longer held (held-out 18 Dec, 5 good stops).
    assert _checks(stop, remember="When they give check with a bishop, look for a pawn that can take it: here "
                                  "bxc6 took their bishop.") == []
