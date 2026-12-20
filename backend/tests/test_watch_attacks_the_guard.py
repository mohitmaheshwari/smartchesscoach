"""Watch tells the lesson the board shows: attack the guard, the hidden piece, take with the attacked piece.

Mohit's Watch stop, 18 Dec (S01, move 11): he played Nxe5, Bxe5 was stronger.
After Nxe5 Nh5 the f6 knight had been blocking Black's g7 bishop; moving it put
that bishop onto the e5 knight, whose only guard was the f4 bishop, and Nh5
attacks that bishop. Watch was told only "attacking your bishop on f4". It was
also told nothing about Bxe5 except "moving your bishop out of attack", and in
the played line it counted White a pawn up where the engine says Black is
better, so it said White came out ahead.

Every position here is hand-built and was checked on a real board.
"""
import chess

from services.watch_session.purpose import attacks_the_guard, line_purposes_san
from services.watch_session.writer import _describe, material_is_not_the_result

# Black to move. White's knight on e5 is guarded only by the bishop on f4; Black's
# knight on f6 blocks the g7 bishop. Nh5 attacks the bishop and opens the bishop.
GUARD = "6k1/6b1/5n2/4N3/5B2/8/8/4K3 b - - 0 1"


def test_moving_the_blocker_onto_the_guard_is_told_as_one_idea():
    (p,) = line_purposes_san(GUARD, ["Nh5"], chess.WHITE)
    assert p["kind"] == "attacks_the_guard"
    assert p["text"] == ("attacking your bishop on f4, the only guard of your knight now on e5, "
                         "and opening their bishop on g7 onto that knight")


def test_the_facts_are_read_off_the_board():
    before = chess.Board(GUARD)
    mv = before.parse_san("Nh5")
    after = before.copy()
    after.push(mv)
    found = attacks_the_guard(before, after, mv)
    assert found == {"guard": chess.F4, "target": chess.E5, "slider": chess.G7}
    assert chess.E5 not in before.attacks(chess.G7) and chess.E5 in after.attacks(chess.G7)
    assert list(after.attackers(chess.WHITE, chess.E5)) == [chess.F4]


def test_a_second_guard_means_no_such_claim():
    # A white pawn on d4 also guards e5: attacking the bishop no longer leaves the knight alone.
    (p,) = line_purposes_san("6k1/6b1/5n2/4N3/3P1B2/8/8/4K3 b - - 0 1", ["Nh5"], chess.WHITE)
    assert p["kind"] != "attacks_the_guard"


def test_a_queen_guarding_a_knight_is_just_an_attacked_queen():
    (p,) = line_purposes_san("6k1/6b1/5n2/4N3/5Q2/8/8/4K3 b - - 0 1", ["Nh5"], chess.WHITE)
    assert p["kind"] == "attacks" and "queen on f4" in p["text"]


def test_no_hidden_piece_means_no_claim():
    # Without the g7 bishop nothing is uncovered: it is a plain attack on the bishop.
    (p,) = line_purposes_san("6k1/8/5n2/4N3/5B2/8/8/4K3 b - - 0 1", ["Nh5"], chess.WHITE)
    assert p["kind"] == "attacks" and p["text"] == "attacking your bishop on f4"


def test_taking_with_the_attacked_piece_says_it_took_the_attacker():
    # The pawn on e5 attacks the bishop on f4. Bxe5 escapes and removes it in one move.
    (p,) = line_purposes_san("6k1/8/8/4p3/5B2/8/8/4K3 w - - 0 1", ["Bxe5"], chess.WHITE)
    assert p["text"] == "moving your bishop out of attack by taking the pawn that attacked it"


def test_a_plain_retreat_is_still_a_plain_retreat():
    (p,) = line_purposes_san("6k1/8/8/4p3/5B2/8/8/4K3 w - - 0 1", ["Bc1"], chess.WHITE)
    assert p["text"] == "moving your bishop out of attack"


# ---------------------------------------------------- material is not the result

def _line(material, cp):
    return {"line_san": ["Nxe5"], "events": [], "mover_lost": ["bishop"], "other_lost": ["pawn", "knight"],
            "captures": [], "ends_in_mate": False, "material_for_mover": material, "cp_at_end_for_mover": cp}


def test_more_material_with_a_worse_position_is_said_not_to_be_the_result():
    fact = material_is_not_the_result(_line(1, -125), True)
    assert fact.startswith("the pieces lost in this line are not the result: you have more material")
    assert "your opponent is the one who is better" in fact
    assert _describe(_line(1, -125), True)["material is not the result"] == fact


def test_no_fact_when_the_count_and_the_engine_agree_or_it_is_level():
    assert material_is_not_the_result(_line(1, 125), True) is None
    assert material_is_not_the_result(_line(1, -30), True) is None      # about level
    assert material_is_not_the_result(_line(0, -300), True) is None     # no material either way
    assert "material is not the result" not in _describe(_line(1, 125), True)


def test_it_is_said_from_the_viewers_side():
    fact = material_is_not_the_result(_line(1, -125), False)
    assert "your opponent has more material" in fact and "you are the one who is better" in fact
