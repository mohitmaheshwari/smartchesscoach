"""A piece is lost only when the best play after the move leaves them down."""
import chess

from services.line_balance import piece_lost


def fen_after(*moves):
    board = chess.Board()
    for san in moves:
        board.push_san(san)
    return board.fen()


# A real game: the knight that takes on e5 lets the bishop behind it take a rook.
FROM_A_GAME = "r2qk2r/4bppp/2n2n2/1Rp1p3/8/P2P1NP1/4PPBP/2BQ1RK1 w kq - 1 15"
BEST = ["Nxe5", "Nxe5", "Bb2", "Ned7", "Bxf6", "Bxf6", "Bxa8", "Qxa8", "Qb3", "Qc6", "Rb7", "Ke7", "Ra7"]


def test_a_piece_won_back_elsewhere_was_not_lost():
    assert piece_lost(FROM_A_GAME, BEST) is None


def test_nor_when_the_line_stops_before_it_is_won_back():
    # Bxa8 is on the board, and nothing has to be read into the future to see it.
    assert piece_lost(FROM_A_GAME, BEST[:2]) is None


def test_a_rook_given_for_a_rook_and_a_pawn_is_not_a_rook_lost():
    fen = "r2qk2r/4bppp/5n2/1Rp1n3/8/P2P2P1/4PPBP/2BQ1RK1 w kq - 0 16"
    line = ["Rxc5", "Bxc5", "Bxa8", "Qxa8", "d4", "Bd6", "dxe5", "Bxe5", "Qb3", "O-O", "Rd1", "Re8", "Bg5"]
    assert piece_lost(fen, line) is None


def test_a_queen_that_nothing_comes_back_for_was_lost():
    fen = "q3k2r/4bppp/6n1/8/3PP3/P5P1/5P1P/3Q1RK1 w k - 1 22"
    line = ["Qa4+", "Qxa4", "Re1", "O-O", "h4", "h5", "Rb1", "Kh8", "Kg2", "Qxd4", "Rb5", "Qxe4+", "Kg1"]
    assert piece_lost(fen, line) == "queen"
    assert piece_lost(fen, line[:2]) == "queen"


def test_an_even_trade_is_not_a_loss():
    fen = fen_after("e4", "e5", "Nf3", "Nc6", "Bb5", "a6")
    assert piece_lost(fen, ["Bxc6", "dxc6", "O-O"]) is None


def test_one_pawn_for_the_knight_is_still_a_knight_lost():
    fen = fen_after("e4", "e5", "Nf3", "Nc6")
    assert piece_lost(fen, ["Nxe5", "Nxe5", "d4", "Nc6"]) == "knight"


def test_the_piece_can_be_taken_later_in_the_line():
    fen = "rnb1kb1r/pppp3p/5P2/8/4B3/3P2q1/PPP5/RNBQ1K1R b kq - 0 12"
    assert piece_lost(fen, ["Bc5", "Qh5+", "Kd8", "Qxc5", "d6"], taken_at=3) == "bishop"


def test_the_opponents_piece_is_judged_the_same_way():
    fen = fen_after("e4", "e5", "Nf3")
    assert piece_lost(fen, ["Qh4", "Nxh4"]) == "queen"


def test_what_cannot_be_read_proves_nothing():
    fen = fen_after("e4", "e5")
    assert piece_lost(fen, []) is None
    assert piece_lost(fen, ["Qh5"]) is None
    assert piece_lost(fen, ["Qh5", "Qxh5"]) is None           # not a legal move
    assert piece_lost("not a board", ["Qh5", "Nc6"]) is None
    assert piece_lost(fen, ["Qh5", "Nc6"]) is None            # nothing is taken
