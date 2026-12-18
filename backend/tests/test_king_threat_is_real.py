"""ignored_king_attack needs the ENGINE's reply to go at the king.

The R148 check (`threatens_the_king`) passed whenever ANY legal reply was a
check or a capture next to the king. A bad check is nearly always there, so it
passed on all three cohort moves where nothing was aimed at the king. The label
now reads the stored engine line after the played move (`pv_after_played`):
its first move must be a check or a capture in the king's ring, or the line
must end in mate against him. No line, no king attack.

Every position is hand-built and was checked on a real board. Each "must not
fire" case is paired with one that still must.
"""
import chess

import services.cognitive_gap_subtypes as cgs


def _after(fen, uci):
    board = chess.Board(fen)
    board.push(chess.Move.from_uci(uci))
    return board


# After 24.Ng5 Black has three legal checks (Qh2+, Qxf2+, Qh1+).
REAL_KING_ATTACK = "r5k1/5ppp/8/8/7q/5N2/5PP1/R4RK1 w - - 0 24"
# After h3 Black has Rd1+ and Qf1+, but the strong move is Qxa3, far from the king.
BAD_CHECKS_ONLY = "6k1/5ppp/q2r4/8/8/B3R3/5PPP/6K1 w - - 0 29"
# After a3 Black has no check at all; Re8 then Re1 is mate on the back rank.
BACK_RANK = "r5k1/5ppp/8/8/8/8/P4PPP/6K1 w - - 0 30"
# After a3 Black can take the bishop on f1, next to the king, without check.
RING_CAPTURE = "6k1/5ppp/b7/8/8/8/P4PPP/5BK1 w - - 0 31"


def _mv(fen, uci, san, line, *, move_number=24, cp_loss=260):
    row = {"fen_before": fen, "move": san, "move_uci": uci,
           "move_number": move_number, "eval_before": 50, "eval_after": -250,
           "cp_loss": cp_loss, "is_opponent_move": False}
    if line is not None:
        row["pv_after_played"] = line
    return row


# ------------------------------------------------------------- the test itself

def test_the_engine_reply_is_a_check():
    board = _after(REAL_KING_ATTACK, "f3g5")
    assert cgs.king_threat_is_real(board, chess.WHITE, ["Qh2+", "Kf1"])


def test_a_bad_check_on_the_board_is_not_an_attack_when_the_engine_plays_elsewhere():
    board = _after(BAD_CHECKS_ONLY, "h2h3")
    assert cgs.threatens_the_king(board, chess.WHITE), "the old test passed here"
    assert not cgs.king_threat_is_real(board, chess.WHITE, ["Qxa3"])


def test_a_capture_in_the_kings_ring_counts_without_check():
    board = _after(RING_CAPTURE, "a2a3")
    reply = board.parse_san("Bxf1")
    assert not board.gives_check(reply)
    assert cgs.king_threat_is_real(board, chess.WHITE, ["Bxf1"])


def test_a_quiet_first_reply_still_counts_when_the_line_ends_in_mate():
    board = _after(BACK_RANK, "a2a3")
    assert not any(board.gives_check(m) for m in board.legal_moves)
    assert cgs.king_threat_is_real(board, chess.WHITE, ["Re8", "a4", "Re1#"])


def test_a_mate_the_other_way_is_not_an_attack_on_him():
    board = _after("6k1/5ppp/8/8/8/8/5PPP/R5K1 w - - 0 32", "h2h3")
    assert not cgs.king_threat_is_real(board, chess.WHITE, ["h6", "Ra8#"])


def test_no_line_means_no_king_attack():
    board = _after(REAL_KING_ATTACK, "f3g5")
    assert not cgs.king_threat_is_real(board, chess.WHITE, None)
    assert not cgs.king_threat_is_real(board, chess.WHITE, [])


def test_a_line_that_does_not_replay_means_no_king_attack():
    board = _after(RING_CAPTURE, "a2a3")
    assert not cgs.king_threat_is_real(board, chess.WHITE, ["Zz9"])
    assert not cgs.king_threat_is_real(board, chess.WHITE, ["a4"]), "a White move first is not his reply"


# ---------------------------------------------------- the classifier (stored tag)

def test_the_label_fires_when_the_engine_goes_at_the_king():
    assert cgs.classify_king_safety(
        _mv(REAL_KING_ATTACK, "f3g5", "Ng5", ["Qh2+", "Kf1", "Qh1+"]), None, None
    ) == ("ignored_king_attack", "critical")


def test_the_label_does_not_fire_on_the_same_board_when_the_engine_plays_quietly():
    """Same position, same legal checks for Black. Only the engine's reply differs."""
    assert cgs.classify_king_safety(
        _mv(REAL_KING_ATTACK, "f3g5", "Ng5", ["h6", "Nf3"]), None, None
    ) == (None, None)


def test_the_label_does_not_fire_without_a_stored_line():
    assert cgs.classify_king_safety(
        _mv(REAL_KING_ATTACK, "f3g5", "Ng5", None), None, None
    ) == (None, None)
