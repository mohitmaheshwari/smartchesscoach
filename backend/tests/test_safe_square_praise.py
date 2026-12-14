"""Praise for keeping a piece safe says only what the board proves.

Tester, 14 Dec: "You put your rook on c7 where it could not be taken." White's
rook on h7 took it. The detector behind this praise only judges squares the
opponent CAN take on, so "could not be taken" was false every time; and its
"move_not_costly" branch also covers a piece simply left to be taken.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.caption_pipeline import build_strength_note  # noqa: E402
from services.destination_safety_detector import derive_destination_safety_exact  # noqa: E402
from services.objective_practice import STRENGTH_KINDS  # noqa: E402

# Black's rook goes to c7; White's rook on h7 can take it and nothing takes back.
LEFT_TO_BE_TAKEN = {"fen_before": "6k1/7R/8/8/8/8/2r5/6K1 b - - 0 1",
                    "move_uci": "c2c7", "move_san": "Rc7", "cp_loss": 0}
# Black's knight goes to d4; White's queen can take it, and the pawn on e5
# takes the queen back.
COSTS_THEM = {"fen_before": "6k1/8/2n5/4p3/8/8/8/3Q2K1 b - - 0 1",
              "move_uci": "c6d4", "move_san": "Nd4", "cp_loss": 0}


def _with_stored_fact(row):
    return dict(row, destination_safety_exact=derive_destination_safety_exact(row))


def test_a_piece_left_to_be_taken_is_never_praised():
    row = _with_stored_fact(LEFT_TO_BE_TAKEN)
    # The stored fact calls it "handled": that is how it reached the student.
    assert row["destination_safety_exact"]["outcome"] == "handled"
    assert row["destination_safety_exact"]["reason"] == "move_not_costly"
    note = build_strength_note("kept_piece_safe", row)
    assert note["text"] == "" and not note["verified"]
    assert note["violations"][0]["check"] == "not_safe_on_board"


def test_a_stored_fact_is_not_trusted_over_the_board():
    row = dict(LEFT_TO_BE_TAKEN, destination_safety_exact={
        "outcome": "handled", "reason": "exchange_is_safe",
        "moved_piece": "rook", "destination": "c7"})
    assert build_strength_note("kept_piece_safe", row)["text"] == ""


def test_a_square_where_taking_costs_them_is_praised_truly():
    note = build_strength_note("kept_piece_safe", _with_stored_fact(COSTS_THEM))
    assert note["verified"], note
    assert note["text"] == "You put your knight on d4, where taking it would have cost them."


def test_the_praise_never_says_a_takeable_piece_could_not_be_taken():
    for row in (LEFT_TO_BE_TAKEN, COSTS_THEM):
        text = build_strength_note("kept_piece_safe", _with_stored_fact(row))["text"]
        assert "could not be taken" not in text


def test_the_picker_asks_only_for_squares_where_taking_costs_them():
    selector = dict(STRENGTH_KINDS)["kept_piece_safe"]
    assert selector["destination_safety_exact.reason"] == "exchange_is_safe"
