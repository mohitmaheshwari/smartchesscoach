"""Is there exactly one move in this position? (scope section 21, 2026-12-25)

Mohit, 2026-12-25: "the only move part to defend for the opponent and why???"

NOT WIRED INTO WATCH, AND A FIXED BAR MUST NOT SHIP. Measured the same day on Mohit's own
example position (6k1/1R4pp/p4r2/8/P2r4/7P/5PP1/4R1K1 b - - 0 1): the gap between the best
move and the second best is 144 at depth 14, 115 at depth 18 (Watch's LINE_DEPTH), 160 at
depth 22 and 157 at depth 24. A 150 bar therefore says "no" at Watch's own depth and "yes"
two plies deeper, on the position the feature exists for. A coach may not make a claim that
flips with search depth. This module is the instrument for counting that over real games
(`agrees`, `every_move`), not the shipped rule. See scope 21 for what changed.

TWO OTHER DEFINITIONS OF "ONLY MOVE" ALREADY EXIST IN THIS REPO (checked 2026-12-27).
Corrected here: an earlier version of this header said the stored flag was "judged
elsewhere at another depth". That was written without reading it and is wrong.

  - `best_is_only_move` (stockfish_service.py:1463, ONLY_MOVE_CP=150, PUNISHMENT_DEPTH=18)
    is the SAME bar at the SAME depth as this module's deeper pass. It differs in three
    ways that matter: it reads 3 candidate lines, not 2; it is computed ONLY inside
    `if is_bad_move:`, so it does not exist for a move the student played well; and a
    position with one legal move sets it True (`len(candidates) == 1`), where this module
    returns None because scope 21 holds that forced is not a find.
  - `mpv_only_move` (scripts/difficulty/multipv_pass.py:153) is a THIRD definition and the
    loosest: a 100cp bar at depth 12 over 5 lines, for every scored position.

So this module is not a new test so much as a stricter one: the same 150 bar, demanded at
two depths instead of one, with forced moves and already-lost positions excluded. Nothing
here reads either stored flag. Before any of this is wired into Watch, one of the three
must become the single source — see scope 21 and `/single-source-of-truth`.

What this module does NOT do: name the reason. The reason comes from walking a natural
alternative and letting the board provers in lines.py name what happens there (on
Mohit's second position, 1...Rg6 2.Re8 is mate, and mate_in_one_moves already names it).
A standing "your king has no air" detector was tried and refused in scope 21: the king
really can step to f8, and that position is mate only because a rook reaching e8 gives
check and covers f8 in one move. "No air" is a fact about a line, not about a position.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional, Sequence, Tuple

import chess
import chess.engine

from .lines import clip, cp_of

# Section 3's fail bar, reused. Deliberately NOT a new number (scope 21): a second move
# that loses by at least this much is the same "this move failed" the rest of Watch uses.
BAR = 150

# A position already lost teaches nothing about choosing. Same bar picker.py uses.
LOST_ALREADY = -500


def _scores(eng: chess.engine.SimpleEngine, board: chess.Board, depth: int, count: int
            ) -> List[Tuple[chess.Move, int]]:
    """The top `count` root moves, best first, as (move, score for the side to move)."""
    if count < 1:
        return []
    info = eng.analyse(board, chess.engine.Limit(depth=depth), multipv=count)
    if isinstance(info, dict):           # python-chess returns a bare dict for multipv=1
        info = [info]
    out: List[Tuple[chess.Move, int]] = []
    for one in info:
        pv = one.get("pv") or []
        if pv:
            out.append((pv[0], cp_of(one["score"], board.turn)))
    return out


def the_only_move(eng: chess.engine.SimpleEngine, board: chess.Board, depth: int,
                  bar: int = BAR) -> Optional[Dict[str, Any]]:
    """The one move that holds, or None when the position offers a real choice.

    Returns {"san", "uci", "cp", "next_san", "next_cp", "gap", "legal_moves"}.

    None when:
      - there is nothing to choose: one legal move is FORCED, never a find to praise;
      - the position is already lost, so every move losing is not a lesson in choice;
      - the second-best move does not lose by at least `bar`.
    """
    legal = board.legal_moves.count()
    if legal < 2:
        return None                      # forced is not a find (scope 21)
    top = _scores(eng, board, depth, 2)
    if len(top) < 2:
        return None
    (m1, raw1), (m2, raw2) = top[0], top[1]
    cp1, cp2 = clip(raw1), clip(raw2)
    if cp1 <= LOST_ALREADY:
        return None
    gap = cp1 - cp2
    if gap < bar:
        return None
    return {
        "san": board.san(m1),
        "uci": m1.uci(),
        "cp": cp1,
        "next_san": board.san(m2),
        "next_cp": cp2,
        "gap": gap,
        "legal_moves": legal,
    }


def every_move(eng: chess.engine.SimpleEngine, board: chess.Board, depth: int
               ) -> List[Tuple[chess.Move, int]]:
    """Every legal move scored, best first. The honest, expensive check.

    Not for the hot path: scoring all root moves to one depth is the slow search. It is
    here so a measurement can ask whether the cheap two-move test above tells the truth.
    """
    return _scores(eng, board, depth, board.legal_moves.count())


def full_verdict(eng: chess.engine.SimpleEngine, board: chess.Board, depth: int,
                 bar: int = BAR) -> Optional[Dict[str, Any]]:
    """the_only_move's answer, taken from a full scan instead of the top two."""
    legal = board.legal_moves.count()
    if legal < 2:
        return None
    rows = every_move(eng, board, depth)
    if len(rows) < 2:
        return None
    (m1, raw1), (m2, raw2) = rows[0], rows[1]
    cp1, cp2 = clip(raw1), clip(raw2)
    if cp1 <= LOST_ALREADY:
        return None
    gap = cp1 - cp2
    if gap < bar:
        return None
    return {"san": board.san(m1), "uci": m1.uci(), "cp": cp1, "next_san": board.san(m2),
            "next_cp": cp2, "gap": gap, "legal_moves": legal}


def agrees(eng: chess.engine.SimpleEngine, board: chess.Board, depth: int,
           bar: int = BAR) -> Dict[str, Any]:
    """Does the cheap test match the full scan? For the scope-21 measurement.

    multipv=2 and a full scan need not agree: a full scan makes the engine search every
    root move to the same depth, which can move the scores. This reports both so the
    cheap test is never trusted on faith.
    """
    cheap = the_only_move(eng, board, depth, bar)
    full = full_verdict(eng, board, depth, bar)
    return {
        "cheap_fires": cheap is not None,
        "full_fires": full is not None,
        "same_verdict": (cheap is None) == (full is None),
        "same_move": bool(cheap and full and cheap["uci"] == full["uci"]),
        "cheap": cheap,
        "full": full,
    }
