"""Does the Remember line teach a habit the stop's own lines back?

Rated 18 Dec (WATCH\\luna_rating.md): the commonest fault in 120 shown stops
(41) was a Remember line that teaches the wrong thing. It is built from
whatever move the script named, not from why the move cost. Three shapes
can be read off the stop's lines:

  lesson_move_does_not_work   it offers a move of the viewer's as the thing
                              to look for ("look for a check: here Qd5+ would
                              give check"), but every line that has that move
                              ends level or worse for the viewer.
  count_on_a_trade_that_cost_nothing
                              "count the pieces each side gives up: here you
                              gave a knight and got a knight and a pawn" --
                              the line it counts did not cost the viewer.
  rule_from_one_move          "When they play b4, look for ...": a rule for
                              later games built from one move's name.

New scripts are sent back (writer.code_checks). A saved script keeps its stop
and loses only the Remember line (view.public_stop).
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

import chess

from services.watch_session.false_claims import LEVEL, SAN, SAN_RE, _bare, _lines, _replay

_RULE_FROM_ONE_MOVE = re.compile(r"^\s*when\s+(?:they|your opponent)\s+plays?\s+" + SAN + r"\b", re.I)
_COUNT = re.compile(r"\bcount\b", re.I)
_OFFERED = re.compile(r"^[+#]?,?\s+(?:would|could|can)(?:\s+have)?\s+(?:give|given|gives|check|checked|fork|forked|"
                      r"win|won|pin|pinned|attack|attacked|take|taken|met|led|lead)\b(?!\s+(?:your|you)\b)", re.I)


def _viewer(stop: Dict[str, Any]) -> Optional[chess.Color]:
    try:
        side = chess.Board(stop["fen"]).turn
    except Exception:  # noqa: BLE001
        return None
    return side if stop.get("is_user") else (not side)


def _for_viewer(stop: Dict[str, Any], value: Any) -> Optional[float]:
    """A number stored for the stop's mover, turned to the viewer's side."""
    if not isinstance(value, (int, float)):
        return None
    return value if stop.get("is_user") else -value


def _viewer_moves(stop: Dict[str, Any], viewer: chess.Color) -> Dict[str, List[Dict[str, Any]]]:
    """For every move the viewer makes in any line: the lines it is in."""
    out: Dict[str, List[Dict[str, Any]]] = {}
    for line in _lines(stop):
        for board, mv in _replay(stop["fen"], list(line["line_san"])):
            if board.turn == viewer:
                out.setdefault(_bare(board.san(mv)), []).append(line)
    return out


def remember_problems(ans: Dict[str, Any], stop: Dict[str, Any]) -> List[Dict[str, Any]]:
    rem = (ans or {}).get("remember") or ""
    viewer = _viewer(stop)
    if not rem or viewer is None:
        return []
    out: List[Dict[str, Any]] = []
    if _RULE_FROM_ONE_MOVE.search(rem):
        out.append({"beat": "remember", "check": "rule_from_one_move",
                    "detail": "a habit for later games cannot hang on one move's name"})
    mine = _viewer_moves(stop, viewer)
    example = rem.split(":", 1)[1] if ":" in rem else rem
    played = next((b for b in stop.get("branches") or [] if b.get("label") == "played"), None)
    played_end = _for_viewer(stop, (played or {}).get("cp_at_end_for_mover"))

    def works(line: Dict[str, Any]) -> Optional[bool]:
        end = _for_viewer(stop, line.get("cp_at_end_for_mover"))
        if end is None:
            return None
        if line is played or played_end is None:
            return end > LEVEL            # his punishment inside the played line: it must win something
        return end > played_end           # another line: better than what really happened

    for m in SAN_RE.finditer(example):
        # Only a move OFFERED as the thing to find ("Qd5+ would give check"), not one named as a
        # warning ("Bd3 let Rxd3+ take your bishop", "h5 cost you a knight").
        if not _OFFERED.match(example[m.end():]):
            continue
        lines = mine.get(_bare(m.group(0)))
        if not lines:
            continue                      # not a move of his in these lines
        verdicts = [v for v in (works(line) for line in lines) if v is not None]
        if verdicts and not any(verdicts):
            out.append({"beat": "remember", "check": "lesson_move_does_not_work",
                        "detail": f"{m.group(0)} is offered as the move to find, but no line with it ends "
                                  f"better for the viewer than what was played"})
            break
    # New scripts: the Remember line names the habit's move (writer.packet gives the habit).
    if ans.get("_habit_move") and not re.search(r"\b" + re.escape(_bare(ans["_habit_move"])) + r"\b", rem):
        out.append({"beat": "remember", "check": "remember_not_the_habit",
                    "detail": f"the habit to teach here shows {ans['_habit_move']}; the remember line does not name it"})
    if _COUNT.search(rem):
        for m in SAN_RE.finditer(example):
            line = next((l for l in _lines(stop) if any(_bare(s) == _bare(m.group(0)) for s in l["line_san"])), None)
            if line is None:
                continue
            worth = _for_viewer(stop, line.get("material_for_mover"))
            if worth is not None and worth >= 0:
                out.append({"beat": "remember", "check": "count_on_a_trade_that_cost_nothing",
                            "detail": "the trade it counts did not cost the viewer anything"})
            break
        else:
            # "here you gave a knight and got a knight and a pawn": no move named, the played line counted
            played = next((b for b in stop.get("branches") or [] if b.get("label") == "played"), None)
            worth = _for_viewer(stop, (played or {}).get("material_for_mover"))
            if re.search(r"\byou gave\b", example, re.I) and worth is not None and worth >= 0:
                out.append({"beat": "remember", "check": "count_on_a_trade_that_cost_nothing",
                            "detail": "the trade it counts did not cost the viewer anything"})
    return out
