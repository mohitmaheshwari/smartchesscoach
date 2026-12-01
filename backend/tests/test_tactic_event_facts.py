"""The tactical reads, tested before anything is built on them.

Every FEN here is a legal position and every expectation was decided from
the catalogue's own "must not fire" column before the code was run. Two
of the first draft's positions had WHITE IN CHECK from a black queen on
an open long diagonal, which made every candidate move illegal and every
read return nothing -- so the positive controls are checked for being
positive (`is_check() is False`) rather than assumed.

The negative controls are the point of the file. Each one is a sentence
lifted from the catalogue:

  CG-08-06  "mere adjacency to two defended targets"
  CG-08-11  "check solely by the moving piece"
  CG-08-12  "two attackers of a non-king target"
  CG-08-19  "blocking an irrelevant line"
  CG-08-23  "any collinear pieces"
  CG-08-30  "two aligned pieces that do not cooperate on the target"
"""

import os
import sys

import chess

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import tactic_event_facts as tf                   # noqa: E402


def _named(squares):
    return sorted(chess.square_name(s) for s in squares)


def _play(fen, uci):
    board = chess.Board(fen)
    assert board.is_valid(), fen
    move = chess.Move.from_uci(uci)
    assert move in board.legal_moves, "%s is not legal in %s" % (uci, fen)
    return board, move


# ---------------------------------------------------------------------------
# a check from a line the move vacated
# ---------------------------------------------------------------------------

def test_a_vacated_line_names_the_slider_that_checks():
    """Black Nc4 steps off the e-file and the rook on e8 checks e1. The
    knight gives no check from c4, so the whole check is the discovery."""
    board, move = _play("4r2k/8/8/4n3/8/8/8/4K3 b - - 0 1", "e5c4")
    assert _named(tf.revealed_checkers(board, move)) == ["e8"]


def test_a_check_by_the_moving_piece_alone_is_not_a_discovery():
    """CG-08-11's refusal, with the slider removed and nothing else
    changed: the knight checks from d3 and there is no vacated line."""
    board, move = _play("4k3/8/8/4n3/8/8/8/4K3 b - - 0 1", "e5d3")
    assert tf.revealed_checkers(board, move) == ()


def test_two_checkers_is_a_double_check_and_one_of_them_is_the_mover():
    """The same knight to d3 WITH the rook behind it: the knight checks
    from d3 and the rook checks down the e-file it just left."""
    board, move = _play("4r2k/8/8/4n3/8/8/8/4K3 b - - 0 1", "e5d3")
    after = board.copy(stack=False)
    after.push(move)
    assert _named(tf.checking_squares(after)) == ["d3", "e8"]
    assert _named(tf.revealed_checkers(board, move)) == ["e8"]


def test_a_single_check_is_not_a_double_check():
    board, move = _play("4r2k/8/8/4n3/8/8/8/4K3 b - - 0 1", "e5c4")
    after = board.copy(stack=False)
    after.push(move)
    assert len(tf.checking_squares(after)) == 1


# ---------------------------------------------------------------------------
# a target that is touched is not a target that is won
# ---------------------------------------------------------------------------

def test_a_king_move_that_attacks_two_loose_pieces_names_both():
    board, move = _play("8/8/3n1n2/8/4K3/8/8/7k w - - 0 1", "e4e5")
    after = board.copy(stack=False)
    after.push(move)
    assert _named(tf.actionable_targets(after, move.to_square,
                                        chess.WHITE)) == ["d6", "f6"]


def test_mere_adjacency_to_two_defended_targets_names_nothing():
    """CG-08-06's refusal, as a position: the same two knights, each
    defended by a rook behind it. The king attacks both squares and can
    legally take neither, so neither is a target."""
    board, move = _play("3r1r2/8/3n1n2/8/4K3/8/8/7k w - - 0 1", "e4e5")
    after = board.copy(stack=False)
    after.push(move)
    assert tf.actionable_targets(after, move.to_square, chess.WHITE) == ()


# ---------------------------------------------------------------------------
# a line severed, and a line nobody needed
# ---------------------------------------------------------------------------

def test_a_piece_landing_between_a_guard_and_its_charge_severs_it():
    """Nd7 lands between the rook on d8 and the knight on d5 it defends,
    and the e4 pawn is attacking d5, so the defence mattered."""
    board, move = _play("k2r4/8/8/3nN3/4P3/8/8/7K w - - 0 1", "e5d7")
    got = [(chess.square_name(a), chess.square_name(b),
            chess.square_name(c)) for a, b, c in
           tf.interposed_between(board, move)]
    assert got == [("d8", "d5", "d7")]


def test_blocking_an_irrelevant_line_severs_nothing():
    """CG-08-19's refusal: the identical interposition with the e4 pawn
    removed. The guard still dies and nothing was ever attacking what it
    guarded, so there is no gain to enable."""
    board, move = _play("k2r4/8/8/3nN3/8/8/8/7K w - - 0 1", "e5d7")
    assert tf.interposed_between(board, move) == ()


# ---------------------------------------------------------------------------
# aligned and cooperating, versus merely aligned
# ---------------------------------------------------------------------------

def test_a_rook_landing_in_front_of_a_rook_on_a_target_is_a_battery():
    board, move = _play("4k3/3n4/8/8/8/8/7R/3RK3 w - - 0 1", "h2d2")
    after = board.copy(stack=False)
    after.push(move)
    got = [(chess.square_name(a), chess.square_name(b))
           for a, b in tf.aligned_battery(after, move.to_square,
                                          chess.WHITE)]
    assert got == [("d1", "d7")]


def test_two_aligned_rooks_bearing_on_nothing_are_not_a_battery():
    """CG-08-30's refusal: the same two rooks on the same open file with
    the knight moved to h7. They are aligned and they cooperate on
    nothing."""
    board, move = _play("4k3/7n/8/8/8/8/7R/3RK3 w - - 0 1", "h2d2")
    after = board.copy(stack=False)
    after.push(move)
    assert tf.aligned_battery(after, move.to_square, chess.WHITE) == ()


# ---------------------------------------------------------------------------
# constrained on one line, and on two
# ---------------------------------------------------------------------------

def test_a_piece_pinned_on_two_different_lines_reports_both():
    """Re2 pins the knight on e5 against the king on e8; the bishop on
    h2 pins the same knight against the queen on b8. Two lines, one
    piece: a cross-pin."""
    board, move = _play("1q2k3/8/8/4n3/8/8/7B/4RK2 w - - 0 1", "e1e2")
    after = board.copy(stack=False)
    after.push(move)
    lines = tf.constrained_on_lines(after, chess.E5, chess.WHITE)
    got = sorted((chess.square_name(a), chess.square_name(b))
                 for a, b in lines)
    assert got == [("e2", "e8"), ("h2", "b8")]


def test_a_piece_with_something_else_on_the_ray_is_not_constrained():
    """Sole blocker is the whole claim. With a second black piece on e6
    the rook is not looking at the knight at all."""
    board = chess.Board("1q2k3/8/8/4n3/8/4r3/7B/4RK2 w - - 0 1")
    assert board.is_valid()
    lines = tf.constrained_on_lines(board, chess.E5, chess.WHITE)
    assert [chess.square_name(a) for a, _ in lines] == ["h2"]


# ---------------------------------------------------------------------------
# promotion is a comparison, not a property
# ---------------------------------------------------------------------------

def test_every_promotion_piece_is_priced_so_a_row_can_compare_them():
    """e8=N forks the king on c7 and the queen on g7, and nothing else
    does: 1100 against the queen's 800. Underpromotion is "necessary or
    meaningfully beneficial", which cannot be read off one move."""
    board = chess.Board("8/2k1P1q1/8/8/8/8/7K/8 w - - 0 1")
    assert board.is_valid() and not board.is_check()
    priced = tf.promotion_choices(board, chess.E7, chess.E8)
    assert priced[chess.KNIGHT] == 1100
    assert priced[chess.QUEEN] == 800
    assert priced[chess.KNIGHT] > priced[chess.QUEEN]


def test_the_stalemate_case_is_visible_in_the_prices_too():
    """8/6P1/8/8/8/8/8/k1K5 w: g8=Q stalemates and g8=R wins. The prices
    are material only, so the row needs the stalemate test as well --
    this locks the position so the row's own test has a real one."""
    board = chess.Board("8/6P1/8/8/8/8/8/k1K5 w - - 0 1")
    assert board.is_valid()
    queened = board.copy()
    queened.push(chess.Move(chess.G7, chess.G8, promotion=chess.QUEEN))
    assert queened.is_stalemate()
    rooked = board.copy()
    rooked.push(chess.Move(chess.G7, chess.G8, promotion=chess.ROOK))
    assert not rooked.is_stalemate()
