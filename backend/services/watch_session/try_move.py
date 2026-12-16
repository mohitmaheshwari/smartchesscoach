"""The viewer's own move at a stop: how good it is, and the line that follows it.

Mohit, 2026-12-09: "it asks me what do you play here; when I play my move, it doesn't
give me anything on that, that should be the starting point." (scope section 12)

Stockfish reads the move and plays its line; the board walker (lines.walk) names what
happens in it; the words are built here from those facts only, with no model, so every
sentence is checked by construction.

Mohit, 2026-12-16 (Step 7): "Watch becomes the teacher. Keep replies to one or two
sentences. Praise the best move properly. Give a hint before the answer." So the reply
is at most two sentences, never the line read out move by move; the best move is praised;
any other move gets what goes wrong with it and a hint, and the page lets the student
try once more before the coach's lines show the answer.
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

import chess
import chess.engine

from services.watch_session.lines import HYPO_PLAIN, LINE_PLIES, NAME, best, clip, san_line, score_move, walk
from services.watch_session.purpose import line_purposes

TRY_DEPTH = 16
BEST_LOSS = 20         # within this of the best move, it is the best move in words
GOOD = 60              # the picker's "good" (picker.GOOD)
FAIL = 150             # the picker's "fails" (picker.FAIL)
CLEARLY_BETTER = 150   # the picker's "still clearly better"


def _a(piece: str) -> str:
    return f"an {piece}" if piece[0] in "aeiou" else f"a {piece}"


def _parse(board: chess.Board, san: Optional[str]) -> Optional[chess.Move]:
    try:
        return board.parse_san(san) if san else None
    except ValueError:
        return None


def _hint(board: chess.Board, best_mv: Optional[chess.Move], mover_is_user: bool) -> Optional[str]:
    """A hint toward the best move that does not give it away: a check, else the piece to move."""
    if best_mv is None or best_mv not in board.legal_moves:
        return None
    if board.gives_check(best_mv):
        return "Hint: look for a check."
    piece = board.piece_at(best_mv.from_square)
    whose = "your" if mover_is_user else "their"
    return f"Hint: look at what {whose} {NAME[piece.piece_type]} on {chess.square_name(best_mv.from_square)} can do."


def _first_reason(w: Dict[str, Any], why: List[Optional[Dict[str, Any]]], mover_is_user: bool) -> Optional[str]:
    """What the move itself does, said after its name: what it takes, a mate, a fork, or its purpose."""
    events = {e["i"]: e for e in w.get("events") or []}
    motifs = [m for m in (events.get(0) or {}).get("motifs", []) if m not in ("trapped piece", "free piece")]
    if "mate" in motifs:
        return "and it is checkmate"
    took = next((c["took"] for c in w.get("captures") or [] if c["i"] == 0), None)
    theirs = "their" if mover_is_user else "your"
    if took and motifs:
        return f"taking {theirs} {took}, and it is {_a(motifs[0])}"
    if took:
        return f"taking {theirs} {took}"
    if motifs:
        return f"{_a(motifs[0])}"
    return (why[0] or {}).get("text") if why else None


def _what_goes_wrong(w: Dict[str, Any], sans: List[str], mover_is_user: bool) -> Optional[str]:
    """One sentence on the reply that punishes the move, when the board names one."""
    if len(sans) < 2:
        return None
    reply = sans[1]
    events = {e["i"]: e for e in w.get("events") or []}
    motifs = [m for m in (events.get(1) or {}).get("motifs", []) if m not in ("trapped piece", "free piece")]
    took = next((c["took"] for c in w.get("captures") or [] if c["i"] == 1), None)
    if mover_is_user:
        if "mate" in motifs:
            return f"After {sans[0]}, they have {reply}, and it is checkmate."
        if took:
            return f"After {sans[0]}, they can take your {took} with {reply}."
        if motifs:
            return f"After {sans[0]}, they have {reply}, {_a(motifs[0])}."
        return None
    if "mate" in motifs:
        return f"After {sans[0]}, you would have {reply}, and it is checkmate."
    if took:
        return f"After {sans[0]}, you could take their {took} with {reply}."
    if motifs:
        return f"After {sans[0]}, you would have {reply}, {_a(motifs[0])}."
    return None


def judge_try(eng: chess.engine.SimpleEngine, fen: str, san: str, mover_is_user: bool,
              lines: Optional[Dict[str, Dict[str, Any]]] = None, depth: int = TRY_DEPTH,
              best_move_san: Optional[str] = None) -> Dict[str, Any]:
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
    move_san = board.san(mv)
    best_san = board.san(B) if B else None

    key = None
    for k, ln in (lines or {}).items():
        if k in ("trap", "known_trap"):
            continue
        if (ln.get("san") or "").rstrip("+#") == move_san.rstrip("+#"):
            key = k
            break
    # The stop's own best move is the best move, whatever a fresh shallower search says:
    # G-S10-11 move 12, Nb5 was the stop's best and the page called it "a good move".
    stored_best = (best_move_san or "").rstrip("+#")
    is_best = B == mv or loss <= BEST_LOSS or (stored_best and stored_best == move_san.rstrip("+#"))

    user = board.turn if mover_is_user else not board.turn
    why = line_purposes(board, list(pv)[:len(sans)], user)
    them = "" if mover_is_user else " for them"
    target = _parse(board, stored_best) or B
    best_san = board.san(target) if target else best_san
    hint = _hint(board, target, mover_is_user)

    if is_best:
        tier = "best"
        reason = _first_reason(w, why, mover_is_user)
        say = f"Well found! {move_san} is the best move{them} here" + (f", {reason}." if reason else ".")
        return {"san": move_san, "tier": tier, "best_san": best_san, "key": key,
                "line": sans[:1], "say": say, "hint": None}
    if loss <= GOOD:
        tier = "good"
        say = f"{move_san} is a good move{them}. One move is a little stronger."
        return {"san": move_san, "tier": tier, "best_san": best_san, "key": key,
                "line": sans[:1], "say": say, "hint": hint}
    tier = "playable" if loss < FAIL or clip(cp) > CLEARLY_BETTER else "mistake"
    after = _what_goes_wrong(w, sans, mover_is_user)
    if after:
        say = after
        shown = sans[:2]
    elif tier == "mistake":
        say = f"There is a much stronger move{them} than {move_san} here."
        shown = sans[:1]
    else:
        say = f"{move_san} is playable{them}, but there is a stronger move."
        shown = sans[:1]
    return {"san": move_san, "tier": tier, "best_san": best_san, "key": key,
            "line": shown, "say": say, "hint": hint}
