"""The viewer's own move at a stop: how good it is, and the line that follows it.

Mohit, 2026-12-09: "it asks me what do you play here; when I play my move, it doesn't
give me anything on that, that should be the starting point." (scope section 12)

Stockfish reads the move and plays its line; the board walker (lines.walk) names what
happens in it; the words are built here from those facts only, with no model, so every
sentence is checked by construction. The line's moves are each named once, in order, so
the voice can land each move as it says it (scope section 11).
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

import chess
import chess.engine

from services.watch_session.lines import (HYPO_PLAIN, LINE_PLIES, best, clip, end_cp, san_line, score_move,
                                          walk)
from services.watch_session.purpose import line_purposes

TRY_DEPTH = 16
BEST_LOSS = 20         # within this of the best move, it is the best move in words
GOOD = 60              # the picker's "good" (picker.GOOD)
FAIL = 150             # the picker's "fails" (picker.FAIL)
CLEARLY_BETTER = 150   # the picker's "still clearly better"
LEVEL = 50             # the writer's "about level" band (writer.LEVEL)
BETTER = 150           # the writer's "a little better" band (writer.BETTER)


def _verdict(cp_for_mover: int, mover_is_user: bool) -> str:
    if abs(cp_for_mover) <= LEVEL:
        return "you are about level"
    you = (cp_for_mover > 0) == mover_is_user
    if abs(cp_for_mover) <= BETTER:
        return "you are a little better" if you else "your opponent is a little better"
    return "you are better" if you else "your opponent is better"


def _a(piece: str) -> str:
    return f"an {piece}" if piece[0] in "aeiou" else f"a {piece}"


def _sentences(w: Dict[str, Any], sans: List[str], mover_is_user: bool,
               why: Optional[List[Optional[Dict[str, Any]]]] = None) -> List[str]:
    """One sentence per move of the shown line: who plays it, what the board names, and
    why it is played when the board proves a reason (scope section 15)."""
    caps = {c["i"]: c for c in w.get("captures") or []}
    events = {e["i"]: e for e in w.get("events") or []}
    out = []
    for i, san in enumerate(sans):
        by_mover = i % 2 == 0
        by_user = by_mover == mover_is_user
        who = "you" if by_user else "your opponent"
        if i == 0:
            s = f"{'You' if by_user else 'Your opponent'} {'play' if by_user else 'plays'} {san}"
        elif not by_mover and i == 1:
            s = f"{'You' if by_user else 'Your opponent'} {'answer' if by_user else 'answers'} {san}"
        else:
            s = f"Then {who} {'play' if by_user else 'plays'} {san}"
        c = caps.get(i)
        if c:
            s += f", taking {'their' if by_user else 'your'} {c['took']}"
        e = events.get(i)
        motifs = []
        if e:
            motifs = [m for m in e["motifs"] if m not in ("trapped piece", "free piece")]
            if "mate" in motifs:
                s += ", and it is checkmate"
            elif motifs:
                s += f", {_a(motifs[0])}"
            for t in e.get("trapped") or []:
                s += f", and {'their' if by_user else 'your'} {t['piece']} is trapped"
        reason = why[i] if why and i < len(why) else None
        if reason and not motifs:
            s += f", {reason['text']}"
        out.append(s + ".")
    return out


def judge_try(eng: chess.engine.SimpleEngine, fen: str, san: str, mover_is_user: bool,
              lines: Optional[Dict[str, Dict[str, Any]]] = None, depth: int = TRY_DEPTH) -> Dict[str, Any]:
    """The words and the line for the viewer's move `san` in the stop position `fen`.

    mover_is_user: the side to move is the viewer's (else the viewer is guessing the
    opponent's move). lines: the stop's own lines, so a move that is one of them says so.
    Raises ValueError for a move that is not legal here."""
    board = chess.Board(fen)
    try:
        mv = board.parse_san(san)
    except ValueError as exc:
        raise ValueError(f"not a legal move here: {san}") from exc
    B, best_cp, _ = best(eng, board, depth)
    cp, pv = score_move(eng, board, mv, depth)
    if B == mv:
        cp = best_cp
    loss = max(0, clip(best_cp) - clip(cp))
    w = walk(board, list(pv)[:LINE_PLIES], board.turn, max_plain=HYPO_PLAIN)
    sans = san_line(board, list(pv))[:w["shown_plies"]] or [board.san(mv)]
    after_cp = end_cp(eng, w, board.turn)
    move_san = board.san(mv)
    best_san = board.san(B) if B else None
    them = "" if mover_is_user else " for them"

    if B == mv or loss <= BEST_LOSS:
        tier, head = "best", f"{move_san} is the best move{them} here."
    elif loss <= GOOD:
        tier, head = "good", f"{move_san} is a good move{them}."
    elif loss < FAIL:
        tier, head = "playable", f"{move_san} is playable{them}, but {best_san} is better."
    elif clip(cp) > CLEARLY_BETTER:
        tier, head = "playable", f"{move_san} still keeps {'you' if mover_is_user else 'them'} better, but {best_san} is much stronger."
    else:
        tier, head = "mistake", f"{move_san} is a mistake{them}. {best_san} is much better."

    key = None
    for k, ln in (lines or {}).items():
        if k in ("trap", "known_trap"):
            continue
        if (ln.get("san") or "").rstrip("+#") == move_san.rstrip("+#"):
            key = k
            break
    note = {"played": "It is what was played in the game.",
            "stronger": "Stronger players look at it too.",
            "your_level": "It is a natural move at your level.",
            "your_level_2": "It is a natural move at your level.",
            "book": "It is a main move of the opening.",
            "looks_free": "It is the capture the coach stops on here.",
            "best": None}.get(key) if key else None

    user = board.turn if mover_is_user else not board.turn
    why = line_purposes(board, list(pv)[:len(sans)], user)
    say = [head] + ([note] if note else []) + _sentences(w, sans, mover_is_user, why)
    say.append(f"At the end of this line, {_verdict(after_cp, mover_is_user)}.")
    return {"san": move_san, "tier": tier, "best_san": best_san, "key": key,
            "line": sans, "say": " ".join(say)}
