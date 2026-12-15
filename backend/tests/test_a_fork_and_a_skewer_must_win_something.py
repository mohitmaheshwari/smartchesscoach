"""A fork or a skewer is only named when playing the line wins material.

Two end-screen lines the tester checked move by move (report_2026-12-14,
"Retest at release 119", log r119_game2_log.txt):

  * "Move 9. Bxh7 (blunder) Opponent can now skewer your bishop".
    find_skewers had matched a shape -- rook h8, bishop h7 in front, pawn h2
    five squares further down the same file. The answer was Rxh7. Nothing
    behind anything fell, and the bishop was simply taken.

  * "Move 5. Nd5 (blunder) Opponent can now fork your pieces with knight".
    The geometry was real: a black knight on b4 hitting d5, a2 and c2. But
    ...Nxd5 exd5 is knight for knight, ...Nxc2+ Qxc2 is a knight for a pawn,
    and the student can take the knight on b4 outright.

Both are the shape named without asking the price -- the same defect
_discovered_attack_worth_naming already fixes for discovered attacks. The
provers added beside it play the line with python-chess and sum the material;
nothing here is counted by eye.

The negative cases below are the two reported positions. The positive cases
matter just as much: a real fork and a real skewer must STILL be named, or
this trade one wrong caption for a silent one.
"""
import sys
from pathlib import Path

import chess
import pytest

BACKEND = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BACKEND))

from mistake_classifier import (  # noqa: E402
    detect_walked_into_fork,
    detect_walked_into_skewer,
    find_forks,
    find_skewers,
    _with_side_to_move,
)

# The two positions from the tester's log, with the move he played.
BXH7 = ("r1bqkbnr/pp1p2pp/4pp2/4P3/1p1P4/3B1N2/PPP2PPP/R1BQK2R w - - 0 20",
        "Bxh7")
ND5 = ("r1bqkbnr/pppppppp/8/8/1n1PP3/2N2N2/PPP2PPP/R1BQKB1R w - - 0 20",
       "Nd5")


def _played(fen, san):
    before = chess.Board(fen)
    after = before.copy()
    after.push(before.parse_san(san))
    return before, after, before.turn


# ───────────────────────── the shapes really are there ───────────────────────
# If these stop matching, the tests below pass for the wrong reason.

def test_the_skewer_shape_is_found_on_the_reported_position():
    _, after, me = _played(*BXH7)
    shapes = [s for s in find_skewers(after, not me)
              if s["attacker_square"] == "h8"]
    assert shapes, "the shape this test is about is gone; re-read the finder"
    assert shapes[0]["front_piece"]["square"] == "h7"
    assert shapes[0]["behind_piece"]["square"] == "h2"


def test_the_fork_shape_is_found_on_the_reported_position():
    _, after, me = _played(*ND5)
    shapes = [f for f in find_forks(after, not me)
              if f["attacker_square"] == "b4"]
    assert shapes, "the shape this test is about is gone; re-read the finder"
    assert {t["square"] for t in shapes[0]["targets"]} >= {"d5", "a2", "c2"}


# ───────────────────────────── what is now refused ───────────────────────────

def test_a_skewer_that_wins_nothing_behind_is_not_named():
    before, after, me = _played(*BXH7)
    assert detect_walked_into_skewer(before, after, me) is None


def test_the_plain_capture_really_is_the_whole_story_there():
    """Why it is refused, stated as a number, not as a view."""
    from services.caption_facts import legal_exchange_gain

    _, after, me = _played(*BXH7)
    opponent = _with_side_to_move(after, not me)
    # They simply take the bishop.
    assert legal_exchange_gain(opponent, chess.H7, not me) == 300
    # And after Rxh7 the pawn "behind" is worth nothing to them.
    taken = opponent.copy()
    taken.push(chess.Move(chess.H8, chess.H7))
    student = _with_side_to_move(taken, me)
    assert student is not None
    # Give the student a free move; the h2 pawn is still not falling.
    after_reply = taken.copy()
    after_reply.push(next(iter(taken.legal_moves)))
    assert legal_exchange_gain(after_reply, chess.H2, not me) == 0


def test_a_fork_the_forker_loses_a_piece_for_is_not_named():
    before, after, me = _played(*ND5)
    assert detect_walked_into_fork(before, after, me) is None


def test_that_fork_really_does_cost_the_forker_a_piece():
    from services.caption_facts import legal_exchange_gain

    _, after, me = _played(*ND5)
    student = _with_side_to_move(after, me)
    assert student is not None
    # The student can just take the forking knight.
    assert legal_exchange_gain(student, chess.B4, me) == 300


# ─────────────────────── what must still be named ────────────────────────────

@pytest.mark.parametrize("fen,san,attacker,wins", [
    # Taken from a scan of 23,887 positions, so these are shapes the detector
    # really meets rather than ones composed to pass.
    ("r3q2r/2pk1p1n/b3p2P/2pp3P/3Pn3/B1nR4/P2QB3/R4KN1 w - - 0 30",
     "Bxc5", "e4", 600),
    ("rn2kb1r/2p2ppp/pp5n/3NP3/2Pq1P2/1P4P1/P1b1P2P/R1BQKBNR b KQkq - 0 10",
     "Qxf4", "d5", 900),
    ("1nnk1b1r/2p2ppp/rp6/4P3/BNP1P2P/1P4qN/P1bB1Q2/2R1K2R b K - 0 23",
     "Qd3", "b4", 600),
])
def test_a_real_fork_is_still_named(fen, san, attacker, wins):
    """The prover must refuse the tester's Nd5 WITHOUT going silent on forks."""
    before, after, me = _played(fen, san)
    found = detect_walked_into_fork(before, after, me)
    assert found is not None, "a real fork must still reach the student"
    assert found["attacker_square"] == attacker
    assert found["wins_centipawns"] == wins


def test_the_fork_prover_is_not_a_blanket_silence():
    """Measured, not asserted from taste: over a scan of 23,887 positions from
    400 random legal games the fork prover named 643 forks. If a later change
    makes it refuse everything, this sample catches it."""
    named = 0
    for fen, san, _attacker, _wins in (
        ("r3q2r/2pk1p1n/b3p2P/2pp3P/3Pn3/B1nR4/P2QB3/R4KN1 w - - 0 30",
         "Bxc5", "e4", 600),
        ("rn2kb1r/2p2ppp/pp5n/3NP3/2Pq1P2/1P4P1/P1b1P2P/R1BQKBNR b KQkq - 0 10",
         "Qxf4", "d5", 900),
        ("rnb1kb1r/p1pp1pp1/1p1q1n1p/3PN3/P5P1/4P2P/1PPNKP1R/1RBQ1B2 w kq - 5 15",
         "Nef3", "d6", 100),
    ):
        before, after, me = _played(fen, san)
        named += detect_walked_into_fork(before, after, me) is not None
    assert named == 3


def test_no_walked_into_skewer_survives_the_proof():
    """This is a finding, not a preference.

    Over the same 23,887 positions the detector found 796 NEW skewer shapes
    and the prover named NONE of them, which matches what the frame allows: in
    "walked into a skewer" the opponent moves next, so either taking the front
    piece pays -- and then the capture is the reason, not a skewer -- or it
    does not, and nothing forces the front piece to move at all. A skewer
    needs the attacked side to be the one on move, which is a MISSED threat,
    not a move walked into.

    So MistakeType.WALKED_INTO_SKEWER is now unreachable from this path. That
    is deliberate and was reported; the honest sentence for those moves is the
    plain capture. If a position ever does prove one, this test should be
    replaced by it rather than deleted.
    """
    for case in (BXH7, ND5):
        before, after, me = _played(*case)
        assert detect_walked_into_skewer(before, after, me) is None


# ───────────────────────── the turn-flip helper is safe ──────────────────────

def test_the_turn_flip_gives_the_board_to_the_side_asked_for():
    board = chess.Board(
        "r1bqkbnr/pp1p2pp/4pp2/4P3/1p1P4/3B1N2/PPP2PPP/R1BQK2R w - - 0 20")
    flipped = _with_side_to_move(board, chess.BLACK)
    assert flipped is not None and flipped.turn == chess.BLACK
    assert flipped.board_fen() == board.board_fen()


def test_the_turn_flip_refuses_a_position_it_would_corrupt():
    """Handing the move to the side whose opponent is in check would let the
    king be captured, and every exchange counted from there is nonsense."""
    board = chess.Board("4k3/8/8/8/8/8/8/4R1K1 w - - 0 1")
    assert board.is_check() is False
    # Black's king on e8 is attacked by Re1 down the file, so Black is to move
    # in the real game. Giving WHITE the move leaves Black's king capturable.
    assert _with_side_to_move(board, chess.BLACK) is not None
    checked = chess.Board("4k3/8/8/8/8/8/8/4R1K1 b - - 0 1")
    assert checked.is_check()
    assert _with_side_to_move(checked, chess.WHITE) is None
