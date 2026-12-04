"""Independent edge-case fixtures for the COB reference prover (ruling C).

Ruling C: "Shared python-chess infrastructure is permissible, but common
assumptions and state reconstruction require independent edge-case
fixtures."

Every expectation below was checked on the board. Writing them found five
errors in my own authoring (three illegal moves, two wrong chess
expectations) and two real bugs in the prover, both named in the module
where they were fixed. The adversarial cases are the point: a geometric
prover fires on shape, so the fixtures that earn their keep are the ones
where the shape is present and the consequence is absent.

A fixture must assert its move is LEGAL first. One whose move is illegal
passes for the wrong reason and proves nothing.
"""
import os
import sys

import chess
import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scripts.cob_reference_motifs import (  # noqa: E402
    reference_alignment,
    reference_fork,
)


# (name, fen, move_san, motif, should_fire, why)
FORK_CASES = [
    (
        "Nc7+ check-forks the king on e8 and the a8 rook",
        "r3k3/8/8/1N6/8/8/8/4K3 w - - 0 1", "Nc7+", True,
        "c7 attacks e8 (check) and a8. The king must answer the check, so "
        "the rook cannot be saved: the material is unanswerable.",
    ),
    (
        "a double attack answered by three counter-checks wins nothing",
        "r1r5/8/8/8/N7/8/8/4K2k w - - 0 1", "Nb6", False,
        "Nb6 hits the a8 and c8 rooks and a geometric prover fires. But "
        "Ra1+, Rc1+ and Re8+ all check the white king on e1, and after any "
        "of them White wins +0. Measured, not assumed: this fixture was "
        "written expecting a fire and the prover was right.",
    ),
    (
        "the same shape where the forking knight is simply captured",
        "r1r5/p7/8/8/N7/8/8/4K2k w - - 0 1", "Nb6", False,
        "Identical geometry, plus an a7 pawn that takes on b6. Nothing is "
        "won. This case caught the early-exit bug: the loop compared an "
        "absolute material balance against a bare pawn, broke on the first "
        "untested reply, and credited the fork with +180.",
    ),
    (
        "a knight move that attacks neither bishop",
        "8/8/2b1b3/3p4/8/8/8/N3K2k w - - 0 1", "Nb3", False,
        "Negative control, so the prover cannot pass by saying yes to "
        "knight moves in general.",
    ),
]

ALIGNMENT_CASES = [
    (
        "Bb5 pins the c6 knight to the king when d7 is empty",
        "r1bqkbnr/ppp2ppp/2np4/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 0 1",
        "Bb5", "pin", True,
        "The c6 knight stands between the b5 bishop and the e8 king, and "
        "d7 is empty so the line reaches. This case caught the "
        "king-capture bug: no legal move ever targets a king, so a removal "
        "test built only on legal captures found no pin at all.",
    ),
    (
        "Bb5 is NOT a pin while the d7 pawn is still home",
        "r1bqkbnr/pppp1ppp/2n5/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 0 1",
        "Bb5", "pin", False,
        "The d7 pawn blocks the line behind the knight, so nothing is "
        "pinned. Written as a positive expectation and the prover "
        "correctly refused it -- the error was mine.",
    ),
    (
        "a quiet pawn move lines up with nothing",
        "r1bqkbnr/ppp2ppp/2np4/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 0 1",
        "h3", "pin", False,
        "Negative control on the same position as the positive case.",
    ),
    (
        "Rh1+ skewers the king and wins the queen behind it",
        "7R/8/8/8/5K2/8/8/q3k3 w - - 0 1", "Rh1+", "skewer", True,
        "The king on e1 is checked along the first rank with the queen on "
        "a1 behind it; the king must step off and Rxa1 follows. This case "
        "caught the king-as-front-unit bug: skipping kings as front units "
        "silently refused every skewer, which is the one motif whose front "
        "unit is usually the king.",
    ),
    (
        "the same rook check with an empty rank behind the king",
        "7R/8/8/8/5K2/8/8/4k3 w - - 0 1", "Rh1+", "skewer", False,
        "Check, but no rear unit, so no skewer.",
    ),
]


@pytest.mark.parametrize("name,fen,san,should_fire,why", FORK_CASES)
def test_reference_fork(name, fen, san, should_fire, why):
    board = chess.Board(fen)
    move = board.parse_san(san)          # raises if the fixture is illegal
    result = reference_fork(board, move)
    assert (result is not None) is should_fire, "%s -- %s" % (name, why)
    if result:
        assert result["guaranteed_material_cp"] >= 100, why


@pytest.mark.parametrize("name,fen,san,motif,should_fire,why",
                         ALIGNMENT_CASES)
def test_reference_alignment(name, fen, san, motif, should_fire, why):
    board = chess.Board(fen)
    move = board.parse_san(san)
    result = reference_alignment(board, move, motif)
    assert (result is not None) is should_fire, "%s -- %s" % (name, why)
    if result:
        assert result["motif"] == motif
        assert result["mechanism_truth"] is True


def test_the_two_reference_judgments_stay_separate():
    """Ruling A requires mechanism truth and decision consequence apart.

    Bb5 creates a genuine pin that wins no material. Collapsing the two
    judgements into one boolean is what would let a real-but-worthless
    line be reported to a player as a missed opportunity.
    """
    board = chess.Board(
        "r1bqkbnr/ppp2ppp/2np4/4p3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq - 0 1")
    result = reference_alignment(board, board.parse_san("Bb5"), "pin")
    assert result is not None
    assert result["mechanism_truth"] is True
    assert result["wins_material"] is False
    assert result["material_at_bound_cp"] < 100


def test_the_reference_imports_nothing_from_the_application():
    """The whole point: it cannot consume a production verdict.

    Ruling A: "The reference cannot consume the verdict of the production
    detector being tested." cob_base_positions.py (8a556217a) proved its
    base positions with verify_created_fork and verify_created_alignment,
    and detector_quality.py:235-243 grants the production fork row its
    grade for agreeing with verify_created_fork. Circular.
    """
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(here, "scripts", "cob_reference_motifs.py")
    with open(path, "r", encoding="utf-8") as handle:
        source = handle.read()
    for forbidden in ("from services", "import services",
                      "verify_created_fork(", "verify_created_alignment("):
        assert forbidden not in source, (
            "cob_reference_motifs.py must not reach into the application: "
            "found %r" % forbidden)


def test_the_proof_bound_is_declared_not_implied():
    """A reference that does not say its scope cannot be audited."""
    board = chess.Board("r3k3/8/8/1N6/8/8/8/4K3 w - - 0 1")
    result = reference_fork(board, board.parse_san("Nc7+"))
    assert result["proof_scope"] == "EXACT_BOUNDED_OBJECTIVE"
    assert "depth 4 plies" in result["bound"]
    assert "no engine" in result["bound"]
