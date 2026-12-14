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
    assert note["text"] == "You put your knight on d4, where they could not win it."


def test_the_praise_never_says_a_takeable_piece_could_not_be_taken():
    for row in (LEFT_TO_BE_TAKEN, COSTS_THEM):
        text = build_strength_note("kept_piece_safe", _with_stored_fact(row))["text"]
        assert "could not be taken" not in text


def test_the_picker_asks_only_for_squares_where_taking_costs_them():
    selector = dict(STRENGTH_KINDS)["kept_piece_safe"]
    assert selector["destination_safety_exact.reason"] == "exchange_is_safe"


# Release 79's line, "where taking it would have cost them", was not what the
# proof says. "exchange_is_safe" means taking wins them nothing: often an even
# trade, and after a capture they may well take back.
# 13.Nc3: Black's knight on d5 can take it, and b2 or the queen takes back.
EVEN_TRADE = {"fen_before": "r1bq1rk1/ppppnpbp/6p1/2PnP3/3P4/1Q6/PP3PPP/RNB1K2R w KQ - 1 13",
              "move_uci": "b1c3", "move_san": "Nc3", "cp_loss": 0}
# 18.Bxd8: the bishop takes the queen; Rxd8 takes the bishop back.
QUEEN_FOR_BISHOP = {"fen_before": "1rbq1rk1/p2p1pbp/2nQ2p1/1pP1P1B1/3P4/8/PP3PPP/R3K2R w KQ - 3 18",
                    "move_uci": "g5d8", "move_san": "Bxd8", "cp_loss": 0}
# 15.Nxd5 (same game, two moves later): knight for knight, and c6 or the
# knight on e7 takes back.
KNIGHT_FOR_KNIGHT = {"fen_before": "r1bq1rk1/p2pnpbp/2p3p1/1pPnP1B1/3P4/1QN5/PP3PPP/R3K2R w KQ - 0 15",
                     "move_uci": "c3d5", "move_san": "Nxd5", "cp_loss": 0}
# 4.Bxc6: a bishop for a knight, and dxc6 takes back.
BISHOP_FOR_KNIGHT = {"fen_before": "r1bqkbnr/1ppp1ppp/p1n5/1B2p3/4P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 0 4",
                     "move_uci": "b5c6", "move_san": "Bxc6", "cp_loss": 0}


def _text(row):
    return build_strength_note("kept_piece_safe", _with_stored_fact(row))["text"]


def test_an_even_trade_is_said_as_could_not_win_it():
    assert _text(EVEN_TRADE) == "You put your knight on c3, where they could not win it."


def test_a_capture_is_said_by_what_it_took():
    assert _text(QUEEN_FOR_BISHOP) == ("You took their queen with Bxd8, "
                                       "and taking back does not win them anything.")
    assert _text(BISHOP_FOR_KNIGHT) == ("You took their knight with Bxc6, "
                                    "and taking back does not win them anything.")


def test_every_line_is_true_on_its_board():
    # Checked by the exchange itself, not by the detector that chose the line.
    import chess
    from services.caption_facts import legal_exchange_gain

    worth = {1: 100, 2: 300, 3: 300, 4: 500, 5: 900}
    for row in (COSTS_THEM, EVEN_TRADE, QUEEN_FOR_BISHOP, KNIGHT_FOR_KNIGHT, BISHOP_FOR_KNIGHT):
        board = chess.Board(row["fen_before"])
        move = chess.Move.from_uci(row["move_uci"])
        took = worth.get(board.piece_type_at(move.to_square) or 0, 0)
        board.push(move)
        back = max(0, legal_exchange_gain(board, move.to_square, board.turn))
        text = _text(row)
        assert text, row["move_san"]
        assert "would have cost them" not in text
        if took:
            assert text.startswith("You took their") and back <= took, row["move_san"]
        else:
            assert text.endswith("where they could not win it.") and back == 0, row["move_san"]
