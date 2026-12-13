"""A card names a fork only when the fork wins material.

5a26ab68 (made-up test game) said "Bd3 allows Nc5 forking your queen on a4
and bishop on d3"; the stored line goes Nc5 Qc2, the queen guarding the
bishop, and nothing is lost. The fork prover says so too.
"""
import chess

from services.caption_facts import _fork_wins


def _after(fen, san):
    before = chess.Board(fen)
    played = before.parse_san(san)
    after = before.copy()
    after.push(played)
    return before, played, after


def test_a_double_attack_that_wins_nothing_is_not_a_fork():
    before, played, after = _after(
        "r2q1rk1/ppp2ppp/2np4/4p3/Q1P1n1b1/2P2N2/PP2BPPP/R1B2RK1 w - - 0 10", "Bd3")
    line = ["Nc5", "Qc2", "Bxf3", "gxf3", "Nxd3", "Qxd3"]
    assert not _fork_wins(after, after.parse_san("Nc5"), before, played, line, ["a4", "d3"])


def test_a_fork_the_stored_line_really_wins_a_piece_from_is_kept():
    """135371b4 (made-up): 23.Ng5 Rc2 hits the bishop on b2 and the knight on
    d2; the strict prover finds a defence, the stored line still loses the
    bishop (line_balance: LOST)."""
    before, played, after = _after(
        "q1r3k1/p2b1pbp/1p2p1p1/1P1pP3/8/5N1P/PB1N1KP1/R4B1R w - - 5 23", "Ng5")
    line = ["Rc2", "Be2", "Rxb2", "Rhf1", "Rxd2", "Kg1", "Rxe2", "Rad1"]
    assert _fork_wins(after, after.parse_san("Rc2"), before, played, line, ["b2", "d2"])
