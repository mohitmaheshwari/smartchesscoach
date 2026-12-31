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


# --- 31 Dec: who takes what, real threats, and the teaching position -------------
#
# From the review of SCOPE_1_4_2's paid run. The real cases (a claim that one
# side's king took a pawn that the other side's king took in the engine line, a
# talk line praising a move for meeting a mate threat that did not exist, a
# teaching position given as an id's P number) are kept as local regression
# checks outside the repo; these are made-up games with the same shapes.

def _with_line(games, ply, line):
    for row in games[0]["moves"]:
        if row["ply"] == ply:
            row["line"] = list(line)
    return games


def test_who_takes_what_in_the_printed_engine_line():
    games = _with_line(games_from(TRADE, student_white=False), 6, ["Bxc6", "dxc6"])
    right = cr.check_fact({"claim": "After 3...a6 the line has White's bishop taking on c6",
                           "game": 1, "move": 3, "evidence": ["G1:P6"]}, games)
    assert right["verdict"] != "wrong", right
    wrong = cr.check_fact({"claim": "After 3...a6 the line has Black's bishop taking on c6",
                           "game": 1, "move": 3, "evidence": ["G1:P6"]}, games)
    assert wrong["verdict"] == "wrong"
    assert "White's bishop that took on c6" in wrong["why"]


def test_who_takes_what_in_the_played_moves():
    games = games_from(TRADE)
    assert cr.check_fact({"claim": "White's bishop takes the knight on c6", "game": 1,
                          "move": 4, "evidence": ["G1:P7"]}, games)["verdict"] != "wrong"
    out = cr.check_fact({"claim": "White's queen takes the knight on c6", "game": 1,
                         "move": 4, "evidence": ["G1:P7"]}, games)
    assert out["verdict"] == "wrong" and "never takes" in out["why"]


def test_the_letter_is_held_to_who_takes_what_across_the_games():
    games = games_from(TRADE)
    assert cr.check_letter("White's bishop took on c6.", games) == []
    said = cr.check_letter("White's queen took on c6.", games)
    assert said and "never takes on c6" in said[0]["why"]


def test_arriving_on_a_square_is_not_a_pawn_move():
    assert cr.san_in("White's king reaching d4 and d5 before taking the f-pawn") == []


NO_MATE = chess.Board("6k1/5ppp/8/8/1n6/8/P4PPP/6K1 w - - 0 1")
BACK_RANK = chess.Board("3r2k1/5ppp/8/8/8/8/5PPP/6K1 w - - 0 1")


def test_a_mate_threat_must_be_real():
    said = "This keeps you safe from the immediate mate threat."
    assert "no mate threat" in cr.threat_claim_wrong(said, NO_MATE, False, True)
    assert cr.threat_claim_wrong(said, BACK_RANK, False, True) is None


def test_a_threat_to_a_piece_must_be_real():
    fork = chess.Board("6k1/8/8/8/3p4/2N1R3/8/6K1 w - - 0 1")
    assert cr.threat_claim_wrong("Black threatens your rook on e3 and your knight on c3.",
                                 fork, False, True) is None
    safe = chess.Board("6k1/8/8/8/3p4/R7/8/6K1 w - - 0 1")
    why = cr.threat_claim_wrong("Black threatens the rook on a3.", safe, False, True)
    assert why and "does not threaten the rook on a3" in why
    assert cr.threat_claim_wrong("Black threatens your rook.", safe, False, True)


def test_questions_and_no_threat_are_left_alone():
    assert cr.threat_claim_wrong("What does Black threaten?", NO_MATE, False, True) is None
    assert cr.threat_claim_wrong("There is no threat to your king.", NO_MATE, False, True) is None
    assert cr.threat_claim_wrong("If you castle, Black threatens mate.", NO_MATE, False, True) is None


def test_the_talk_is_proved_on_the_teaching_position():
    games = games_from(TRADE)
    teach = {"game": 1, "move": 5, "side": "white", "idea": "x"}
    talk = {"if_good": "Good. This keeps you safe from the mate threat."}
    said = cr.check_talk(talk, games, [], teach)
    assert any("no mate threat" in item["why"] for item in said)
    assert cr.check_talk({"if_good": "Good."}, games, [], teach) == []


def test_a_teaching_position_that_does_not_exist_is_refused():
    games = games_from(TRADE)
    wrong = cr.moment_wrong({"game": 1, "move": 9, "side": "white"}, games)
    assert wrong and "not the P number" in wrong[0]["why"]
    assert cr.moment_wrong({"game": 1, "move": 5, "side": "white"}, games) == []


def test_the_engine_line_is_only_carried_where_the_text_printed_it():
    row = games_from(TRADE)[0]["moves"][6]          # 4. Bxc6, White's move
    assert pack.printed_line({}, row, True) == []    # no engine row: nothing printed
    assert pack.printed_line({}, row, False) == []   # the opponent's move: never a line


# --- 31 Dec retest: true facts the old one-move rule refused -------------------

def test_a_fact_may_name_any_move_at_the_plies_it_cites():
    games = games_from(TRADE)
    out = cr.check_fact({"claim": "White played Bxc6 and Black took back with dxc6",
                         "game": 1, "move": 5, "evidence": ["G1:P7", "G1:P8"]}, games)
    assert out["verdict"] != "wrong", out
    out = cr.check_fact({"claim": "White played Bxc6 and then Qh5", "game": 1, "move": 5,
                         "evidence": ["G1:P7", "G1:P8"]}, games)
    assert out["verdict"] == "wrong"


def test_the_better_move_printed_at_a_cited_ply_may_be_named():
    games = games_from(TRADE)
    games[0]["moves"][6].update(better="Ba4", verdict="mistake", noted="yes")
    out = cr.check_fact({"claim": "The engine preferred Ba4 to Bxc6", "game": 1, "move": 4,
                         "evidence": ["G1:P7"]}, games)
    assert out["verdict"] != "wrong", out


def test_after_may_name_the_move_just_before_the_cited_plies():
    games = games_from(TRADE)
    out = cr.check_fact({"claim": "After a6, White took on c6 with Bxc6", "game": 1,
                         "move": 5, "evidence": ["G1:P7"]}, games)
    assert out["verdict"] != "wrong", out


def test_without_winning_is_not_a_win_claim():
    game = games_from(TRADE)[0]
    assert cr.material_claim_wrong("The game went on without White winning the bishop",
                                   game, 7) is None
    assert cr.material_claim_wrong("White won the bishop", game, 7)


def test_a_threat_to_a_pawn_beside_a_mate_that_happened_is_no_mate_threat():
    said = "You answered the pawn threat with your rook, and their queen delivered checkmate."
    assert cr.threat_claim_wrong(said, NO_MATE, False, True) is None
    assert cr.threat_claim_wrong("They had a threat of mate.", NO_MATE, False, True)


def test_a_move_called_a_mistake_must_be_one():
    games = games_from(TRADE)
    games[0]["moves"][6].update(better="Ba4", verdict="good", noted="yes")
    fact = {"claim": "4.Bxc6 was a mistake", "game": 1, "move": 4, "evidence": ["G1:P7"]}
    out = cr.check_fact(fact, games)
    assert out["verdict"] == "wrong" and "the engine called it good" in out["why"]
    games[0]["moves"][6]["verdict"] = "mistake"
    assert cr.check_fact(fact, games)["verdict"] != "wrong"
    games[0]["moves"][6]["verdict"] = "good"
    assert cr.check_fact(dict(fact, claim="4.Bxc6 was not a mistake"), games)["verdict"] != "wrong"


def test_a_bare_square_read_as_a_move_matches_a_fact_square():
    tokens = cr._fact_tokens([{"claim": "White took the pawn on d5"}])
    assert cr.unmatched("How can you keep d5 safe?", tokens) == []


# --- 31 Dec: a defence must be real, a cost must survive the exchange -----------

def _one_move_game(fen, uci, number=26):
    board = chess.Board(fen)
    move = chess.Move.from_uci(uci)
    san = board.san(move)
    after = board.copy()
    after.push(move)
    return {"game_id": "g1", "student_is_white": board.turn == chess.WHITE,
            "moves": [{"ply": 1, "move_number": number, "white": board.turn == chess.WHITE,
                       "san": san, "uci": uci, "fen_before": fen, "fen_after": after.fen()}]}


BLOCKED = "k7/8/8/8/1n6/8/P1P5/2KR4 w - - 0 1"   # the c2 pawn stands between d2 and a2
OPEN = "k7/8/8/8/1n6/8/P7/2KR4 w - - 0 1"


def test_a_guard_through_a_blocked_line_is_no_guard():
    game = _one_move_game(BLOCKED, "d1d2")
    why = cr.defence_claim_wrong("You covered the pawn with your rook.", game, [1])
    assert why and "blocked line" in why
    why = cr.defence_claim_wrong("You answered that threat with your rook.", game, [1])
    assert why and "did not answer the threat" in why


def test_a_guard_on_an_open_line_holds():
    game = _one_move_game(OPEN, "d1d2")
    assert cr.defence_claim_wrong("You covered the pawn with your rook.", game, [1]) is None
    assert cr.defence_claim_wrong("You answered that threat with your rook.", game, [1]) is None


def test_lines_about_a_move_not_played_are_left_alone():
    game = _one_move_game(BLOCKED, "d1d2")
    for said in ("Find a move that covers the pawn.", "Could your rook cover the pawn?",
                 "You moved the rook instead of covering the pawn."):
        assert cr.defence_claim_wrong(said, game, [1], past_only=True) is None


def test_a_cost_that_comes_back_in_the_exchange_is_wrong():
    game = games_from(TRADE)[0]
    why = cr.cost_claim_wrong("That capture can cost you the bishop.", game, 7)
    assert why and "lost no material" in why
    assert cr.cost_claim_wrong("It costs the bishop, but you win it back.", game, 7) is None
    assert cr.cost_claim_wrong("That move cost you the bishop.", games_from(LOSS)[0], 3) is None


def test_the_letter_cost_is_read_at_the_teaching_move():
    games = games_from(TRADE)
    teach = {"game": 1, "move": 4, "side": "white", "idea": "x"}
    said = cr.check_letter("That capture can cost you the bishop.", games, [], teach)
    assert said and "lost no material" in said[0]["why"]
    assert cr.check_letter("That capture can cost you the bishop.", games, []) == []
