"""A card and the line under it name the same forked pieces, each once.

The tester (2026-12-14), 0c5081ef move 24: the card read "Qd4 allows a fork:
their knight takes your pawn on f3, then checks your king on g1 and attacks
your rook on e1 at once", and the step under it "Knight takes the pawn on f3.
Check. It forks the queen on d4 and the rook on e1." Both true, two different
pairs. The knight on f3 hits the king, the queen and the rook.
"""
import chess

from services.caption_facts import everything_it_hits
from services.caption_pipeline import describe_line_steps
from services.tactic_caption import describe

BEFORE_QD4 = "4r2k/1pp1q1p1/p5bp/4n3/P5P1/2PPQP2/1P5P/R1B1R1K1 w - - 0 24"
AFTER_QD4 = "4r2k/1pp1q1p1/p5bp/4n3/P2Q2P1/2PP1P2/1P5P/R1B1R1K1 b - - 1 24"


def test_everything_the_knight_hits_king_first():
    b = chess.Board(AFTER_QD4)
    b.push_san("Nxf3+")
    assert everything_it_hits(b, chess.F3) == [("king", "g1"), ("queen", "d4"), ("rook", "e1")]


def test_the_step_names_the_king_queen_and_rook():
    steps = describe_line_steps(AFTER_QD4, "Nxf3+", [], max_steps=1, mover_is_user=False)
    text = steps[0]["text"]
    assert "the king on g1, the queen on d4 and the rook on e1." in text
    assert steps[0]["fork_targets"] == ["g1", "d4", "e1"]


def test_the_card_names_the_same_three():
    tag = {"motif": "fork", "kind": "allowed", "move": "Nxf3+", "facts": {"targets": ["g1", "e1"]}}
    said, arrows = describe(tag, fen_before=BEFORE_QD4, played_san="Qd4", mover_is_user=True)
    assert "checks your king on g1 and attacks your queen on d4 and your rook on e1 at once" in said
    assert {a.get("to") for a in arrows if a.get("from") == "f3"} >= {"g1", "d4", "e1"}


def test_two_pieces_still_read_as_both():
    b = chess.Board("3b3k/pp2n1n1/8/8/8/8/PP6/5RK1 w - - 0 1")
    steps = describe_line_steps(b.fen(), "Rf7", [], max_steps=1, mover_is_user=True)
    assert steps[0]["text"] == "Rook goes to f7. It attacks both the knight on e7 and the knight on g7."
