"""One reason per review card; every part of the card follows it.

A game-review card has five parts that each used to pick their own reason: the
tag, the caption, the coach's question, the Why answer and the arrows. Found on
23.Qc3 of a Pirc: the tag said the king was attacked, the caption said a5 kicked
a bishop, the question asked about the king, the Why said the queen left a rook.

Two jobs, both plain board code (no engine, no model, no database):

  * ``free_move`` proves one reason end to end and returns the words and arrows
    for all five parts. It is the same on the card and behind the Why button.
  * ``align`` drops any part that talks about something the caption does not.

Nothing is invented: a part that cannot be matched to the caption is left out.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Sequence, Set

import chess

from services.caption_facts import PIECE_VALUE_CP, legal_exchange_gain

# A threat worth less than this is not a threat a student would feel.
MIN_THREAT_CP = 200


# ── what a sentence is about ────────────────────────────────────────────

_SUBJECTS = {
    "king": re.compile(r"\b(?:king|king's|castl\w+|checkmate|mates?|mating|in check)\b", re.I),
    "material": re.compile(
        r"\b(?:hang(?:s|ing)?|undefended|unguarded|guard(?:s|ed|ing)?|defend(?:s|ed|ing)?"
        r"|free|takes?|taking|captures?|win(?:s|ning)? (?:a|the|your|their|back|material)"
        r"|los(?:e|es|ing) (?:a|the|your|their)|fork\w*|pin(?:s|ned|ning)?|skewer\w*"
        r"|discovered|double attack|attacks?|attacking|threat\w*|falls|trapped|safe)\b", re.I),
    "opening": re.compile(r"\b(?:opening|develop\w*|bring\w* (?:a|your) .*? out|cent(?:er|re))\b", re.I),
    "structure": re.compile(r"\b(?:pawns?|isolated|doubled|backward|structure)\b", re.I),
    "endgame": re.compile(r"\b(?:endgame|passed pawn|promot\w+|queening|active king)\b", re.I),
    "activity": re.compile(
        r"\b(?:passive|active|retreat\w*|room|outpost|open file|better square|rim|develop\w*)\b", re.I),
}

# The tag's topic -> what the caption must be about for the tag to be true of it.
# A topic that is missing here names no single reason, so it never shows.
_TOPIC_SUBJECT = {
    "king_safety": {"king"},
    "piece_safety": {"material"},
    "missed_tactic": {"material"},
    "tactical_oversight": {"material"},
    "calculation_depth": {"material"},
    "piece_activity": {"activity"},
    "opening_knowledge": {"opening"},
    "endgame_technique": {"endgame"},
    "pawn_structure": {"structure"},
}


def subjects(text: Optional[str]) -> Set[str]:
    return {name for name, rx in _SUBJECTS.items() if rx.search(text or "")}


def allowed_topics(caption: Optional[str]) -> List[str]:
    """Tag topics the caption really talks about."""
    said = subjects(caption)
    return sorted(t for t, need in _TOPIC_SUBJECT.items() if need & said)


# ── the one reason we can prove outright ────────────────────────────────

def _name(board: chess.Board, square: int) -> str:
    piece = board.piece_at(square)
    return chess.piece_name(piece.piece_type) if piece else ""


def _capture_threats(board: chess.Board, side: chess.Color) -> Dict[int, int]:
    """square -> what `side` would win by taking there if it were its move."""
    work = board.copy(stack=False)
    if work.turn != side:
        if work.is_check():
            return {}
        work.push(chess.Move.null())
    out: Dict[int, int] = {}
    for move in work.legal_moves:
        if not work.is_capture(move) or work.is_en_passant(move) or move.to_square in out:
            continue
        gain = legal_exchange_gain(work, move.to_square, side)
        if gain > 0:
            out[move.to_square] = gain
    return out


def _parse(board: chess.Board, san: Optional[str]) -> Optional[chess.Move]:
    try:
        return board.parse_san(str(san or "").strip())
    except ValueError:
        return None


def _arrow(move: chess.Move, color: str) -> Dict[str, Any]:
    return {"from": chess.square_name(move.from_square),
            "to": chess.square_name(move.to_square), "color": color, "teach": True}


def free_move(
    fen_before: str,
    played_san: str,
    best_san: Optional[str],
    pv_after_played: Sequence[str],
) -> Optional[Dict[str, Any]]:
    """The better move made a threat first; the move played gave them a free move.

    Every clause is checked on the board:

      * the better move is quiet and newly threatens to win one of their pieces;
      * their reply to the move played is quiet, and threatens a piece of ours
        that the move played stopped guarding;
      * after the better move that same reply threatens nothing, does not deal
        with our threat, and our threat still wins the piece.
    """
    try:
        before = chess.Board(fen_before)
    except ValueError:
        return None
    us, them = before.turn, not before.turn
    played, best = _parse(before, played_san), _parse(before, best_san)
    if played is None or best is None or played == best or before.is_check():
        return None
    if before.is_capture(played) or before.is_capture(best) or before.gives_check(best):
        return None

    after_played = before.copy(stack=False)
    after_played.push(played)
    reply = _parse(after_played, (list(pv_after_played or []) or [None])[0])
    if reply is None or after_played.is_capture(reply) or after_played.gives_check(reply):
        return None
    reply_san = after_played.san(reply)

    # Their reply hits something of ours that the moved piece used to guard.
    hit = after_played.copy(stack=False)
    hit.push(reply)
    threats = {
        sq: cp for sq, cp in _capture_threats(hit, them).items()
        if cp >= MIN_THREAT_CP and reply.to_square in hit.attackers(them, sq)
        and sq != played.to_square
    }
    if not threats:
        return None
    target = max(threats, key=threats.get)
    if not (played.from_square in before.attackers(us, target)
            and played.to_square not in hit.attackers(us, target)
            and not hit.attackers(us, target)):
        return None

    # The better move makes a threat that was not there before.
    after_best = before.copy(stack=False)
    after_best.push(best)
    old = _capture_threats(before, us)
    ours = {
        sq: cp for sq, cp in _capture_threats(after_best, us).items()
        if cp >= MIN_THREAT_CP and sq not in old
        and best.to_square in after_best.attackers(us, sq)
    }
    if not ours:
        return None
    prize = max(ours, key=ours.get)

    # The same reply no longer works after it.
    if reply not in after_best.legal_moves or after_best.san(reply) != reply_san:
        return None
    answered = after_best.copy(stack=False)
    answered.push(reply)
    if target in _capture_threats(answered, them):
        return None
    capture = next((m for m in answered.legal_moves
                    if m.from_square == best.to_square and m.to_square == prize), None)
    if capture is None or legal_exchange_gain(
            answered, prize, us, first_move=capture) < MIN_THREAT_CP:
        return None

    mover, mine = _name(before, played.from_square), _name(hit, target)
    hitter, theirs = _name(after_best, best.to_square), _name(after_best, prize)
    tsq, psq = chess.square_name(target), chess.square_name(prize)
    played_san, best_san = before.san(played), before.san(best)
    return {
        "kind": "free_move",
        "caption": (
            f"{best_san} was better. It attacks their {theirs} on {psq}, so they must react. "
            f"{played_san} gives them time for {reply_san}, which attacks your {mine} on {tsq}."),
        "why": (
            f"Your {mover} was guarding your {mine} on {tsq}. After {played_san} it isn't, so "
            f"{reply_san} attacks a {mine} with no guard. If you play {best_san} first, "
            f"{reply_san} doesn't work: your {hitter} takes their {theirs}."),
        "idea": "You could have made a threat of your own first.",
        "question": f"What could you attack first, so they have no time for {reply_san}?",
        "hint": f"Look at their {theirs} on {psq}. Which of your moves hits it?",
        "badge": {"emoji": "⚔", "label": "Missed chance", "subtype_short": "attack first"},
        "better_move": best_san,
        "arrows": [
            _arrow(best, "blue"),
            _arrow(capture, "green"),
            _arrow(reply, "red"),
            _arrow(chess.Move(reply.to_square, target), "red"),
        ],
    }


# ── making the rest of the card follow ──────────────────────────────────

_WIN_BACK = "Can you find a way to win material back?"


def aligned_question(caption: Optional[str], question: Optional[Dict[str, Any]]
                     ) -> Optional[Dict[str, Any]]:
    """The coach's question, or None when it is about something else.

    A question that names no subject at all ("what was the threat?") is about
    nothing the caption could contradict, so it stays.
    """
    if not question:
        return question
    said = subjects(caption)
    # The opening sentence states the reason; the question only circles it.
    asked = subjects(question.get("narrative")) or subjects(question.get("question"))
    if asked and not (asked & said):
        return None
    if "material" not in said and _WIN_BACK in str(question.get("plan") or ""):
        # It assumes material was lost; the caption says no such thing.
        question = dict(question)
        question["plan"] = question["plan"].replace(_WIN_BACK, "").strip()
    return question


def _anchors(text: Optional[str], ignore: Set[str]) -> Set[str]:
    """The squares a sentence names, moves included, minus the two moves every part shares."""
    return set(re.findall(r"[a-h][1-8]", text or "")) - ignore


_MOTIFS = {
    "mate": r"\b(?:check)?mat(?:e|es|ing|ed)\b", "fork": r"\bfork|attacks two|both at once",
    "pin": r"\bpin(?:s|ned|ning)?\b", "skewer": r"\bskewer", "discovered": r"\bdiscover",
    "trapped": r"\btrap",
}


def _motifs(text: Optional[str]) -> Set[str]:
    return {m for m, rx in _MOTIFS.items() if re.search(rx, text or "", re.I)}


def same_reason(caption: Optional[str], other: Optional[str], *,
                played_san: str, best_san: Optional[str]) -> bool:
    """False when the two name different tactics, or squares they do not share."""
    one, two = _motifs(caption), _motifs(other)
    if ("mate" in one) != ("mate" in two) or (one and two and not one & two):
        return False
    shared = set(re.findall(r"[a-h][1-8]", f"{played_san} {best_san or ''}"))
    a, b = _anchors(caption, shared), _anchors(other, shared)
    return not (a and b) or bool(a & b)


def better_line(fen_before: str, best_san: Optional[str], pv_after_best: Sequence[str],
                plies: int = 4) -> List[str]:
    """The better move and the moves that follow it, each legal on the board.

    Stored lines start either with the better move or with the reply to it.
    """
    try:
        board = chess.Board(fen_before)
    except ValueError:
        return []
    first = _parse(board, best_san)
    if first is None:
        return []
    rest = list(pv_after_best or [])
    if rest and _parse(board, rest[0]) == first:
        rest = rest[1:]
    line: List[str] = []
    for san in [best_san, *rest][:plies]:
        move = _parse(board, san)
        if move is None:
            break
        line.append(board.san(move))
        board.push(move)
    return line


def why_answer(text: str, *, arrows: Optional[List[Dict[str, Any]]], played_san: str,
               best_san: Optional[str], move_number: int, fen_before: str) -> Dict[str, Any]:
    """The card's own reason, in the shape the Why button reads."""
    return {
        "found": True, "engine": "card", "text": text,
        "better_move": best_san, "direction": "card",
        "arrows": arrows or [],
        "move_number": move_number, "played_san": played_san, "fen_before": fen_before,
    }
