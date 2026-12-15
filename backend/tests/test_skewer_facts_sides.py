"""The skewer facts read find_skewers the right way round, and a skewer
decides the Play with Coach critique only when the line wins something.

find_skewers(board, color) returns skewers BY `color`. position_facts read it
as skewers AGAINST `color`, so the two lists were swapped: a student who
played Ra1+, winning the rook behind the king, was told "Ra1+ allows opponent
skewer". Measured on the local test copy (made-up games): 29 of the 294 moves
that lost 60cp or more were decided by the skewer facts, the shape was on the
wrong side in all 29, and the prover (mistake_classifier._skewer_worth_naming)
named none of them. Those 29 positions are below.
"""
import chess
import pytest

import mistake_classifier
from services.move_critique import classify_move
from services.position_facts import extract_facts

SKEWER_WORDS = {"opponent skewer", "skewer opportunity"}

# White rook to a1 checks the king on a5; the rook on a8 falls next.
RA1 = "r7/8/8/k7/8/8/6K1/7R w - - 0 1"


def _label(critique):
    return critique.walked_into_pattern or critique.tactical_pattern_missed


def test_the_skewer_facts_name_the_side_that_is_skewered():
    board = chess.Board(RA1)
    move = board.parse_san("Ra1+")
    facts = extract_facts(board, move, "Ra1+")
    on_them = [(s["attacker_square"], s["front_piece"]["square"], s["behind_piece"]["square"])
               for s in facts.skewers_on_them]
    assert on_them == [("a1", "a5", "a8")]
    assert facts.skewers_on_us == []


@pytest.mark.parametrize("cp_loss", [0, 60, 150, 400])
def test_ra1_that_wins_the_rook_is_never_allows_opponent_skewer(cp_loss):
    board = chess.Board(RA1)
    critique = classify_move(board, board.parse_san("Ra1+"), "Ra1+", board.parse_san("Kf3"), "Kf3",
                             cp_loss=cp_loss)
    assert _label(critique) not in SKEWER_WORDS


CASES = [
    ('r1bqk1nr/pppp1p1p/1n4p1/4P3/1b6/8/PPPPQPPP/RNB1K2R w KQkq - 2 8', 'Qb5', 'b3', 103),  # was "opponent skewer"
    ('r1b1kbnr/pppp1ppp/8/2q1p3/1nB1P3/3P1N2/PPP2PPP/RNBQ1RK1 b kq - 2 6', 'b5', 'Qe7', 142),  # was "opponent skewer"
    ('r1b1kbnr/p1p2ppp/8/1pqnN3/8/1B1P4/PPP2PPP/RNBQ1RK1 b kq - 0 9', 'Bd6', 'Ngf6', 165),  # was "opponent skewer"
    ('6k1/p5pp/2Q2n2/8/3q4/2N5/PP3PPP/R1B1rBK1 b - - 0 24', 'Ng4', 'Qd8', 124),  # was "opponent skewer"
    ('8/p3rkpp/8/6B1/2q3n1/2N5/PP3PPP/R4BK1 b - - 1 28', 'Qd4', 'Qc7', 160),  # was "opponent skewer"
    ('8/p3Bkpp/8/8/3q2n1/2N5/PP3PPP/R4BK1 b - - 0 29', 'Kxe7', 'Qxf2+', 300),  # was "opponent skewer"
    ('rnb1kb1r/pppp1p1p/8/4qnP1/4B3/3P2P1/PPP4P/RNBQK2R b KQkq - 1 9', 'Nxg3', 'd5', 183),  # was "skewer opportunity"
    ('rnbqk2r/ppp2ppp/4p3/b2p4/3PnB2/2PBP3/PP1N1PPP/R2QK1NR w KQkq - 1 7', 'Ngf3', 'Nxe4', 101),  # was "opponent skewer"
    ('r1b2r2/p1qn2k1/2P2p1p/1p4p1/8/1B3N2/P4PPP/2RQR1K1 w - - 0 25', 'cxd7', 'Re7+', 314),  # was "opponent skewer"
    ('4rk2/p2R3p/1p6/1B1p4/4b3/2B2p2/q4P1P/2R1QK2 b - - 1 33', 'Bf5', 'Re7', 190),  # was "skewer opportunity"
    ('3q2k1/p2b3p/1p2ppp1/1P1p4/r2B2P1/5N1P/1R1N1K2/5B1R w - - 2 32', 'g5', 'Be2', 191),  # was "skewer opportunity"
    ('R7/p7/1pN1p1pk/3p2pp/8/3B3P/3N1K2/8 w - - 4 43', 'Rh8+', 'Rxa7', 225),  # was "opponent skewer"
    ('r1b1kbnr/pppp1ppp/5q2/4p3/2B1P3/1Q6/PPPP1PPP/RNB2RK1 b kq - 2 6', 'Qc6', 'Bc5', 480),  # was "opponent skewer"
    ('r1b2rk1/ppp2ppp/2qp4/3Np3/4P3/1Q1PPR2/PPP3PP/R5K1 b - - 1 13', 'Be6', 'Qd7', 99),  # was "opponent skewer"
    ('r1b2rk1/1p3p1p/p1n1p1p1/2pn2B1/P1N5/5N2/1b3PPP/R3R1K1 w - - 0 20', 'Rab1', 'Nxb2', 176),  # was "opponent skewer"
    ('3r1rk1/ppp3p1/2n4p/5Q2/4p3/P1b4P/1PP2PPN/R4RK1 w - - 0 20', 'Qxe4', 'Qe6+', 115),  # was "opponent skewer"
    ('6n1/2k1n1Q1/p2Rp1p1/2p1P3/1pP1N1P1/8/PP2r3/2K5 w - - 2 30', 'Nf6', 'Qf8', 84),  # was "skewer opportunity"
    ('3Q2N1/8/p3p1p1/2p1k3/1pP3P1/8/PPK5/4r3 w - - 5 37', 'Qg5+', 'Qf6+', 63),  # was "opponent skewer"
    ('1r1q1rk1/1p3pp1/p2bpn1p/2np3b/8/2P2NPP/PPNBPPB1/R2Q1RK1 w - - 0 14', 'g4', 'Nb4', 75),  # was "skewer opportunity"
    ('6k1/1p3pp1/pq2p1bp/3p4/1b2n1P1/1Pr1NN1P/P2QPPB1/5RK1 w - - 4 24', 'Qb2', 'Qd4', 123),  # was "opponent skewer"
    ('6k1/5pp1/4p2p/p2p3P/1p2q1P1/6K1/5R2/8 w - - 0 41', 'Rf4', 'Kh2', 126),  # was "opponent skewer"
    ('4r1k1/6pp/p2Np2b/1p6/2pP4/P3P1P1/1P2K2P/5R2 b - - 5 32', 'Rd8', 'Rf8', 84),  # was "opponent skewer"
    ('r1q2rk1/4bppp/2p5/p1p1p3/N1Q5/4P3/PPP3PP/2KR3R b - - 2 20', 'Qe6', 'Qb7', 141),  # was "opponent skewer"
    ('r4rk1/4b1pp/1Np1p3/p1p1p3/8/4P3/PPP3PP/2KR3R b - - 1 22', 'Rab8', 'Rad8', 245),  # was "opponent skewer"
    ('r3kbnr/pp1npppp/2p5/q4b2/3P4/2NB1N2/PPPB1PPP/R2QK2R b KQkq - 3 7', 'Bg6', 'Bxd3', 106),  # was "opponent skewer"
    ('r3kbnr/pp1npppp/2p3b1/q7/3P4/2NB1N2/PPPB1PPP/R2Q1RK1 b kq - 5 8', 'Qb6', 'Bxd3', 78),  # was "opponent skewer"
    ('r3kbnr/pp1npppp/1qp3b1/8/3P4/1PNB1N2/P1PB1PPP/R2Q1RK1 b kq - 0 9', 'e6', 'Bxd3', 63),  # was "opponent skewer"
    ('r3kbnr/ppqn1ppp/2p1p1b1/8/N2P4/1P1B1N2/P1PB1PPP/R2QR1K1 b kq - 3 11', 'Bd6', 'Bxd3', 108),  # was "opponent skewer"
    ('3r3k/p2n3p/1ppNpr1p/2P2p1P/1P1P4/6R1/P4PP1/4R1K1 b - - 0 29', 'Rg8', 'f4', 147),  # was "opponent skewer"
]


@pytest.mark.parametrize("fen,played,best,cp_loss", CASES)
def test_the_29_test_copy_moves_are_no_longer_called_a_skewer(fen, played, best, cp_loss):
    board = chess.Board(fen)
    critique = classify_move(board, board.parse_san(played), played, board.parse_san(best), best,
                             cp_loss=cp_loss)
    assert _label(critique) not in SKEWER_WORDS


def test_the_prover_decides_and_only_on_the_side_it_names(monkeypatch):
    """With the sides right, a skewer counts only when the prover proves it,
    and the prover is asked about the attacker the label claims."""
    board = chess.Board(RA1)
    asked = []

    def proved(board_after, found, attacker, victim):
        asked.append((attacker, [s["attacker_square"] for s in found]))
        return {**found[0], "wins_centipawns": 500}

    monkeypatch.setattr(mistake_classifier, "_skewer_worth_naming", proved)
    # The best move Ra1+ skewers them; the played king move does not.
    missed = classify_move(board, board.parse_san("Kf3"), "Kf3", board.parse_san("Ra1+"), "Ra1+",
                           cp_loss=900)
    assert _label(missed) == "skewer opportunity"
    assert asked == [(chess.WHITE, ["a1"])]
    # Proved nothing: no skewer, whatever the shape says.
    monkeypatch.setattr(mistake_classifier, "_skewer_worth_naming", lambda *a: None)
    assert _label(classify_move(board, board.parse_san("Kf3"), "Kf3", board.parse_san("Ra1+"), "Ra1+",
                                cp_loss=900)) not in SKEWER_WORDS
