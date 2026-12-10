"""The coach says why a good move is good: once for each kind, and only when true."""

import chess

from services.pwc2_good_move import good_move, good_move_for_player


def session(sans, qualities=None, **extra):
    """A game as the server stores it; the student is White unless told otherwise."""
    color = extra.pop("user_color", "white")
    board, moves, decisions = chess.Board(extra.pop("start", chess.STARTING_FEN)), [], []
    for i, san in enumerate(sans):
        move, before = board.parse_san(san), board.fen()
        mine = (board.turn == chess.WHITE) == (color == "white")
        board.push(move)
        moves.append({"move": san, "uci": move.uci(), "by": "player" if mine else "coach",
                      "fen_before": before})
        if mine:
            quality = (qualities or {}).get(i, "good")
            decisions.append({"move_key": f"{i}:{move.uci()}", "move_quality": quality,
                              "eval_valid": True})
    return {"experience_version": "unified_v1", "game_mode": "coach", "status": "active",
            "user_color": color, "current_fen": board.fen(), "move_history": moves,
            "coaching_decisions": decisions, **extra}


def said(*args, **kw):
    out = good_move_for_player(session(*args, **kw))
    return out and out["text"]


def test_the_first_three_moves_each_say_something_new():
    assert said(["e4", "e5"]) == "Your pawn takes a place in the middle, and lets your bishop out."
    assert said(["e4", "e5", "Nf3", "Nc6"]) == "Your knight comes out and looks at my pawn on e5."
    assert said(["e4", "e5", "Nf3", "Nc6", "Bc4", "Nf6"]) == "Your bishop comes out, and now you can castle."


def test_the_same_kind_is_not_said_twice():
    assert said(["e4", "e5", "d4", "exd4"]) is None
    assert said(["e4", "e5", "Nf3", "Nc6", "Nc3", "Nf6"]) is None


def test_black_hears_it_too():
    assert said(["e4", "e5", "Nf3", "Nc6", "Bc4"], user_color="black") == (
        "Your knight comes out and watches the middle of the board.")


def test_silent_after_a_move_that_was_not_good():
    for quality in ("inaccuracy", "mistake", "blunder", None):
        assert said(["e4", "e5", "Nf3", "Nc6"], {2: quality}) is None


def test_silent_without_a_real_evaluation():
    doc = session(["e4", "e5"])
    doc["coaching_decisions"][0]["eval_valid"] = False
    assert good_move_for_player(doc) is None


def test_castling():
    assert said(["e4", "e5", "Nf3", "Nc6", "Bc4", "Nf6", "O-O", "Bc5"]) == (
        "You castled, so your king is safer now.")


def test_taking_back_is_only_said_when_i_took_first():
    took = "I took something of yours, and you took back straight away."
    assert said(["e4", "d5", "Nc3", "dxe4", "Nxe4", "Nf6"]) == took
    # My pawn stepped there and took nothing.
    assert said(["e4", "d5", "exd5", "Qxd5"]) != took


def test_castling_into_a_check_is_not_praised():
    board = chess.Board("r3k2r/p4ppp/b1p1p3/q7/1b1PQB2/5N2/PPP2PPP/2KR3R b kq - 0 13")
    assert good_move(board, board.parse_san("O-O-O"), chess.Move.from_uci("e4c6")) is None


def test_a_piece_i_had_to_move():
    # 4.c3 5.d4 attacks the bishop on c5, and it goes.
    board = chess.Board("r1bqk1nr/pppp1ppp/2n5/2b1p3/2B1P3/2P2N2/PP1P1PPP/RNBQK2R w KQkq - 1 5")
    found = good_move(board, board.parse_san("b4"), chess.Move.from_uci("c5b6"))
    assert found == ("attack", "You attacked my bishop, so I moved it.")


def test_nothing_is_said_that_my_reply_made_untrue():
    # The knight looks at e5, and I take the knight's target away by moving on.
    board = chess.Board("rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2")
    found = good_move(board, board.parse_san("Nf3"), chess.Move.from_uci("d7d5"))
    assert found == ("piece_out", "Your knight comes out and looks at my pawn on e5.")
    # A bishop I simply take is not a piece that came out.
    board = chess.Board("rnbqkb1r/pppp1ppp/5n2/4p3/4P3/7N/PPPP1PPP/RNBQKB1R w KQkq - 2 3")
    assert good_move(board, board.parse_san("Ba6"), chess.Move.from_uci("b7a6")) is None


def test_a_piece_saved():
    # My pawn on d5 attacks the bishop on c4; it steps back.
    board = chess.Board("rnbqkbnr/ppp2ppp/4p3/3p4/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 0 3")
    found = good_move(board, board.parse_san("exd5"), chess.Move.from_uci("g8f6"))
    assert found and found[0] in {"saved", "won_pawn", "took_back"}
    board = chess.Board("rnbqkb1r/ppp2ppp/4pn2/3p4/2B1P3/3P1N2/PPP2PPP/RNBQK2R w KQkq - 0 4")
    found = good_move(board, board.parse_san("Bb3"), chess.Move.from_uci("f8e7"))
    assert found == ("saved", "I was attacking your bishop, and you saved it.")


def test_a_game_without_help_stays_silent():
    for extra in ({"game_mode": "play"}, {"evidence_mode": "checkpoint_unassisted"},
                  {"opening_practice": {"key": "x"}}, {"status": "completed"},
                  {"experience_version": "legacy"}):
        assert said(["e4", "e5"], **extra) is None


def test_no_words_over_another_position():
    doc = session(["e4", "e5"])
    doc["current_fen"] = chess.STARTING_FEN
    assert good_move_for_player(doc) is None


# From 103 of its sentences read against the board: thirteen were false or misleading.

def about(fen, san, reply, *more):
    board = chess.Board(fen)
    move = board.parse_san(san)
    after = board.copy()
    after.push(move)
    return good_move(board, move, after.parse_san(reply), *more)


def test_silent_about_the_move_before_when_i_have_just_taken_something():
    # I took on e5, they took back, and I have just taken their queen.
    queens = "rnbq1rk1/ppp2pbp/5np1/4p3/2P5/2N2NP1/PP2PPBP/R1BQK2R w KQ - 0 8"
    assert about(queens, "Nxe5", "Qxd1+", chess.E5) is None
    # The bishop comes out, and I take the knight beside it.
    knight = "rnbqkb1r/ppp2pp1/5n1p/3p2B1/3P4/5N2/PPP1QPPP/RN2KB1R b KQkq - 1 6"
    assert about(knight, "Be7", "Bxf6") is None


def test_nothing_is_won_when_i_take_as_much():
    # The king takes my pawn, and my rook takes one of theirs.
    assert about("8/p1p2k2/1p6/3P4/1BP5/5p2/P4Kr1/4R3 w - - 2 43", "Kxf3", "Rxa2") is None
    # I had just taken a rook; now they take a pawn, and my rook moves away.
    earlier = chess.Board("2kr4/pp1b1pRp/2p1pn1b/3pN3/3P3P/2NBP3/PPP2P2/2K4R b - - 0 17")
    now = earlier.copy()
    now.push_san("Bxg7")
    found = about(now.fen(), "Nxf7", "Rf8", chess.G7, earlier)
    assert not found[0].startswith("won") and "nothing of mine" not in found[1]


def test_a_pawn_i_take_next_wins_nothing():
    gambit = "rnbqkbnr/ppp1pppp/8/3p4/2PP4/8/PP2PPPP/RNBQKBNR b KQkq - 0 2"
    assert about(gambit, "dxc4", "e4") is None


def test_a_piece_taken_for_nothing_is_still_said():
    board = "r4rk1/pp3ppp/3bp3/5n2/4B2q/6P1/PP3P1P/R1BQ1RK1 b - - 0 16"
    assert about(board, "Qxe4", "f3") == (
        "won_bishop", "You took my bishop, and nothing of mine could take back.")


def test_a_king_out_of_check_attacks_nothing():
    # Their queen attacked mine, and the knight, before my check.
    assert about("2r1r3/3n1Rkp/pp4pN/2p1q1Q1/2Pp4/3P3P/PP4P1/R5K1 b - - 0 29", "Kh8", "Qh4") is None
    assert about("2r2rk1/pb3ppB/4pb2/1p2N3/3q4/8/PP3PPP/RQ2K2R b KQ - 0 18", "Kh8", "Nf3") is None


def test_a_piece_that_moved_and_still_hangs():
    assert about("r3r1k1/1p3p1p/pbnP1q2/6p1/QP1p4/3R3P/P4PPB/5RK1 b - - 5 23", "Ne5", "Rf3") is None


def test_saved_by_their_own_move_and_nothing_else_lost():
    # The queen gives itself up with check, and I take it.
    assert about("8/1p3Q1p/p5pk/2PP4/1P1b4/P5qb/6B1/2R2R1K w - - 1 30", "Qf4+", "Qxf4") is None
    # My bishop attacked the knight and the rook: only the knight got away.
    both = "2rr2k1/pp3ppp/2q1p3/6B1/3b2Pn/1P3P2/P3Q2P/1R3R1K b - - 2 23"
    assert about(both, "Ng6", "a3") is None


def test_castling_with_my_queen_gone():
    assert about("rnb2rk1/pp3pbp/2p2np1/4N3/2P5/6P1/PP2PPBP/R1BNK2R w KQ - 0 10", "O-O", "Nbd7") == (
        "castled", "You castled, so your rook comes closer to the middle.")
