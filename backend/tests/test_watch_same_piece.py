"""A lesson names the piece that is on the board, and nobody "gets nothing back" for what he took.

Second held-out check, 20 Dec (chessguru_tasks\\WATCH\\luna_rating.md): three false stops were
shown. Positions are hand-built and replayed on a real board.
"""
import pytest

from services.watch_session import writer as w
from services.watch_session.false_claims import false_claims
from services.watch_session.same_piece import say_who_gets_nothing
from services.watch_session.view import playable_stops

# Black to move: ...e5 dxe5 Nxe5 fxe5. The pawn on e5 attacks the knight on f6; fxe5 takes the OTHER
# knight, which came from d7 to e5.
TWO_KNIGHTS = "4k3/3np3/5n2/8/3P1P2/8/8/4K3 b - - 0 1"
LINE = ["e5", "dxe5", "Nxe5", "fxe5"]


def _stop(fen, *lines, is_user=True, **more):
    return {"fen": fen, "is_user": is_user, "ply": 0, "move_number": 1, "mover": "black", "kinds": [],
            "branches": [{"label": label, "san": line[0], "line_san": list(line), "cp_at_end_for_mover": -400,
                          **more} for label, line in lines]}


def _checks(stop, *says, remember="", board="played"):
    ans = {"beats": [{"say": s, "board": board, "upto": 1} for s in says], "remember": remember}
    return sorted({p["check"] for p in false_claims(ans, stop)})


KNIGHTS = _stop(TWO_KNIGHTS, ("played", LINE))


# --- the same piece ------------------------------------------------------------------------------

@pytest.mark.parametrize("text", [
    "Before you move, check which of your pieces they can win: here dxe5 attacked your knight, and fxe5 won it.",
    "Your opponent's dxe5 attacked your knight, then fxe5 took that knight.",
    "Here dxe5 attacked your knight, and fxe5 took your knight.",
])
def test_attacking_one_knight_and_taking_the_other_is_not_one_story(text):
    assert _checks(KNIGHTS, text) == ["attacked_one_took_another"]
    assert _checks(KNIGHTS, remember=text) == ["attacked_one_took_another"]


def test_it_in_the_next_sentence_is_the_piece_the_last_one_named():
    assert _checks(KNIGHTS, "Then dxe5 attacked your knight. Then fxe5 won it.") == ["attacked_one_took_another"]


def test_two_pieces_told_as_two_pieces_pass():
    assert _checks(KNIGHTS, "Here dxe5 attacked your knight on f6, and fxe5 took your knight on e5.") == []
    assert _checks(KNIGHTS, "Your opponent played dxe5, attacking your knight. Later, fxe5 took your knight.") == []


def test_the_piece_is_followed_when_it_moves():
    # The attacked knight steps to g4 and is taken there: one knight, one story.
    stop = _stop("4k3/4p3/5n2/8/3P4/5P2/8/4K3 b - - 0 1", ("played", ["e5", "dxe5", "Ng4", "fxg4"]))
    assert _checks(stop, remember="Here dxe5 attacked your knight, and fxg4 won it.") == []


# --- every attack and every capture --------------------------------------------------------------

def test_a_capture_must_be_of_the_piece_on_that_square():
    assert _checks(KNIGHTS, "Then fxe5 would take your knight on f6.") == ["not_that_piece"]
    assert _checks(KNIGHTS, "Then fxe5 would take your bishop.") == ["not_that_piece"]
    assert _checks(KNIGHTS, "Your opponent took your bishop with fxe5.") == ["not_that_piece"]
    assert _checks(KNIGHTS, "Then fxe5 would take your knight on e5.") == []


def test_an_attack_must_be_on_the_board():
    assert _checks(KNIGHTS, "Your opponent played dxe5, attacking your knight on d7.") == ["not_that_piece"]
    assert _checks(KNIGHTS, "Your opponent played dxe5, taking your pawn and attacking your knight on f6.") == []


def test_a_plan_must_attack_what_it_is_said_to_attack():
    say = "You played e5, getting ready to bring the knight to {} to attack their pawn on f4."
    assert _checks(KNIGHTS, say.format("d5")) == []
    assert _checks(KNIGHTS, say.format("g4")) == ["not_that_piece"]


def test_what_somebody_else_does_is_not_put_on_the_move():
    assert _checks(KNIGHTS, "So e5 was a mistake: your opponent would win your pawn and take your knight.") == []
    assert _checks(KNIGHTS, "Suppose you play Nxe5 instead of e5, attacking their king.") == []
    assert _checks(KNIGHTS, "Nxe5, taking the pawn that attacked your knight, keeps things level.") == []


# --- who gets nothing back -----------------------------------------------------------------------

LOSS = _stop("4k3/8/3p4/8/8/8/8/R3K3 w - - 0 1", ("played", ["Ra5", "Ke7", "Rd5", "Ke6", "Rxd6+", "Kxd6"]))
ROOK_GONE = _stop("4k3/8/2p5/8/8/8/8/R3K3 w - - 0 1", ("played", ["Ra5", "Ke7", "Rd5", "cxd5"]))


def test_the_side_that_took_is_never_said_to_get_nothing():
    for say in ("You give a rook, and your opponent gets nothing back.",
                "You would give a rook while they would get nothing back."):
        assert _checks(ROOK_GONE, say) == ["nothing_back_but_took"]
    assert _checks(ROOK_GONE, "You give a rook and get nothing back.") == []


@pytest.mark.parametrize("wrong, right", [
    ("You give a rook, and your opponent gets nothing back.", "You give a rook and get nothing back."),
    ("You gave a rook, and your opponent got nothing back.", "You gave a rook and got nothing back."),
    ("You would give up a rook, and your opponent would get nothing back; they would be better.",
     "You would give up a rook and get nothing back; they would be better."),
    ("You would lose a rook while they got nothing back.", "You would lose a rook and get nothing back."),
])
def test_the_words_are_put_right_and_then_pass(wrong, right):
    fixed = say_who_gets_nothing({"beats": [{"say": wrong, "board": "played", "upto": 4}], "remember": ""}, ROOK_GONE)
    assert fixed["beats"][0]["say"] == right
    assert false_claims(fixed, ROOK_GONE) == []
    assert say_who_gets_nothing(fixed, ROOK_GONE) == fixed


def test_true_words_and_a_fair_trade_are_left_alone():
    theirs = {**ROOK_GONE, "is_user": False}          # the same line, the viewer took the rook
    for stop, say in ((theirs, "Your opponent gives a rook and gets nothing back."),
                      (LOSS, "You give a rook, and your opponent gives a pawn.")):
        ans = {"beats": [{"say": say, "board": "played", "upto": 4}], "remember": ""}
        assert say_who_gets_nothing(ans, stop) == ans
        assert false_claims(ans, stop) == []


def test_a_line_where_the_giver_got_a_pawn_is_not_reworded_into_another_false_sentence():
    ans = {"beats": [{"say": "You give a rook, and your opponent gets nothing back.", "board": "played", "upto": 6}],
           "remember": ""}
    assert say_who_gets_nothing(ans, LOSS) == ans
    assert _checks(LOSS, ans["beats"][0]["say"]) == ["nothing_back_but_took"]


def test_the_writer_says_it_right_and_is_told_to():
    ans = {"beats": [{"say": "You give a rook, and your opponent gets nothing back.", "board": "played", "upto": 4}]}
    assert w.finish_script(ans, ROOK_GONE)["beats"][0]["say"] == "You give a rook and get nothing back."
    assert "never say it of the side that took it" in w.writer_system("gpt-6-luna")


def test_a_lesson_already_saved_is_put_right_when_it_is_shown():
    saved = {**ROOK_GONE, "status": "passed", "script": {"remember": "", "beats": [
        {"say": "What would you play here?", "board": "position", "upto": 0},
        {"say": "You played Ra5. You give a rook, and your opponent gets nothing back.", "board": "played", "upto": 4}]}}
    stops = playable_stops({"game_id": "g", "created_at": "t", "stops": [saved]})
    assert [b["say"] for b in stops[0]["beats"]][-1] == "You played Ra5. You give a rook and get nothing back."


# --- a chance, and starting to punish (good lessons held on 20 Dec) ------------------------------

def _missed(cp, material, game=("Ra5", "Kf8"), line=("Ra5", "Ke7", "Rd5", "cxd5")):
    stop = _stop("4k3/8/2p5/8/8/8/8/R3K3 w - - 0 1", ("played", line))
    stop["branches"][0].update(cp_at_end_for_mover=cp, material_for_mover=material, missed=True,
                               ends_in_mate=False, game_line_san=list(game), game_reply_san=game[1])
    return stop


def test_winning_a_piece_is_a_chance_even_when_the_line_ends_level():
    say = "Your opponent played Kf8, missing the chance to play Ke7."
    assert _checks(_missed(-32, -5), say) == []                     # shape of k45
    assert _checks(_missed(49, 0), say) == ["punish_not_proved"]    # shape of k43


def test_starting_to_punish_says_nothing_was_missed():
    stop = _missed(-150, 1, game=("Ra5", "Ke7", "Ra1"))
    assert _checks(stop, "You played Ra5, and your opponent answered Ke7, starting to punish it.") == []
    assert _checks(stop, "Your opponent missed the chance to punish it.") == ["punish_not_proved"]


def test_the_facts_do_not_invite_a_chance_the_check_would_hold():
    key = "what your opponent really played next in the game"
    assert "never that a chance was missed" in w._punishment_facts(_missed(49, 0)["branches"][0], True)[key]
    assert "which missed this" in w._punishment_facts(_missed(-400, -5)["branches"][0], True)[key]


def _as_the_list_reads_it(doc, paths):
    """What Mongo returns for COUNT_FIELDS: only the named fields, through lists."""
    if isinstance(doc, list):
        return [_as_the_list_reads_it(d, paths) for d in doc]
    out = {}
    for k, v in doc.items():
        below = [p[1:] for p in paths if p[0] == k and len(p) > 1]
        if [k] in paths:
            out[k] = v
        elif below and isinstance(v, (dict, list)):
            out[k] = _as_the_list_reads_it(v, below)
    return out


def test_the_watch_list_counts_the_stops_the_lesson_shows():
    """The list reads fewer fields than the lesson: every field a check needs must be among them."""
    from services.watch_session.view import COUNT_FIELDS, shown_count
    paths = [k.split(".") for k, v in COUNT_FIELDS.items() if v]
    reworded = "You give a rook, and your opponent gets nothing back."
    assert say_who_gets_nothing({"beats": [{"say": reworded, "board": "played", "upto": 4}]}, ROOK_GONE
                                )["beats"][0]["say"] != reworded
    cases = [(ROOK_GONE, reworded),
             (KNIGHTS, "Here dxe5 attacked your knight, and fxe5 won it."),
             (_missed(60, 3), "Your opponent played Kf8, which missed this chance."),
             (_missed(60, 0), "Your opponent played Kf8, which missed this chance.")]
    counts = []
    for n, (stop, say) in enumerate(cases):
        doc = {"game_id": f"count-{n}", "created_at": "x", "stops": [
            {**stop, "status": "passed", "script": {"beats": [{"say": say, "board": "played", "upto": 4}],
                                                    "remember": ""}}]}
        counts.append(len(playable_stops(doc)))
        assert shown_count(_as_the_list_reads_it(doc, paths)) == counts[-1]
    assert set(counts) == {0, 1}      # some shown, some held: the comparison means something
