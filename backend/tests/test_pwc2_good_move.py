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
    assert found == ("attack", "You attacked my bishop, so I had to move it.")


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
    assert found and found[0] in {"saved", "won", "took_back"}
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
