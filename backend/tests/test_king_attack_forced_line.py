"""A king attack that lands a few moves later counts only when the way to it is forced.

131699d70 counted ignored_king_attack only when the engine's FIRST reply went at
the king, and lost 16 cohort attacks that arrive later (G-S09-04 Nc7: f3 gxf3
Qxf2+ ... Nxf3+). Coordinator's rule, 18 Dec: allow one when the attacker makes
at most one quiet move, every defender reply is forced (answers a check, takes
the piece that just moved, or is the only legal move), the hit comes within
FORCED_HIT_PLIES, and the line ends in mate or a clear win. On the 63 labels
131699d70 removed: 2 of the 16 late attacks return, 0 of the 47 that never
reach the king. Positions here are made up and checked on a real board.
"""
import chess

import services.cognitive_gap_subtypes as cgs

# Black (the attacker) to move; White (the defender) has castled short.
SHAPE = "6k1/8/8/2q5/4np2/8/5PPP/6K1 b - - 0 1"


def _real(line):
    return cgs.king_threat_is_real(chess.Board(SHAPE), chess.WHITE, line)


def test_a_quiet_push_the_defender_must_take_then_mate_counts():
    board = chess.Board(SHAPE)
    first = board.parse_san("f3")
    assert not board.gives_check(first) and not board.is_capture(first)     # the first reply is quiet
    assert _real(["f3", "gxf3", "Qxf2+", "Kh1", "Qf1#"])


def test_a_defender_with_a_free_choice_does_not_count():
    assert not _real(["f3", "h3", "Qxf2+", "Kh1", "Qf1+"])


def test_two_quiet_attacking_moves_do_not_count():
    assert not _real(["f3", "gxf3", "Kh7", "Kg2"])


def test_a_hit_that_wins_nothing_does_not_count():
    assert not _real(["f3", "gxf3", "Qxf2+", "Kh1"])


def test_a_hit_too_far_away_does_not_count(monkeypatch):
    # The forced-line part alone: a line ending in mate already counts by the older rule.
    board = chess.Board(SHAPE)
    assert cgs.forced_king_attack(board, chess.WHITE, ["f3", "gxf3", "Qxf2+", "Kh1", "Qf1#"])
    monkeypatch.setattr(cgs, "FORCED_HIT_PLIES", 1)
    assert not cgs.forced_king_attack(board, chess.WHITE, ["f3", "gxf3", "Qxf2+", "Kh1", "Qf1#"])


def test_the_first_reply_rule_is_unchanged():
    # After 24.Ng5 Black's engine reply Qh2+ goes at the king at once (test_king_threat_is_real).
    board = chess.Board("r5k1/5ppp/8/8/7q/5N2/5PP1/R4RK1 w - - 0 24")
    board.push_san("Ng5")
    assert cgs.king_threat_is_real(board, chess.WHITE, ["Qh2+", "Kf1"])
    assert not cgs.king_threat_is_real(board, chess.WHITE, ["h6", "Nf3"])
