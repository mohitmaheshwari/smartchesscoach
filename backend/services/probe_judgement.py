"""How good is the reply he named? The table for "What will they play?".

The opponent_reply probe asks what the opponent will play. Every legal reply
was scored once, offline (scripts/score_probe_replies.py), and judged once
(scripts/build_probe_judgements.py); this module only reads the result, so no
engine runs while a student waits.

A reply is judged AGAINST THE BEST REPLY, never on its own: in all 40
positions the side answering is already losing (the student's move has just won
something), so "that loses" would be true of every move and teach nothing.

The distance is in points of winning chance (severity.win_prob_from_cp, 0-100):

  best        up to 2 behind: as good as the top move
  also_good   up to 5
  playable    up to 15
  blunder     more than that

In a lost position that scale is squashed, so two board facts can pull a move
down (coordinator, 20 Dec): it gives up more pieces than the best reply, or it
allows a forced mate the best reply avoids. See build_probe_judgements.py.

Best and also_good count as right.
"""
from __future__ import annotations

import json
import logging
import os
from functools import lru_cache
from typing import Any, Dict, List, Mapping, Optional, Sequence

import chess

from services.severity import win_prob_from_cp

logger = logging.getLogger(__name__)

TIERS = ("best", "also_good", "playable", "blunder")
RIGHT = frozenset({"best", "also_good"})
CUTS = (2.0, 5.0, 15.0)
TABLE_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                          "data", "probe_judgements.json")


def chance(row: Mapping[str, Any]) -> float:
    """Winning chance, 0-100, for the side to move."""
    if row.get("mate") is not None:
        return 100.0 if row["mate"] > 0 else 0.0
    return 100.0 * win_prob_from_cp(row["cp"])


def points_behind(rows: Sequence[Mapping[str, Any]]) -> Dict[str, float]:
    """uci -> how far each move is behind the best one of the SAME search."""
    top = max(chance(r) for r in rows)
    return {r["uci"]: top - chance(r) for r in rows}


def tier(points: float) -> int:
    """Index into TIERS."""
    return sum(points > c for c in CUTS)


# ------------------------------------------------------------------ serving

@lru_cache(maxsize=1)
def load_table() -> Dict[str, Dict[str, Any]]:
    """item_id -> its judged replies. Empty when the file is missing: the
    probe then grades on the stored answer alone, as it did before."""
    try:
        with open(TABLE_PATH, encoding="utf-8") as fh:
            return json.load(fh)["items"]
    except Exception as exc:  # noqa: BLE001 - never the reason a probe fails
        logger.error("[probe] no judgement table: %s", exc)
        return {}


def _entry(item_id: str, fen: str) -> Optional[Dict[str, Any]]:
    """The item's row, only for the exact position it was judged on."""
    row = load_table().get(item_id)
    return row if row and row["fen"] == fen else None


def right_moves(item_id: str, fen: str) -> List[str]:
    """Every reply that counts as right, in SAN, the one we show first."""
    row = _entry(item_id, fen)
    if not row:
        return []
    good = [u for u, m in row["moves"].items() if m["judgement"] in RIGHT]
    good.sort(key=lambda u: u != row["best"])
    return [row["moves"][u]["san"] for u in good]


def is_retired(item_id: str, fen: str) -> bool:
    """No longer asked, because it can teach nothing. Its id still resolves."""
    return bool((_entry(item_id, fen) or {}).get("retired"))


def findable(item_id: str, fen: str, level: int) -> Optional[float]:
    """The share of players at `level` who find a right reply, 0-1, as Maia
    sees them (worked out offline, build_probe_judgements.py). None when it
    was not measured.

    Maia has one answer for everyone under 900, and the table stops at 1500:
    a 600 gets the 900 share, a 2000 the 1500 share."""
    shares = (_entry(item_id, fen) or {}).get("findable")
    if not shares:
        return None
    return shares[min(shares, key=lambda k: (abs(int(k) - level), int(k)))]


def _played_uci(fen: str, answer: Optional[str]) -> str:
    if not answer:
        return ""
    board = chess.Board(fen)
    for read in (board.parse_san, chess.Move.from_uci):
        try:
            mv = read(answer.strip())
        except ValueError:
            continue
        if mv in board.legal_moves:
            return mv.uci()
    return ""


def _shown(move: Mapping[str, Any]) -> List[str]:
    return move["pv"].split()[:move["show"]]


def judge_reply(item_id: str, fen: str, answer: Optional[str], answered_none: bool = False) -> Dict[str, Any]:
    """What the page shows after the answer. Call it only AFTER grading.

    judgement is None when he named no move ("I'm not sure", skipped, "it's
    checkmate"); the best move and its reason still come back. line_uci starts
    with the move he played, or with the best one when he played none.
    """
    out: Dict[str, Any] = {"judgement": None, "played_san": "", "played_uci": "", "best_san": "",
                           "best_uci": "", "why_played": "", "why_best": "", "line_uci": []}
    try:
        board = chess.Board(fen)
    except ValueError:      # his answer must still be saved
        return out
    if board.is_checkmate():
        king = chess.square_name(board.king(board.turn))
        out["why_best"] = f"It is checkmate. Their king on {king} is in check and they have no legal move."
        return out
    row = _entry(item_id, fen)
    if not row:
        return out
    best = row["moves"][row["best"]]
    out.update(best_san=best["san"], best_uci=row["best"], why_best=best["why"], line_uci=_shown(best))
    if answered_none:
        out["why_played"] = "It is not checkmate. They still have a move."
        return out
    uci = _played_uci(fen, answer)
    played = row["moves"].get(uci)
    if played:
        out.update(judgement=played["judgement"], played_san=played["san"], played_uci=uci,
                   why_played=played["why"], line_uci=_shown(played))
    # The best reply set against the wrong one most players choose -- unless
    # he chose it himself, and is told so already.
    against = row.get("against")
    if against and against["uci"] != uci:
        out["why_best"] = f"{out['why_best']} {against['text']}".strip()
    return out
