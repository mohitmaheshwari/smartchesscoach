"""The structure reads, tested before anything is built on them.

Nineteen pawn-structure detectors will read these, so an error here
becomes nineteen wrong detectors. Each case is a position whose answer
can be checked by eye from the FEN.
"""

import os
import sys

import chess

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services import pawn_structure_facts as psf                # noqa: E402


def _names(squares):
    return sorted(chess.square_name(s) for s in squares)


# ---------------------------------------------------------------------------
# doubled, isolated, islands
# ---------------------------------------------------------------------------

def test_doubled_pawns_names_both_pawns_on_the_file():
    b = chess.Board("4k3/8/8/8/8/3P4/3P4/4K3 w - - 0 1")
    assert _names(psf.doubled_pawns(b, chess.WHITE)) == ["d2", "d3"]


def test_doubled_pawns_is_empty_with_one_per_file():
    b = chess.Board("4k3/8/8/8/8/3P4/2P5/4K3 w - - 0 1")
    assert psf.doubled_pawns(b, chess.WHITE) == set()


def test_isolated_needs_both_adjacent_files_empty():
    b = chess.Board("4k3/8/8/8/8/2P1P3/8/4K3 w - - 0 1")
    # c3 and e3: the d-file is empty, so neither has a neighbour
    assert _names(psf.isolated_pawns(b, chess.WHITE)) == ["c3", "e3"]
    b2 = chess.Board("4k3/8/8/8/8/2PPP3/8/4K3 w - - 0 1")
    assert psf.isolated_pawns(b2, chess.WHITE) == set()


def test_pawn_islands_counts_groups_of_consecutive_files():
    b = chess.Board("4k3/8/8/8/8/P1PP3P/8/4K3 w - - 0 1")
    # a, then c+d, then h: three groups
    assert psf.pawn_islands(b, chess.WHITE) == 3
    assert psf.pawn_islands(b, chess.BLACK) == 0


# ---------------------------------------------------------------------------
# passed and backward
# ---------------------------------------------------------------------------

def test_passed_pawn_requires_adjacent_files_clear_ahead():
    b = chess.Board("4k3/8/1p6/8/P7/8/8/4K3 w - - 0 1")
    # a4 is not passed: the b6 pawn can step down to b5 and stop it
    assert psf.passed_pawns(b, chess.WHITE) == set()
    b2 = chess.Board("4k3/8/7p/8/P7/8/8/4K3 w - - 0 1")
    assert _names(psf.passed_pawns(b2, chess.WHITE)) == ["a4"]


def test_a_pawn_behind_its_neighbours_on_a_shut_file_is_not_backward():
    """The catalogue excludes "any pawn behind neighbors": if the opponent
    still has a pawn on the file, nothing will ever line up against it."""
    b = chess.Board("4k3/8/3p4/8/2P1P3/3P4/8/4K3 w - - 0 1")
    # d3 lags behind c4 and e4, but Black has a pawn on d6
    assert psf.backward_pawns(b, chess.WHITE) == set()


def test_a_lagging_pawn_that_cannot_step_out_safely_is_backward():
    b = chess.Board("4k3/8/8/3r4/2P1P3/3P4/8/4K3 w - - 0 1")
    # d3 lags, the d-file is open for Black, and d4 is covered by the rook
    assert _names(psf.backward_pawns(b, chess.WHITE)) == ["d3"]


def test_a_lagging_pawn_that_can_step_out_safely_is_not_backward():
    b = chess.Board("4k3/8/8/8/2P1P3/3P4/8/4K3 w - - 0 1")
    assert psf.backward_pawns(b, chess.WHITE) == set()


# ---------------------------------------------------------------------------
# hanging pawns
# ---------------------------------------------------------------------------

def test_hanging_pair_is_the_classic_c_and_d_abreast():
    b = chess.Board("4k3/pp3ppp/8/8/2PP4/8/P4PPP/4K3 w - - 0 1")
    pair = psf.hanging_pawn_pair(b, chess.WHITE)
    assert pair is not None
    assert _names(pair) == ["c4", "d4"]


def test_two_adjacent_pawns_with_a_neighbour_are_not_hanging():
    """Excluded in the row's own words: "any two adjacent pawns"."""
    b = chess.Board("4k3/pp3ppp/8/8/1PPP4/8/P4PPP/4K3 w - - 0 1")
    assert psf.hanging_pawn_pair(b, chess.WHITE) is None


def test_pawns_not_abreast_are_not_hanging():
    b = chess.Board("4k3/pp3ppp/8/2P5/3P4/8/P4PPP/4K3 w - - 0 1")
    assert psf.hanging_pawn_pair(b, chess.WHITE) is None


# ---------------------------------------------------------------------------
# chains, tension, wings, centre
# ---------------------------------------------------------------------------

def test_a_chain_is_returned_base_first():
    b = chess.Board("4k3/8/4P3/3P4/2P5/8/8/4K3 w - - 0 1")
    chains = psf.pawn_chains(b, chess.WHITE)
    assert len(chains) == 1
    assert _names(chains[0]) == ["c4", "d5", "e6"]
    assert chess.square_name(chains[0][0]) == "c4"      # the base


def test_pawns_side_by_side_are_not_a_chain():
    b = chess.Board("4k3/8/8/8/2PPP3/8/8/4K3 w - - 0 1")
    assert psf.pawn_chains(b, chess.WHITE) == []


def test_tension_is_a_pair_that_can_take_each_other():
    b = chess.Board("4k3/8/8/3p4/4P3/8/8/4K3 w - - 0 1")
    tension = psf.pawn_tension(b)
    assert len(tension) == 1
    assert _names(list(tension)[0]) == ["d5", "e4"]


def test_no_tension_when_the_pawns_are_head_on():
    b = chess.Board("4k3/8/8/3p4/3P4/8/8/4K3 w - - 0 1")
    assert psf.pawn_tension(b) == set()


def test_wing_counts_split_at_the_c_and_f_files():
    b = chess.Board("4k3/8/8/8/8/P1P2P1P/8/4K3 w - - 0 1")
    assert psf.wing_counts(b, chess.WHITE) == {"queenside": 2,
                                               "kingside": 2}


def test_centre_is_closed_when_the_central_pawns_are_head_on():
    b = chess.Board("rnbqkbnr/ppp2ppp/8/3pp3/3PP3/8/PPP2PPP/RNBQKBNR w - - 0 1")
    assert psf.centre_state(b) == "closed"


def test_centre_is_open_with_no_d_or_e_pawns():
    b = chess.Board("rnbqkbnr/ppp2ppp/8/8/8/8/PPP2PPP/RNBQKBNR w - - 0 1")
    assert psf.centre_state(b) == "open"


# ---------------------------------------------------------------------------
# the shield, and what makes a square a hole
# ---------------------------------------------------------------------------

def test_king_shield_is_none_while_the_king_is_central():
    b = chess.Board("4k3/pppppppp/8/8/8/8/PPPPPPPP/4K3 w - - 0 1")
    assert psf.king_shield(b, chess.WHITE) is None


def test_king_shield_is_the_pawns_on_the_castled_wing():
    b = chess.Board("4k3/pppppppp/8/8/8/8/PPPPPPPP/5RK1 w - - 0 1")
    assert _names(psf.king_shield(b, chess.WHITE)) == ["f2", "g2", "h2"]


def test_a_square_a_pawn_can_still_cover_is_not_a_hole():
    b = chess.Board("4k3/8/8/8/8/8/5P2/4K3 w - - 0 1")
    # g3: the f2 pawn is still behind it and can reach f3 later... no:
    # covering g3 needs a pawn on f2 or h2, and f2 is exactly that
    assert psf.never_guardable(b, chess.G3, chess.WHITE) is False


def test_a_square_no_pawn_can_come_back_to_is_a_hole():
    b = chess.Board("4k3/8/8/8/5P2/8/8/4K3 w - - 0 1")
    # g3 needs a pawn on f2 or h2; the f-pawn is past it and cannot return
    assert psf.never_guardable(b, chess.G3, chess.WHITE) is True


# ---------------------------------------------------------------------------
# the shared gate
# ---------------------------------------------------------------------------

def test_a_recapture_is_not_discretionary():
    b = chess.Board(
        "rnbqkbnr/pppp1ppp/8/4p3/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 0 2")
    b.push_san("d4")
    b.push_san("exd4")
    d = psf.discretion(b, b.parse_san("Qxd4"))
    assert d["recapture"] is True
    assert d["discretionary"] is False


def test_a_free_choice_is_discretionary():
    b = chess.Board(
        "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1")
    d = psf.discretion(b, b.parse_san("e4"))
    assert d["discretionary"] is True
    assert d["forced"] is False
    assert d["non_pawn_alternatives"] == 4        # the four knight moves


def test_a_single_legal_move_is_forced():
    b = chess.Board("4k3/8/8/8/8/8/5PPP/6K1 w - - 0 1")
    b2 = chess.Board("3r2k1/p4pp1/1p2p2p/2p5/6N1/4Q1P1/PPP2P1P/4K2q w - - 1 30")
    d = psf.discretion(b2, b2.parse_san("Ke2"))
    assert d["forced"] is True
    assert d["discretionary"] is False
    assert b.legal_moves.count() > 1             # control: b is not forced


def test_consequence_is_false_when_nobody_can_reach_the_square():
    """`consequence` asks about THIS move, not eventually: a square four
    king moves away is not a square the opponent can get to."""
    b = chess.Board("4k3/8/8/8/8/8/5P2/4K3 w - - 0 1")
    assert psf.consequence(b, {chess.D7}, chess.BLACK)["any"] is True
    assert psf.consequence(b, {chess.A8}, chess.BLACK)["any"] is False
    assert psf.consequence(b, {chess.A1}, chess.BLACK)["any"] is False


def test_consequence_asks_about_the_named_side_not_the_side_to_move():
    """White is to move in this FEN, so `legal_moves` is White's. Asking
    what BLACK can reach has to hand Black the move first, or the answer
    is about the wrong player."""
    b = chess.Board("4k3/8/8/8/8/8/5P2/4K3 w - - 0 1")
    assert psf.consequence(b, {chess.D7}, chess.BLACK)["any"] is True
    # d1 is a white king move, and no black man can go there
    assert psf.consequence(b, {chess.D1}, chess.BLACK)["any"] is False
    assert psf.consequence(b, {chess.D1}, chess.WHITE)["any"] is True
