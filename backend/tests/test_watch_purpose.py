"""Why each move of a Watch line is played, proved on the board (scope section 15)."""
import chess

from services.watch_session.purpose import line_purposes_san, move_purpose

# 48317aec stop 1, move 12 (Mohit's screenshot, 2026-12-09): White to move.
PIRC = "r1bq1rk1/pp2ppbp/3p2p1/2n5/2B2B2/5N2/PPP2PPP/R2QR1K1 w - - 2 12"


def _texts(fen, line, user):
    return [p and p["text"] for p in line_purposes_san(fen, line.split(), user)]


def test_the_screenshot_line_says_what_a6_is_for_and_why_the_bishop_steps_away():
    t = _texts(PIRC, "c3 a6 Qd2 Bg4 Be2 Re8", chess.WHITE)
    assert t[0] == "blocking the attack on your pawn on b2"
    assert t[1] == "getting ready to push the pawn to b5, where it would attack your bishop on c4"
    assert t[4] == "moving your bishop away before the pawn comes to b5 and hits it"
    assert t[2] is None and t[5] is None          # nothing proved: nothing said


def test_a_reason_is_said_for_the_side_watching_as_their_and_your():
    t = _texts(PIRC, "c3 a6 Qd2 Bg4 Be2 Re8", chess.BLACK)
    assert t[1] == "getting ready to push the pawn to b5, where it would attack their bishop on c4"
    assert t[3] == "bringing your bishop into the game"


def test_a_next_move_is_said_as_a_square_never_as_a_move_name():
    t = _texts(PIRC, "c3 a6 Qd2 Bg4 Be2 Re8", chess.WHITE)
    assert "b5" in t[1] and " b5," in t[1] and "to b5" in t[1]


def test_getting_ready_is_said_only_when_the_line_answers_it():
    # a6 with no later bishop move and no b5 in the line: no claim.
    t = _texts(PIRC, "c3 a6 Qd2", chess.WHITE)
    assert t[1] is None


def test_an_attack_on_an_unguarded_piece_is_named():
    t = _texts(chess.STARTING_FEN, "e4 e5 Nf3", chess.WHITE)
    assert t == [None, None, "attacking their pawn on e5"]


def test_check_is_named_when_nothing_bigger_is_proved():
    b = chess.Board("4k3/8/8/8/8/8/8/R3K3 w - - 0 1")
    p = move_purpose(b, chess.Move.from_uci("a1a8"), chess.WHITE)
    assert p["kind"] == "check"


def test_a_pin_to_a_defended_piece_worth_no_more_than_the_pinner_is_not_a_pin():
    # White queen a4, black pawn a7, black rook a8 guarded by the king: no pin claimed.
    b = chess.Board("rk6/p7/8/8/8/8/8/Q3K3 w - - 0 1")
    b.remove_piece_at(chess.A4)
    p = move_purpose(b, chess.Move.from_uci("a1a4"), chess.WHITE)
    assert p is None or p["kind"] != "pins"


def test_a_pin_to_the_king_is_named():
    b = chess.Board("4k3/4n3/8/8/8/8/3K4/7R w - - 0 1")
    p = move_purpose(b, chess.Move.from_uci("h1e1"), chess.WHITE)
    assert p["kind"] == "pins" and p["text"] == "pinning their knight on e7 to their king"


# e61fceff stop 2, move 8: White to move, the viewer is Black.
E61 = "r1b1k1nr/ppp2pQ1/2np4/2bNp2p/2B1P3/8/PPPP1qPP/R1BK2NR w kq - 0 8"


def test_getting_ready_for_a_move_the_line_then_plays_and_running_after_it_lands():
    t = _texts(E61, "Nf3 Bg4 Rf1 Qxg2", chess.BLACK)
    assert t[0] == "getting ready to bring the rook to f1, where it would attack your queen on f2"
    assert t[2] == "attacking your queen on f2"
    assert t[3] == "moving your queen out of attack"      # the rook already came: not "before it comes"


# Step 6, F3: the outpost words appear only when the outpost prover fires.
# Sveshnikov Sicilian after 9...gxf6, White to move: 10.Nd5 is the textbook outpost.
SVESHNIKOV = "r1bqkb1r/5p1p/p1np1p2/1p2p3/4P3/N1N5/PPP2PPP/R2QKB1R w KQkq - 0 10"
OUTPOST_WORDS = "where no pawn can chase it away"


def test_a_knight_on_an_outpost_is_named():
    assert _texts(SVESHNIKOV, "Nd5", chess.WHITE) == ["moving your knight to d5, " + OUTPOST_WORDS]
    assert _texts(SVESHNIKOV, "Nd5", chess.BLACK) == ["moving their knight to d5, " + OUTPOST_WORDS]


def _edit(fen, put=(), remove=(), move_number=None):
    b = chess.Board(fen)
    for sq, piece in put:
        b.set_piece_at(sq, piece)
    for sq in remove:
        b.remove_piece_at(sq)
    if move_number is not None:
        b.fullmove_number = move_number
    return b.fen()


def test_no_outpost_words_when_a_pawn_could_still_chase_the_knight():
    fen = _edit(SVESHNIKOV, put=[(chess.C7, chess.Piece(chess.PAWN, chess.BLACK))])
    assert OUTPOST_WORDS not in str(_texts(fen, "Nd5", chess.WHITE))


def test_no_outpost_words_when_no_pawn_of_ours_holds_the_square():
    fen = _edit(SVESHNIKOV, remove=[chess.E4])
    assert OUTPOST_WORDS not in str(_texts(fen, "Nd5", chess.WHITE))


def test_no_outpost_words_outside_what_the_graded_detector_covers():
    # Same board at move 5: the board check alone would say yes, but the detector
    # that was graded only covers the middlegame, so nothing is said.
    from services.caption_concept_sentences import p_knight_outpost
    fen = _edit(SVESHNIKOV, move_number=5)
    b = chess.Board(fen)
    assert p_knight_outpost(b, b.parse_san("Nd5"), chess.WHITE)
    assert OUTPOST_WORDS not in str(_texts(fen, "Nd5", chess.WHITE))


def test_a_knight_move_that_is_no_outpost_never_gets_the_words():
    for fen, line in ((chess.STARTING_FEN, "e4 e5 Nf3 Nc6 Nc3 Nf6"), (PIRC, "c3 a6 Qd2 Bg4 Be2 Re8")):
        assert OUTPOST_WORDS not in str(_texts(fen, line, chess.WHITE))


def test_the_writer_gets_the_outpost_only_on_a_lines_first_move_and_the_verifier_backs_it():
    from services.narrator_claim_verifier import verify_caption
    from services.watch_session.writer import _why_rows

    first = _why_rows(SVESHNIKOV, {"line_san": ["Nd5", "Bg7"]}, True)
    assert first and first[0] == "Nd5 by you: moving your knight to d5, " + OUTPOST_WORDS
    # Two moves in, the same knight jump is not handed to the writer.
    later = _why_rows(SVESHNIKOV, {"line_san": ["Bd3", "Bg7", "Nd5"]}, True)
    assert OUTPOST_WORDS not in str(later)

    facts = {"fen_before": SVESHNIKOV, "move_san": "Nd5", "pv_after_played": ["Bg7"],
             "best_move_san": "Nd5", "pv_after_best": ["Bg7"], "is_user_move": True, "user_color": "white"}
    said = "Nd5 moves your knight to d5, " + OUTPOST_WORDS + "."
    assert not [x for x in verify_caption(said, facts, strict_v2=True) if x.get("check") == "outpost"]


def test_a_knight_on_the_rim_is_no_outpost():
    # Board check: a white knight on b5, held by the a4 pawn, no black a- or c-pawn left.
    fen = "r1bqkb1r/5p1p/3p1n2/4p3/P3P3/2N5/1PP2PPP/R1BQKB1R w KQkq - 0 10"
    from services.caption_concept_sentences import p_knight_outpost
    b = chess.Board(fen)
    assert p_knight_outpost(b, b.parse_san("Nb5"), chess.WHITE)
    assert OUTPOST_WORDS not in str(_texts(fen, "Nb5", chess.WHITE))
