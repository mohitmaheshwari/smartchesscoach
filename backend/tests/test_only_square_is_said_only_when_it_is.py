""""It can only go to a5" is said only when a5 is the piece's only safe square.

GAME_REVIEW_WHY_ISSUES.md item 2 (Mohit, 2026-12-16): "Your knight on c4 is forced to move away
after b3. It can only go to a5." After 13...Qc8 14.b3 the knight on c4 has seven legal moves and
five safe ones by the resolver's own rule. The resolver's retreat_san is where the engine LINE
moves the piece, and both fact builders handed it over as "the_only_square_it_can_go_to".
"""
import chess

from services.punishment_resolver import Punishment, _safe_squares, resolve_received
from services.why_words import build_facts, retreat_key

BEFORE_QC8 = "r2qk2r/ppp1bpp1/4bn2/4p1Bp/P1n1P3/2P2Q1P/1PB1NPP1/RN1R2K1 b kq - 0 13"


def test_the_knight_had_other_safe_squares():
    b = chess.Board(BEFORE_QC8)
    b.push_san("Qc8")
    b.push_san("b3")
    safe = {b.san(m) for m in _safe_squares(b, chess.parse_square("c4"), chess.BLACK)}
    assert "Na5" in safe and len(safe) > 1


def test_the_line_square_is_not_called_the_only_square():
    p = resolve_received(BEFORE_QC8, "Qc8", ["b3", "Na5", "Bxf6", "Bxf6"])
    assert p is not None and p.mechanism == "FORCES_RETREAT"
    assert p.retreat_san == "Na5" and p.only_escape is False
    facts = build_facts(p, "Qc8")
    assert "the_only_square_it_can_go_to" not in facts
    assert facts["the_square_it_moves_to_in_the_line"] == "Na5"


def test_the_only_safe_square_is_still_said_when_it_is_true():
    p = Punishment(direction="received", mechanism="FORCES_RETREAT", agent_move="b3", payoff_cp=30,
                   victim_piece="knight", victim_square="c4", retreat_san="Na5", only_escape=True)
    assert build_facts(p, "Qc8")["the_only_square_it_can_go_to"] == "Na5"
    assert p.as_dict()["only_escape"] is True


def test_the_key_names_what_the_board_proves():
    assert retreat_key(True) == "the_only_square_it_can_go_to"
    assert retreat_key(False) == "the_square_it_moves_to_in_the_line"
