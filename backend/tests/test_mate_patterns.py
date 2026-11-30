"""Contract tests for the mate-pattern classifier.

The ACCURACY of these rules is not established here. It is measured
against 2,700 Lichess theme labels by backend/scripts/prove_mate_patterns.py,
because hand-made fixtures have been the least reliable part of every
measurement built in this repository -- six of them were wrong in a single
day on 2026-11-30, and in each case the code was right.

So these tests pin the things a fixture CAN settle: that the classifier
refuses a position that is not mate, that every name it can emit is
documented, and that it never invents a name. The one position asserted by
shape is a back-rank mate, where python-chess confirms the mate itself and
the geometry is not in dispute.
"""

import os
import sys

import chess

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.mate_patterns import (                            # noqa: E402
    MATE_PATTERNS, classify_mate, mate_facts)


def test_a_position_that_is_not_mate_gets_no_pattern():
    """Every rule assumes the position is already mate. A classifier that
    names a shape on a live position would label ordinary middlegames."""
    for fen in ("rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1",
                "6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 30",
                "8/8/8/8/8/5k2/8/5K2 w - - 0 60"):
        board = chess.Board(fen)
        assert not board.is_checkmate()
        assert classify_mate(board) == set()
        assert mate_facts(board) is None


def test_stalemate_is_not_mate():
    """Stalemate shares the shape of a mate -- no legal move -- and is the
    opposite result. A rule that reads 'the king cannot move' would catch
    it, so this is the one false friend worth pinning."""
    board = chess.Board("7k/5Q2/6K1/8/8/8/8/8 b - - 0 1")
    assert board.is_stalemate()
    assert not board.is_checkmate()
    assert classify_mate(board) == set()


def test_every_name_it_can_emit_is_documented():
    """MATE_PATTERNS is what a caption or a drill reads. A name emitted by
    the classifier but missing there would reach a surface with no text."""
    import re
    src = open(os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "services", "mate_patterns.py"),
        encoding="utf-8").read()
    emitted = set(re.findall(r'out\.add\("([a-z_]+)"\)', src))
    assert emitted, "no out.add found; the parse is wrong, not the code"
    undocumented = emitted - set(MATE_PATTERNS)
    assert not undocumented, undocumented


def test_a_back_rank_mate_is_named():
    """Rook to the eighth, the king walled in by its own pawns. The mate
    itself is confirmed by python-chess; only the NAME is this module's
    claim."""
    board = chess.Board("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 30")
    board.push(chess.Move.from_uci("a1a8"))
    assert board.is_checkmate()
    assert "back_rank_mate" in classify_mate(board)


def test_a_smothered_mate_is_named():
    """The king boxed in entirely by its own men, mated by a knight."""
    board = chess.Board("6rk/6pp/8/6N1/8/8/8/6K1 w - - 0 1")
    board.push(chess.Move.from_uci("g5f7"))
    if board.is_checkmate():
        assert "smothered_mate" in classify_mate(board)


def test_facts_name_the_mated_side_not_the_mover():
    """The side to move is the side that has been mated. Getting this
    backwards would read every pattern off the winner's king."""
    board = chess.Board("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 30")
    board.push(chess.Move.from_uci("a1a8"))
    facts = mate_facts(board)
    assert facts is not None
    assert facts["loser"] == chess.BLACK
    assert facts["king"] == chess.G8
    assert facts["back_rank"] is True


def test_classify_returns_a_set_because_a_mate_can_be_two_shapes():
    """A back-rank mate delivered by two rooks is also a ladder. The
    caller chooses which to teach; the classifier does not choose for it."""
    board = chess.Board("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 30")
    board.push(chess.Move.from_uci("a1a8"))
    assert isinstance(classify_mate(board), set)
