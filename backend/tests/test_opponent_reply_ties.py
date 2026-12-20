"""What the stored punishment line can and cannot claim.

I originally asserted "the stored reply is the runner-up, the real best is X".
That was wrong, and the way it was wrong is the point:

  position 1, after 6.Qd2, depth 18
      MCP engine      : h6 +494, Bxc4 +438   -> h6 best by 56cp
      production engine: Bxc4 279, h6 271    -> Bxc4 best by 8cp

Two engines, same depth, opposite orderings. So "the stored move is wrong" was
never a safe claim. The safe claim is that these two replies are TIED, and
which one surfaces depends on the engine and the depth - which is exactly why
storing one move and presenting it as "what the opponent does" is the bug.

These cases assert the honest property: when the top two are close, the tie
flag must say so; when there is a real gap, it must say that instead.

Needs a real engine. The engine is started inside the tests: it used to start
while the file was being read, so on a machine without one at the default path
the file stopped before any test ran. Set STOCKFISH_PATH to run it there.
"""
import os
import shutil

import chess
import pytest

from config import STOCKFISH_PATH
from stockfish_service import PUNISHMENT_DEPTH, REPLY_TIE_CP, StockfishEngine

pytestmark = pytest.mark.skipif(
    not (os.path.exists(STOCKFISH_PATH) or shutil.which(STOCKFISH_PATH)),
    reason="no Stockfish at %s; set STOCKFISH_PATH" % STOCKFISH_PATH)


@pytest.fixture(scope="module")
def engine():
    with StockfishEngine() as eng:
        yield eng


@pytest.mark.parametrize("fen, expect_clear", [
    # after 6.Qd2: Bxc4 and h6 are tied and teach different lessons, so the
    # caption and the arrows must not name one of them as "what they do"
    pytest.param("rn2kbnr/ppp2ppp/3pb1q1/4p1B1/2B1P3/3P1N2/PPPQ1PPP/RN2K2R b KQkq - 4 6",
                 False, id="tied"),
    # after 24.Nxa7: Qd7 is ahead of Qd5
    pytest.param("1k1r1b1r/N5p1/1p3p1p/2p2q2/2Q5/1P6/2P2PPP/R4RK1 b - - 0 24",
                 True, id="clear"),
])
def test_the_gap_between_the_top_two_replies_is_told_honestly(engine, fen, expect_clear):
    replies = engine.get_top_replies(chess.Board(fen), num=3, depth=PUNISHMENT_DEPTH)
    assert len(replies) >= 2, replies                    # several replies, not one
    assert replies[0]["eval_cp"] >= replies[1]["eval_cp"], replies        # best first
    clear = replies[0]["eval_cp"] - replies[1]["eval_cp"] > REPLY_TIE_CP
    assert clear == expect_clear, replies
