"""Two things the board can settle, and was refusing to.

From the 110-answer run of 21 Dec, re-read card by card:

  * 28 of the 37 cards the checker disagreed with were held as
    `unproved_position_claim` -- and most were plain geometry the board
    settles outright. "Nxc2+ forks the rook on a1 and the bishop on e3" is
    either true of that position or it is not; nobody has to guess. Held, the
    student got "Nxc2+ was a good move" and lost the fork.

  * Answer #32 carried the run's one false chess claim and the checker passed
    it, because `_material_claim_is_true` tested the DIRECTION and never the
    amount: "after Nxe5, you're a pawn down" on a board where he is a piece
    down (-3) counted as true, since -3 is indeed behind.

Every fixture row below is the row the run actually used. Only the wording
under test is written here.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import chess  # noqa: E402

from services.coach_chat import (  # noqa: E402
    ChatPosition, facts_from_stored, violations_in)

# A real fork, card #17: the knight on c3 takes c2 with check and hits both
# the rook on a1 and the bishop on e3.
NXC2_FORKS = {
    "fen_before": "r5k1/ppp1q1p1/7p/8/3n2QP/2n1B3/P1P2PP1/R3K2R b KQ - 2 18",
    "move": "Nxc2+", "cp_loss": 0, "evaluation": "good", "best_move": "Nxc2+",
    "candidates": [{"move_san": "Nxc2+", "eval_cp": 0}],
    "pv_after_played": [], "pv_after_best": []}

# Card #41: a queen check that also hits a pawn.
QC8_HITS_B7 = {
    "fen_before": "5k2/ppp3qp/4Q3/1P1P4/P1P3p1/3P4/6K1/8 w - - 1 34",
    "move": "Qc8+", "cp_loss": 0, "evaluation": "good", "best_move": "Qc8+",
    "candidates": [{"move_san": "Qc8+", "eval_cp": 0}],
    "pv_after_played": [], "pv_after_best": []}

# Card #99: a pawn recapture that threatens a bishop.
CXD4_HITS_C5 = {
    "fen_before": "r1bqk1nr/pppp1ppp/2n5/2b5/2BpP3/2P2N2/P4PPP/RNBQK2R w KQkq - 0 7",
    "move": "cxd4", "cp_loss": 0, "evaluation": "good", "best_move": "cxd4",
    "candidates": [{"move_san": "cxd4", "eval_cp": 0}],
    "pv_after_played": [], "pv_after_best": []}

# Answer #32: the run's one false claim, pinned to the wrong ply.
A_PAWN_DOWN_AT_THE_WRONG_PLY = {
    "fen_before": "r1bqr1k1/3nbpp1/1p2pn1p/2ppN3/1p1P1B2/P1P1P3/2BN1PPP/R2Q1RK1 w - - 0 13",
    "move": "axb4", "cp_loss": 380, "evaluation": "blunder", "best_move": "Nc6",
    "candidates": [{"move_san": "axb4", "eval_cp": -380},
                   {"move_san": "Nc6", "eval_cp": 0}],
    "pv_after_played": ["Rxa1", "Qxa1", "Nxe5", "Bxe5", "cxb4", "Bd3", "Bd7", "cxb4"],
    "pv_after_best": []}


def _held(row, said, question="Why was this a mistake?"):
    """What the checker holds against `said` for this row.

    A board has to be passed: the position checks all sit behind `pos`, and
    the review chat does pass one (`position=reviewed` in the run's harness),
    so a test with `pos=None` proves nothing about them.
    """
    facts = facts_from_stored(row)
    assert facts is not None, "the fixture row has to build facts"
    board = chess.Board(row["fen_before"])
    pos = ChatPosition(fen=row["fen_before"], student_white=board.turn == chess.WHITE)
    return [v["check"] for v in violations_in(
        said, question=question, briefing="", facts=facts,
        read=None, pos=pos, reveal=True)]


# ------------------------------------------------------ the board proves it

def test_a_real_fork_is_not_called_a_guess():
    held = _held(NXC2_FORKS, "Nxc2+ forks the rook on a1 and the bishop on e3.")
    assert "unproved_position_claim" not in held, held
    assert "geometry_is_refuted" not in held, held


def test_the_other_two_cards_the_checker_argued_with_pass_too():
    for row, said in ((QC8_HITS_B7, "Qc8+ — check, and attacks the pawn on b7 too."),
                      (CXD4_HITS_C5, "cxd4 threatens the bishop on c5.")):
        held = _held(row, said)
        assert "unproved_position_claim" not in held, (said, held)
        assert "geometry_is_refuted" not in held, (said, held)


def test_a_fork_the_board_refuses_is_refused():
    # The knight landing on c2 hits a1, a3, b4, d4, e1 and e3 -- never h1.
    held = _held(NXC2_FORKS, "Nxc2+ forks the rook on a1 and the rook on h1.")
    assert "geometry_is_refuted" in held, held


def test_a_piece_of_his_own_is_not_a_target():
    # e7 holds HIS queen, so "forks ... the queen on e7" is not a fork.
    held = _held(NXC2_FORKS, "Nxc2+ forks the rook on a1 and the queen on e7.")
    assert "geometry_is_refuted" in held, held


def test_a_claim_about_what_their_move_does_to_him_is_left_alone():
    # The prover only answers for OUR move. "your queen on d1" names a piece of
    # his, so the attacker is not the move this sentence puts on the board.
    held = _held(NXC2_FORKS, "That lets Bxe2 fork your queen on d1 and rook on f1.")
    assert "geometry_is_refuted" not in held, held


def test_a_discovered_attack_is_refused_and_that_is_the_known_limit():
    """Pinned, not fixed (coordinator, 21 Dec): how often it happens is being
    counted on the next run before anything is built for it.

    Here the knight on a2 steps to c3 and the rook on a1 does the hitting, so
    "Nc3 attacks the queen on a8" is TRUE on the board. The prover reads only
    the attacks of the piece that moved, so it refuses. A refusal, not a false
    claim reaching a student -- the safe direction -- but still wrong.
    """
    row = {
        "fen_before": "q6k/8/8/8/8/8/N7/R3K3 w - - 0 1",
        "move": "Nc3", "cp_loss": 0, "evaluation": "good", "best_move": "Nc3",
        "candidates": [{"move_san": "Nc3", "eval_cp": 0}],
        "pv_after_played": [], "pv_after_best": []}
    board = chess.Board(row["fen_before"])
    board.push_san("Nc3")
    assert chess.A8 in board.attacks(chess.A1), "the fixture must be a real discovery"
    assert "geometry_is_refuted" in _held(row, "Nc3 attacks the queen on a8.")


# -------------------------------------------------- the count at the right ply

def test_a_pawn_down_is_refused_where_he_is_a_piece_down():
    held = _held(A_PAWN_DOWN_AT_THE_WRONG_PLY,
                 "After Nxe5, you're a pawn down.")
    assert "material_count_is_wrong" in held, held


def test_the_same_sentence_with_the_right_amount_passes():
    held = _held(A_PAWN_DOWN_AT_THE_WRONG_PLY,
                 "After Nxe5, you're a piece down.")
    assert "material_count_is_wrong" not in held, held


def test_the_ply_where_he_really_is_a_pawn_down_passes():
    # Playing the card's own line out: axb4 +0, Rxa1 -5, Qxa1 +0, Nxe5 -3,
    # Bxe5 +0, cxb4 -1. So a pawn down is true after cxb4 and nowhere earlier.
    held = _held(A_PAWN_DOWN_AT_THE_WRONG_PLY,
                 "After cxb4, you're a pawn down.")
    assert "material_count_is_wrong" not in held, held


def test_a_direction_with_no_amount_is_still_judged_on_direction_alone():
    held = _held(A_PAWN_DOWN_AT_THE_WRONG_PLY,
                 "After Nxe5, you're well behind.")
    assert "material_count_is_wrong" not in held, held
