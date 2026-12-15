"""A swap is not a gift (tester report 2026-12-14, game 0c5081ef move 23).

23.Nxe5 Nxe5 24.Qxe5 Qxe5 25.Rxe5 Rxe5: e5 has three black pieces against
three white ones, and Black takes last. White loses material on e5 (+6 down
to +2), but the queen is not given away: 24.Qxe5 Qxe5 swaps it for Black's
queen. The card said "Queen gives itself up on e5".
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from services.caption_pipeline import describe_line_steps  # noqa: E402

MOVE_23 = "4r2k/1pp1q1p1/p1n3bp/4p3/P1N3P1/2PPQP2/1P5P/R1B1R1K1 w - - 1 23"
MOVE_23_LINE = "Nxe5 Qxe5 Qxe5 Rxe5 Rxe5 Bf4 Re2 Bxc7".split()

# The same shape, stripped down: the queen takes a knight, the queens swap,
# and Black's rook takes last.
QUEEN_SWAP = "3r2k1/3q4/8/3n4/8/8/3Q4/3R2K1 w - - 0 1"
QUEEN_SWAP_LINE = "Qxd5 Rxd5 Rxd5".split()


def _texts(fen, first, line):
    return [s["text"] for s in describe_line_steps(fen, first, line, mover_is_user=True)]


def test_move_23_gives_nothing_away():
    texts = _texts(MOVE_23, "Nxe5", MOVE_23_LINE)
    assert not any("gives itself up" in t for t in texts), texts
    assert texts[0].startswith("Knight takes the pawn on e5.")
    assert texts[2] == "Queen takes back on e5."


def test_a_queen_swapped_for_a_queen_is_not_given_up():
    texts = _texts(QUEEN_SWAP, "Qxd5", QUEEN_SWAP_LINE)
    assert texts[0].startswith("Queen takes the knight on d5.")
    assert not any("gives itself up" in t for t in texts), texts


def test_a_real_sacrifice_still_says_so():
    # A knight takes a pawn, a bishop takes it, and nothing takes back.
    texts = _texts("4k3/8/4b3/3p4/8/4N3/8/4K3 w - - 0 1", "Nxd5", ["Bxd5"])
    assert texts[0] == "Knight gives itself up on d5."
    # The king takes back, and a king cannot be taken.
    texts = _texts("r1bqkbnr/pppp1ppp/2n5/4p3/2B1P3/5N2/PPPP1PPP/RNBQK2R w KQkq - 2 4",
                   "Bxf7+", ["Kxf7"])
    assert texts[0].startswith("Bishop gives itself up on f7.")
