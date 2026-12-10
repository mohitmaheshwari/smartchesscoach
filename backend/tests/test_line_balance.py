"""A piece is lost only when the best play after the move leaves them down."""
import chess

from services.line_balance import CANNOT_TELL, LOST, NOT_LOST, lost_or_not, piece_lost, taken_for_nothing


def fen_after(*moves):
    board = chess.Board()
    for san in moves:
        board.push_san(san)
    return board.fen()


# A real game: the knight that takes on e5 lets the bishop behind it take a rook.
FROM_A_GAME = "r2qk2r/4bppp/2n2n2/1Rp1p3/8/P2P1NP1/4PPBP/2BQ1RK1 w kq - 1 15"
BEST = ["Nxe5", "Nxe5", "Bb2", "Ned7", "Bxf6", "Bxf6", "Bxa8", "Qxa8", "Qb3", "Qc6", "Rb7", "Ke7", "Ra7"]


def test_a_piece_won_back_elsewhere_was_not_lost():
    assert lost_or_not(FROM_A_GAME, BEST) == (NOT_LOST, "knight")


def test_nor_is_it_known_when_the_line_stops_before_it_is_won_back():
    for stops in (3, 4, 5):                       # Bxa8 is there to be played
        assert lost_or_not(FROM_A_GAME, BEST[:stops]) == (CANNOT_TELL, "knight")


def test_a_rook_given_for_a_rook_and_a_pawn_is_not_a_rook_lost():
    fen = "r2qk2r/4bppp/5n2/1Rp1n3/8/P2P2P1/4PPBP/2BQ1RK1 w kq - 0 16"
    line = ["Rxc5", "Bxc5", "Bxa8", "Qxa8", "d4", "Bd6", "dxe5", "Bxe5", "Qb3", "O-O", "Rd1", "Re8", "Bg5"]
    assert piece_lost(fen, line) is None


def test_a_queen_that_nothing_comes_back_for_was_lost():
    fen = "q3k2r/4bppp/6n1/8/3PP3/P5P1/5P1P/3Q1RK1 w k - 1 22"
    line = ["Qa4+", "Qxa4", "Re1", "O-O", "h4", "h5", "Rb1", "Kh8", "Kg2", "Qxd4", "Rb5", "Qxe4+", "Kg1"]
    assert piece_lost(fen, line) == "queen"
    assert piece_lost(fen, line[:3]) == "queen"


def test_an_even_trade_is_not_a_loss():
    fen = fen_after("e4", "e5", "Nf3", "Nc6", "Bb5", "a6")
    assert piece_lost(fen, ["Bxc6", "dxc6", "O-O"]) is None


def test_one_pawn_for_the_knight_is_still_a_knight_lost():
    fen = fen_after("e4", "e5", "Nf3", "Nc6")
    assert piece_lost(fen, ["Nxe5", "Nxe5", "d4", "Nc6"]) == "knight"


def test_a_knight_for_two_pawns_is_a_knight_lost():
    fen = "r1bqk1nr/pppp1ppp/2n5/4p3/1bB1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 4 4"
    line = ["Nxe5", "Nxe5", "a3", "Be7", "Bb3", "d5", "Qe2", "Nc6", "Bxd5", "Nf6", "Bxc6+", "bxc6", "Nc3"]
    assert piece_lost(fen, line) == "knight"


def test_a_rook_for_a_bishop_and_a_pawn_gone_is_not_a_rook_lost():
    # Rxd5 cxd5 takes the rook for the bishop it took, and a pawn goes later.
    fen = "3r2k1/p4p1p/2p3p1/3b4/8/P5P1/5P1P/3R2K1 w - - 0 1"
    line = ["Rxd5", "cxd5", "Kf1", "Rc8", "Ke2", "Rc2+", "Kd3", "Rxf2", "Kd4", "Rxh2"]
    assert lost_or_not(fen, line) == (NOT_LOST, "rook")


def test_two_knights_traded_and_a_pawn_gone_is_not_a_knight_lost():
    fen = fen_after("e4", "e5", "Nf3", "Nc6", "Nc3", "Nf6")
    line = ["Nd5", "Nxd5", "exd5", "Nd4", "Nxd4", "exd4", "Qe2+", "Qe7"]
    assert lost_or_not(fen, line) == (NOT_LOST, "knight")


def test_a_trade_is_a_trade_whatever_is_given_up_next():
    fen = "r5kr/pp2bn2/2p1N1b1/q2pn1p1/4p2p/1BN4P/PPP2PPB/R2Q1RK1 w - - 0 20"
    line = ["Bxe5", "Nxe5", "Bxd5", "cxd5", "Nxd5", "Kf7", "b4", "Qa6", "Nec7"]
    assert lost_or_not(fen, line) == (NOT_LOST, "bishop")


def test_a_piece_there_for_the_taking():
    loose = fen_after("e4", "e5", "Nf3")
    assert taken_for_nothing(loose, ["Qh4", "Nxh4"]) == "queen"
    assert taken_for_nothing(fen_after("e4", "e5", "Nf3", "Nc6", "Bb5", "a6"), ["Bxc6"]) is None
    # A pawn to be had for it is not the knight back.
    pawn_back = "r1bqkb1r/pppppp1p/3n1np1/2P5/1P1Q1P2/8/P2PP1PP/RNB1KBNR w KQkq - 3 9"
    assert taken_for_nothing(pawn_back, ["cxd6"]) == "knight"
    # They took a bishop first, and this only takes it back.
    trade = fen_after("e4", "e5", "Nf3", "Nc6", "Bb5", "a6", "Bxc6")
    assert taken_for_nothing(trade, ["dxc6", "Nxe5"]) is None
    assert taken_for_nothing(trade, ["nonsense"]) is None


def test_the_piece_can_be_taken_later_in_the_line():
    fen = "rnb1kb1r/pppp3p/5P2/8/4B3/3P2q1/PPP5/RNBQ1K1R b kq - 0 12"
    assert piece_lost(fen, ["Bc5", "Qh5+", "Kd8", "Qxc5", "h6", "Nc3"], taken_at=3) == "bishop"


def test_the_opponents_piece_is_judged_the_same_way():
    fen = fen_after("e4", "e5", "Nf3")
    assert piece_lost(fen, ["Qh4", "Nxh4", "Nc6"]) == "queen"


def test_what_cannot_be_read_proves_nothing():
    fen = fen_after("e4", "e5")
    assert piece_lost(fen, []) is None
    assert piece_lost(fen, ["Qh5"]) is None
    assert piece_lost(fen, ["Qh5", "Qxh5"]) is None           # not a legal move
    assert piece_lost("not a board", ["Qh5", "Nc6"]) is None
    assert piece_lost(fen, ["Qh5", "Nc6", "Nf3"]) is None     # nothing is taken


def test_the_move_itself_can_be_the_capture():
    """A free piece the student could have taken: the side judged is the
    opponent, whose piece it is."""
    fen = fen_after("e4", "e5", "Nf3", "Qh4")
    assert lost_or_not(fen, ["Nxh4", "Nc6", "Nf3"], taken_at=0) == (LOST, "queen")
    guarded = fen_after("e4", "e5", "Nf3", "Nc6", "Bb5", "a6")
    assert lost_or_not(guarded, ["Bxc6", "dxc6", "O-O"], taken_at=0) == (NOT_LOST, "knight")


def test_not_lost_and_not_known_are_two_answers():
    fen = fen_after("e4", "e5", "Qh5", "Nc6")
    assert lost_or_not(fen, ["Qxe5+", "Nxe5"]) == (CANNOT_TELL, None)   # nothing after it
    assert lost_or_not(fen, []) == (CANNOT_TELL, None)
    mate = fen_after("e4", "e5", "Bc4", "Nc6", "Qh5", "Nd4")
    line = ["Bxf7+", "Ke7", "Qxe5#"]
    assert lost_or_not(mate, line, taken_at=2) == (CANNOT_TELL, None)
    back_rank = "6k1/5ppp/8/8/8/8/r4PPP/1R1Q2K1 w - - 0 1"
    assert lost_or_not(back_rank, ["h3", "Ra1", "Qd8#"], taken_at=1)[0] == CANNOT_TELL
    given = "r5k1/5ppp/8/8/8/8/5PPP/R2R2K1 w - - 0 1"
    assert lost_or_not(given, ["Rxa8#", "h6"], taken_at=0)[0] == CANNOT_TELL
    queen_for_mate = "3q2k1/5ppp/8/8/8/8/3Q1PPP/3R2K1 w - - 0 1"
    assert lost_or_not(queen_for_mate, ["Qxd8#"], taken_at=0)[0] == CANNOT_TELL
