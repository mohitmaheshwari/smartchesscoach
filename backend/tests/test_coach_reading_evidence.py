"""The coach reading's evidence check (SCOPE_1_4_2 change 4) and the pack's ids.

Made-up games only. The case that started it, from the 30 Dec test: "11...Re6
let White take the rook" passed a token check while 12.Rxe6 Bxe6 was a trade.
"""
import chess

from services import coach_game_pack as pack
from services import coach_reading as cr

TRADE = "1. e4 e5 2. Nf3 Nc6 3. Bb5 a6 4. Bxc6 dxc6 5. d3 Bd6"
LOSS = "1. e4 e5 2. Ba6 bxa6 3. d3 d6"


def games_from(pgn, student_white=True, observations=None):
    moves = pack._clock_pairs(pgn, 0)
    return [{
        "game_id": "g1",
        "moves": [{"move_number": m["move_number"], "white": m["white"], "san": m["san"],
                   "uci": m["uci"], "fen_before": m["fen_before"], "ply": m["ply"],
                   "fen_after": m["fen_after"]} for m in moves],
        "student_is_white": student_white,
        "evidence": pack.evidence_for(1, moves, observations, student_white),
    }]


def test_every_id_printed_in_the_pack_is_in_the_evidence_and_back():
    moves = pack._clock_pairs(TRADE, 0)
    text = pack.game_text({"game": {"user_color": "white"}}, None, number=1, moves=moves)
    import re
    printed = set(re.findall(r"\bG1:P\d+(?:\.\d+|\.opp)?\b", text))
    assert printed == set(pack.evidence_for(1, moves, [], True))
    assert "[G1:P7] 4. Bxc6" in text


def test_a_trade_called_a_loss_is_wrong():
    out = cr.check_fact({"claim": "4.Bxc6 lost the bishop", "game": 1, "move": 4,
                         "evidence": ["G1:P7"]}, games_from(TRADE))
    assert out["verdict"] == "wrong" and "whole exchange" in out["why"]


def test_a_real_loss_is_right():
    out = cr.check_fact({"claim": "2.Ba6 lost the bishop", "game": 1, "move": 2,
                         "evidence": ["G1:P3"]}, games_from(LOSS))
    assert out["verdict"] == "right"


def test_a_could_claim_is_not_read_as_an_event():
    out = cr.check_fact({"claim": "After 4.Bxc6 White could lose the bishop", "game": 1, "move": 4,
                         "evidence": ["G1:P7"]}, games_from(TRADE))
    assert out["verdict"] != "wrong"


def test_a_fact_with_no_id_or_an_unknown_id_is_wrong():
    games = games_from(TRADE)
    assert cr.check_fact({"claim": "4.Bxc6 took the knight", "game": 1, "move": 4},
                         games)["verdict"] == "wrong"
    assert cr.check_fact({"claim": "4.Bxc6 took the knight", "game": 1, "move": 4,
                          "evidence": ["G1:P99"]}, games)["verdict"] == "wrong"
    assert cr.check_fact({"claim": "4.Bxc6 took the knight", "game": 1, "move": 4,
                          "evidence": ["G2:P7"]}, games)["verdict"] == "wrong"


def test_a_square_in_no_cited_fact_is_wrong():
    out = cr.check_fact({"claim": "4.Bxc6 took the knight on c6 and eyed h7", "game": 1, "move": 4,
                         "evidence": ["G1:P7"]}, games_from(TRADE))
    assert out["verdict"] == "wrong" and "h7" in out["why"]


def test_an_attack_that_is_not_on_the_board_is_wrong():
    out = cr.check_fact({"claim": "After 4.Bxc6 the bishop on c6 attacks the rook on h8",
                         "game": 1, "move": 4, "evidence": ["G1:P7"]}, games_from(TRADE))
    assert out["verdict"] == "wrong"


def test_a_line_that_cannot_be_played_is_found():
    board = chess.Board()
    assert cr._unplayable_line("then e4 e5 Nf3", [board]) is None
    assert cr._unplayable_line("then e4 Nf3 Ke2", [board]) == "e4 Nf3 Ke2"


def test_a_claim_about_the_mind_is_never_right():
    out = cr.check_fact({"claim": "4.Bxc6 was played because White thought the bishop was safe",
                         "game": 1, "move": 4, "evidence": ["G1:P7"]}, games_from(TRADE))
    assert out["verdict"] == "unverified"
    # A thought that also states a material event is still held to the board:
    # stricter on purpose -- a refused fact costs a retry, a wrong one reaches him.
    out = cr.check_fact({"claim": "4.Bxc6 was played because White thought it won a pawn",
                         "game": 1, "move": 4, "evidence": ["G1:P7"]}, games_from(TRADE))
    assert out["verdict"] == "wrong"


def test_a_colour_names_a_piece_not_the_opponent():
    # "Black's" in a true fact about a Black student's own move used to be refused.
    games = games_from(TRADE, student_white=False)
    out = cr.check_fact({"claim": "After 4...dxc6 Black's pawn took back on c6", "game": 1,
                         "move": 4, "evidence": ["G1:P8"]}, games)
    assert out["verdict"] == "right"
    wrong = cr.check_fact({"claim": "White played dxc6", "game": 1, "move": 4,
                           "evidence": ["G1:P8"]}, games)
    assert wrong["verdict"] == "wrong"


def test_the_letter_is_held_to_the_same_material_rule():
    assert cr.check_letter("4.Bxc6 lost the bishop.", games_from(TRADE), [])
    assert not cr.check_letter("2.Ba6 lost the bishop.", games_from(LOSS), [])


def test_a_pack_without_ids_is_checked_as_before():
    games = games_from(TRADE)
    games[0].pop("evidence")
    out = cr.check_fact({"claim": "4.Bxc6 took the knight", "game": 1, "move": 4}, games)
    assert out["verdict"] == "right"


def test_the_opponents_move_carries_its_note_for_either_colour():
    moves = pack._clock_pairs(TRADE, 0)
    as_black = [{"move_number": 4, "color": "black",
                 "opponent_previous": {"move_san": "Bxc6", "blundered": True}}]
    assert pack.opponent_notes(as_black, moves, False) == {
        7: "Our records: the engine calls this a blunder by White."}
    as_white = [{"move_number": 5, "color": "white",
                 "opponent_previous": {"move_san": "dxc6", "created_threat": True,
                                       "threat_squares": ["e4"]}}]
    assert pack.opponent_notes(as_white, moves, True) == {
        8: "Our records: it made a new threat on e4."}
    wrong_san = [{"move_number": 4, "color": "black",
                  "opponent_previous": {"move_san": "Nf3", "blundered": True}}]
    assert pack.opponent_notes(wrong_san, moves, False) == {}


def test_a_list_of_squares_after_on_is_squares_not_pawn_moves():
    # The first paid run: "captured pawns on c4, a2 and h4" was refused as the
    # pawn move a2. A pawn move written on its own is still read as a move.
    assert cr.san_in("Black's bishop captured pawns on c4, a2 and h4") == []
    assert cr.san_in("then a4 and h4 were played") == ["a4", "h4"]
