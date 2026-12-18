"""Fixes from the held-out check of 18 Dec night (chessguru_tasks\\WATCH\\luna_rating.md, "Held-out
check, fresh stops"). 64 fresh stops were rewritten and graded blind: one false and one invented
stop were shown, and 9 of the 14 held were good. Positions are hand-built and checked on a real board.
"""
import chess

from services.narrator_claim_verifier import verify_caption
from services.watch_session import writer as w
from services.watch_session.false_claims import false_claims
from services.watch_session.habit import habit_to_teach


def _checks(ps):
    return sorted({p["check"] for p in ps})


# --- 1. "your opponent would get nothing back" about the side whose move the line is ------------

# White to move: Qxd5 takes the loose knight on d5; Black's king answers.
LOOSE_KNIGHT = "6k1/8/8/3n4/8/8/8/3Q2K1 w - - 0 1"
_F = {"material_for_mover": 0, "events": [], "ends_in_mate": False}


def _knight_stop(is_user):
    return {"fen": LOOSE_KNIGHT, "is_user": is_user, "ply": 0, "move_number": 1, "mover": "white",
            "kinds": ["played_vs_stronger"],
            "branches": [{"label": "played", "san": "Kf1", "line_san": ["Kf1", "Kf8"], "cp_at_end_for_mover": 0,
                          "happened": True, "mover_lost": [], "other_lost": [], **_F},
                         {"label": "stronger", "san": "Qxd5", "line_san": ["Qxd5", "Kh8"],
                          "cp_at_end_for_mover": 300, "mover_lost": [], "other_lost": ["knight"], **_F}]}


def _nothing(stop, text):
    return _checks(w.reason_problems({"beats": [{"say": text, "board": "stronger", "upto": 2}], "remember": ""},
                                     stop))


def test_their_stronger_move_told_as_winning_them_nothing_is_held():
    # Shape of h10: their Qh3 wins a knight, told as "You would give a knight and your opponent would
    # get nothing back". The student is Black here, so White's Qxd5 is the opponent's move.
    assert chess.Board(LOOSE_KNIGHT).is_valid()
    assert _nothing(_knight_stop(False), "You would give a knight and your opponent would get nothing back.") \
        == ["nothing_back_but_took"]


def test_the_student_losing_a_piece_may_still_say_the_usual_words():
    # Shape of h23 / s41: the student's own losing line, "you give a pawn, and your opponent gets
    # nothing back" (meaning: you get nothing back). Still allowed.
    stop = _knight_stop(True)
    stop["is_user"] = True
    stop["branches"][1] = {**stop["branches"][1], "mover_lost": ["knight"], "other_lost": []}
    assert "nothing_back_but_took" not in _nothing(stop, "You give a knight, and your opponent gets nothing back.")


# --- 1b. the proved material reason in other words -----------------------------------------------

# Black to move: Kh8 leaves the d5 knight to Qxd5; Nf6 saves it.
KNIGHT_LEFT = "6k1/8/8/3n4/8/8/8/3Q2K1 b - - 0 1"


def _left_stop():
    return {"fen": KNIGHT_LEFT, "is_user": True, "ply": 0, "move_number": 1, "mover": "black",
            "kinds": ["played_vs_stronger"],
            "branches": [{"label": "played", "san": "Kh8", "line_san": ["Kh8", "Qxd5"], "cp_at_end_for_mover": -300,
                          "happened": True, "mover_lost": ["knight"], "other_lost": [], **_F,
                          "material_for_mover": -3},
                         {"label": "stronger", "san": "Nf6", "line_san": ["Nf6", "Kf1"], "cp_at_end_for_mover": 0,
                          "mover_lost": [], "other_lost": [], **_F}]}


def _because(text):
    return _checks(w.reason_problems({"beats": [{"say": text, "board": "played", "upto": 2}], "remember": ""},
                                     _left_stop()))


def test_the_proved_count_in_other_words_is_a_proved_reason():
    # Shape of h23: "because you lost both pieces and got nothing back" for the proved "you lose more
    # than you get: you lose knight, bishop ..., and get nothing".
    assert chess.Board(KNIGHT_LEFT).is_valid()
    assert _because("Kh8 was a mistake because you lost it and got nothing back.") == []


def test_a_count_or_side_the_reason_does_not_give_is_still_held():
    assert _because("Kh8 was a mistake because you lost it and got a pawn back.") == ["reason_not_proved"]
    assert _because("Kh8 was a mistake because your opponent got nothing.") == ["reason_not_proved"]


# --- 2. a habit claim in any beat needs a proved habit -------------------------------------------

def test_a_habit_claim_with_no_habit_proved_is_held_in_any_beat():
    # Shape of h28: "This is the piece-safety check you are working on." with no habit proved.
    ans = {"beats": [{"say": "You played Ne4.", "board": "played"},
                     {"say": "Your opponent took your knight. This is the piece-safety check you are working on.",
                      "board": "played"}], "remember": ""}
    assert [(p["beat"], p["check"]) for p in w.habit_claim_problems(ans, None)] == [(1, "habit_claim_not_proved")]
    assert w.habit_claim_problems(ans, {"habit": "Before you move: check ...", "move": "Rxg5"}) == []


# --- 3. "took their bishop" is a piece won, not a piece lost -------------------------------------

# Black to move: a6, then the white bishop goes to c5, the d7 knight takes it, the b4 pawn takes back.
BISHOP_FOR_KNIGHT = "6k1/p2n4/8/8/1P6/4B3/8/6K1 b - - 0 1"


def _trade_stop():
    # The student is Black: Nxc5 takes THEIR bishop, and bxc5 takes the knight back.
    return {"fen": BISHOP_FOR_KNIGHT, "is_user": True,
            "branches": [{"label": "played", "san": "a6", "line_san": ["a6", "Bc5", "Nxc5", "bxc5"],
                          "cp_at_end_for_mover": 0}]}


def _remember(text):
    return _checks(false_claims({"beats": [], "remember": text}, _trade_stop()))


def test_a_remember_line_that_takes_their_piece_is_not_a_piece_lost():
    # Shape of h40: "here Nxe5 took their bishop" (5 good stops held this way).
    assert chess.Board(BISHOP_FOR_KNIGHT).is_valid()
    assert _remember("When they move a bishop, look for what you can win: here Nxc5 takes their bishop.") == []


def test_calling_a_traded_piece_free_is_still_held():
    assert _remember("When they move a bishop, look for what you can win: here Nxc5 takes their bishop "
                     "for free.") == ["trade_told_as_lost"]


# --- 4. a true allowed mate ----------------------------------------------------------------------

# Black to move: Ra7 lets Rd8 mate on the back rank (f7, g7, h7 still home).
BACK_RANK = "r5k1/5ppp/8/8/8/8/5PPP/3R2K1 b - - 0 1"
_M = {"material_for_mover": 0, "mover_lost": [], "other_lost": [], "events": []}


def _mate_stop(line):
    return {"fen": BACK_RANK, "is_user": True, "ply": 0, "move_number": 1, "mover": "black",
            "kinds": ["played_vs_stronger"],
            "branches": [{"label": "played", "san": line[0], "line_san": line, "cp_at_end_for_mover": -10000,
                          "happened": True, "ends_in_mate": True, **_M},
                         {"label": "stronger", "san": "h6", "line_san": ["h6", "Kf1"], "cp_at_end_for_mover": 0,
                          "ends_in_mate": False, **_M}]}


def _is_mate(line):
    b = chess.Board(BACK_RANK)
    for san in line:
        b.push_san(san)
    return b.is_checkmate()


def test_allowed_in_the_past_tense_is_an_allowed_mate():
    # Shape of h34: "Rxf8# ... was checkmate. Nc4 allowed mate." was read as "delivered".
    assert _is_mate(["Ra7", "Rd8#"])
    facts = {"fen_before": BACK_RANK, "move_san": "Ra7", "pv_after_played": ["Rd8#"], "best_move_san": "h6",
             "pv_after_best": ["Kf1"], "is_user_move": True, "user_color": "black",
             "mate_threat_evidence": {"transition": "allowed"}}
    assert verify_caption("Rd8# was checkmate. Ra7 allowed mate.", facts, strict_v2=True) == []


def test_a_remember_line_about_an_allowed_mate_is_checked_on_the_mating_line():
    # Shape of h34 / h55: the Remember line was checked on the stronger line, where there is no mate.
    ans = {"beats": [{"say": "What would you play here?", "board": "position", "upto": 0},
                     {"say": "You played Ra7, and Rd8# was checkmate. Ra7 allowed mate.", "board": "played",
                      "upto": 2}],
           "remember": "Before you move, check whether it allows mate: here Ra7 allowed mate with Rd8#."}
    probs = w.code_checks(ans, _mate_stop(["Ra7", "Rd8#"]), "black")
    assert [p for p in probs if p["check"] == "mate_direction"] == []


def test_a_mate_some_moves_later_is_not_worded_as_what_the_move_allows():
    # Shape of h55: "Here f6 allows Rxf8, checkmate." though the mate came thirteen moves later;
    # the claim verifier holds "allows X" when X is not the next move (allows_illegal).
    line = ["Ra7", "h3", "Ra6", "Rd8#"]
    assert _is_mate(line)
    h = habit_to_teach(_mate_stop(line))
    assert h["habit"].endswith("Here after Ra7, the line ends in checkmate with Rd8.")
    assert h["board"] == "played"
    # The next move is still "allows".
    assert habit_to_teach(_mate_stop(["Ra7", "Rd8#"]))["habit"].endswith("Here Ra7 allows Rd8, checkmate.")
