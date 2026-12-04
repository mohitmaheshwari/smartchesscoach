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
    MATE_PLIES,
    reference_alignment,
    reference_fork,
    reference_free_material,
    reference_mate,
)


# (name, fen, move_san, mechanism_there, wins_material, why)
#
# Two expectations per case, not one. `reference_fork` used to answer None
# whenever the fork won nothing, which collapsed ruling A's two judgments
# into a single boolean and emptied the benchmark's whole fork family. The
# middle two cases are the ones that pin the separation down: the double
# attack is really on the board and it is worth nothing.
FORK_CASES = [
    (
        "Nc7+ check-forks the king on e8 and the a8 rook",
        "r3k3/8/8/1N6/8/8/8/4K3 w - - 0 1", "Nc7+", True, True,
        "c7 attacks e8 (check) and a8. The king must answer the check, so "
        "the rook cannot be saved: the material is unanswerable.",
    ),
    (
        "a double attack answered by three counter-checks wins nothing",
        "r1r5/8/8/8/N7/8/8/4K2k w - - 0 1", "Nb6", True, False,
        "Nb6 really does hit the a8 and c8 rooks -- the mechanism is "
        "there. But Ra1+, Rc1+ and Re8+ all check the white king on e1, "
        "and after any of them White wins +0.",
    ),
    (
        "the same shape where the forking knight is simply captured",
        "r1r5/p7/8/8/N7/8/8/4K2k w - - 0 1", "Nb6", True, False,
        "Identical geometry, plus an a7 pawn that takes on b6. The fork "
        "exists and wins nothing. This case caught the early-exit bug: the "
        "loop compared an absolute material balance against a bare pawn, "
        "broke on the first untested reply, and credited the fork +180.",
    ),
    (
        "a knight move that attacks neither bishop",
        "8/8/2b1b3/3p4/8/8/8/N3K2k w - - 0 1", "Nb3", False, False,
        "Negative control, so the prover cannot pass by saying yes to "
        "knight moves in general. Here None is the right answer, because "
        "None now means exactly one thing: no double attack.",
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


@pytest.mark.parametrize("name,fen,san,mechanism,wins,why", FORK_CASES)
def test_reference_fork(name, fen, san, mechanism, wins, why):
    board = chess.Board(fen)
    move = board.parse_san(san)          # raises if the fixture is illegal
    assert move in board.legal_moves, name
    result = reference_fork(board, move)
    assert (result is not None) is mechanism, "%s -- %s" % (name, why)
    if result is None:
        return
    assert result["mechanism_truth"] is True, why
    assert result["wins_material"] is wins, "%s -- %s" % (name, why)
    if wins:
        assert result["guaranteed_material_cp"] >= 100, why
        assert result["material_figure_is_exhaustive"] is True, why
    else:
        # The refuted case stops the scan early, so the figure it carries
        # is an upper bound and must say so rather than being quoted.
        assert result["material_figure_is_exhaustive"] is False, why


def test_a_refuted_fork_is_reported_not_swallowed():
    """The regression that emptied the benchmark's fork family.

    `_realizes` in cob_variants requires mechanism_truth AND wins_material
    as separate fields. While reference_fork answered None for any fork
    that won nothing, it never set either, so every fork-tagged puzzle was
    rejected for "no fork benefit" -- 40 of 40 in the pilot.
    """
    board = chess.Board("r1r5/p7/8/8/N7/8/8/4K2k w - - 0 1")
    result = reference_fork(board, board.parse_san("Nb6"))
    assert result is not None, "a real double attack must not answer None"
    assert set(("mechanism_truth", "wins_material")) <= set(result)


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


# --------------------------------------------------------------------------
# mate -- ruling A's first named starter family
# --------------------------------------------------------------------------
BACK_RANK = "6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1"
MATE_IN_TWO = "7k/8/5K2/8/8/8/8/5Q2 w - - 0 1"

MATE_CASES = [
    (
        "Ra8 is back-rank mate in one",
        BACK_RANK, "Ra8", True,
        "The king on g8 is checked along the eighth rank and its own f7/g7/"
        "h7 pawns take every flight square.",
    ),
    (
        "the same rook shuffling to b1 forces nothing",
        BACK_RANK, "Rb1", False,
        "Negative control on the mating position itself, so the prover "
        "cannot pass by saying yes to every rook move here.",
    ),
    (
        "Qg1 forces mate in three plies",
        MATE_IN_TWO, "Qg1", True,
        "Confirmed WITHOUT this module's recursion: python-chess reports no "
        "mate-in-one anywhere in the position, and after Qg1 Black has "
        "exactly one legal reply, which is mated. A fixture that only "
        "replayed _mate_distance's own answer would prove nothing.",
    ),
]


@pytest.mark.parametrize("name,fen,san,should_fire,why", MATE_CASES)
def test_reference_mate(name, fen, san, should_fire, why):
    board = chess.Board(fen)
    move = board.parse_san(san)          # raises if the fixture is illegal
    assert move in board.legal_moves, name
    result = reference_mate(board, move)
    assert (result is not None) is should_fire, "%s -- %s" % (name, why)
    if result:
        assert result["proof_scope"] == "EXACT_GAME_THEORETIC"
        assert 1 <= result["mate_in_plies"] <= MATE_PLIES


def test_a_mate_in_one_is_not_reported_as_longer():
    board = chess.Board(BACK_RANK)
    result = reference_mate(board, board.parse_san("Ra8"))
    assert result["mate_in_plies"] == 1


def test_no_mate_in_one_exists_in_the_mate_in_two_fixture():
    """Independent of this module: python-chess alone settles it.

    If some move here were mate in one, the Qg1 fixture would pass while
    testing nothing about search depth.
    """
    board = chess.Board(MATE_IN_TWO)
    for move in board.legal_moves:
        board.push(move)
        mated = board.is_checkmate()
        board.pop()
        assert not mated, "unexpected mate in one: %s" % move.uci()


def test_a_longer_mate_abstains_rather_than_denying():
    """Ruling C's UNRESOLVED grade, not a false negative.

    The bound is published, so a mate past it must come back as None and the
    caller must be able to tell that apart from "no mate exists". The bound
    string is what carries that, and it says so in words.
    """
    board = chess.Board(MATE_IN_TWO)
    result = reference_mate(board, board.parse_san("Qg1"))
    assert "UNRESOLVED, not refuted" in result["bound"]
    assert "%d plies" % MATE_PLIES in result["bound"]


# --------------------------------------------------------------------------
# free material -- ruling A's second named starter family
# --------------------------------------------------------------------------
def test_free_material_fires_on_an_undefended_knight():
    board = chess.Board("4k3/8/8/3n4/8/8/8/3QK3 w - - 0 1")
    move = board.parse_san("Qxd5")
    assert move in board.legal_moves
    result = reference_free_material(board, move)
    assert result["mechanism_truth"] is True       # nothing recaptures
    assert result["defended"] is False
    assert result["wins_material"] is True
    assert result["material_at_bound_cp"] == 320


def test_a_defended_capture_is_not_free_even_when_it_is_a_capture():
    """Mechanism judgment, on its own."""
    board = chess.Board("4k3/3p4/8/8/8/8/3Q4/4K3 w - - 0 1")
    result = reference_free_material(board, board.parse_san("Qd7"))
    assert result["defended"] is True
    assert result["mechanism_truth"] is False


def test_an_undefended_capture_can_still_lose_the_game():
    """The poisoned case: the two judgments must disagree.

    Rxa7 really does take a pawn that nothing defends -- so the mechanism
    claim is true -- and it loses outright to Rd1#, confirmed here by
    python-chess rather than by the material search. A prover that answered
    one boolean would tell the player they won a free pawn.
    """
    board = chess.Board("3r2k1/p5pp/8/8/8/8/5PPP/R5K1 w - - 0 1")
    move = board.parse_san("Rxa7")
    assert move in board.legal_moves
    result = reference_free_material(board, move)
    assert result["mechanism_truth"] is True
    assert result["defended"] is False
    assert result["wins_material"] is False

    board.push(move)
    mates = [m for m in board.legal_moves
             if (board.push(m), board.is_checkmate(), board.pop())[1]]
    assert mates, "the punishment this fixture rests on must be real"


def test_free_material_declines_non_captures():
    board = chess.Board("4k3/8/8/3n4/8/8/8/3QK3 w - - 0 1")
    assert reference_free_material(board, board.parse_san("Qd2")) is None
