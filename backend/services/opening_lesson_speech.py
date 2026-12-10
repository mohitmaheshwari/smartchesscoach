"""What the coach says out loud in an opening lesson on the Play board.

The lesson library is written as notes ("Nf3 — develops, attacks e5."). On the
board the coach is talking to one student, so this adds, beside those notes:

  * a spoken line for every move and a spoken question, hand written for the
    openings students play most (data/opening_lesson_speech.json), and the
    notes with their move names and dashes taken off for the rest;
  * for a lesson from the student's own game: when it was, what they did, and,
    once they find it, what the better move does.

Nothing here decides chess: the moves are the lesson's, and the own-game words
are the opening coach's board-checked facts.
"""
from __future__ import annotations

import json
import re
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional

import chess

_FILE = Path(__file__).resolve().parent.parent / "data" / "opening_lesson_speech.json"
# The students are in India; "yesterday" is their yesterday.
_HERE = timezone(timedelta(hours=5, minutes=30))


@lru_cache(maxsize=1)
def _written() -> Dict[str, Any]:
    return json.loads(_FILE.read_text(encoding="utf-8"))


def spoken(note: Optional[str]) -> str:
    """A lesson note as a sentence: no move name in front, no dashes."""
    text = re.sub(r"^(?:[KQRBN]?[a-h]?x?[a-h][1-8][+#]?|O-O(?:-O)?)\s*(?:[—–.:-]|(?=\s))\s*",
                  "", str(note or "").strip())
    text = re.sub(r"\s*[—–]\s*", ", ", text).strip()
    return text[:1].upper() + text[1:]


def when_words(when: Optional[datetime], now: Optional[datetime] = None) -> str:
    """"Yesterday", "On Tuesday", "Last Tuesday", "A few weeks ago"."""
    if when is None:
        return "In one of your games"
    now = (now or datetime.now(timezone.utc)).astimezone(_HERE)
    day = when.astimezone(_HERE)
    days = (now.date() - day.date()).days
    if days <= 0:
        return "Today"
    if days == 1:
        return "Yesterday"
    if days <= 6:
        return f"On {day.strftime('%A')}"
    if days <= 13:
        return f"Last {day.strftime('%A')}"
    if days <= 20:
        return "A couple of weeks ago"
    return "A few weeks ago" if days <= 60 else "A while ago"


def add_line_speech(opening_key: str, chapter: Dict[str, Any]) -> None:
    """Give the main line its spoken words, move by move."""
    written = _written().get(opening_key) or {}
    said: List[Mapping[str, Any]] = written.get("steps") or []
    whole = True
    for i, step in enumerate(chapter.get("play") or []):
        mine = said[i] if i < len(said) and said[i]["move"] == step["move"] else None
        whole = whole and mine is not None
        step["speak"] = mine["speak"] if mine else spoken(step.get("say"))
        if step.get("ask"):
            step["question"] = (mine or {}).get("question") or spoken(step["ask"])
    # The closing words are about the last position, so they need the same line.
    chapter["speak_end"] = written.get("end") if whole else None


def add_own_game_speech(chapter: Dict[str, Any], obj: Mapping[str, Any],
                        when: Optional[datetime], now: Optional[datetime] = None) -> None:
    """The student's own position: when it was, what they did, what is better."""
    from services.opening_coach import allowed_fact, better_fact
    from services.opening_moments import _allowed, put

    last = chapter["play"][-1]
    last["question"] = "What would you play this time?"
    fen, better = obj["fen"], obj["better_san"]
    played, kind = obj.get("played_san"), obj.get("kind")
    moment = obj.get("moment") or {}
    start = when_words(when, now)
    start = start if start.endswith("games") else f"{start}, in one of your games"

    allowed: Mapping[str, Any] = {}
    if kind == "common_position":
        chapter["speak_start"] = "You reach this spot again and again. Let’s find your best move here."
    elif kind == "handled_well":
        chapter["speak_start"] = f"{start}, you found the best move here. Can you find it again?"
        last["question"] = "What did you play?"
    else:
        if moment.get("allows"):
            allowed = {"text": _allowed(moment), "keeps": moment.get("keeps"),
                       "piece": moment.get("piece")}
        elif not moment:
            allowed = allowed_fact(fen, played, better, obj.get("reply_san")) or {}
        often = int(obj.get("played_games", obj.get("games")) or 0) >= 2
        chapter["speak_start"] = " ".join(p for p in [
            f"{start}, you {_did(put(fen, played))} here.",
            "It wasn’t the first time." if often else None,
            _happened(allowed.get("text")) or "It cost you.",
            "Let’s find something better.",
        ] if p)

    fact = better_fact(fen, played, better, obj.get("line_san")) or {}
    if moment.get("type") == "mate" and moment.get("allows"):
        words = "It stops the checkmate."
    elif allowed.get("keeps") and allowed.get("piece") and (
            allowed["keeps"] == "left" or fact.get("type") in (None, "move", "capture", "saved")):
        words = f"Now your {allowed['piece']} is safe."
    elif fact.get("type") == "move":
        words = ""      # "it puts your queen on b6": they just did that
    elif fact.get("type") == "capture" and _attacked(fen, better):
        words = f"Your {_attacked(fen, better)} was under attack, so you took the {fact['piece']} with it."  # allow-noncentral-caption: board fact
    else:
        words = _as_this(fact.get("text") or "")
    last["speak"] = f"Yes, that’s the move. {words}".strip()


def _attacked(fen: str, san: str) -> Optional[str]:
    """The piece making this move, when the opponent was attacking it."""
    board = chess.Board(fen)
    start = board.parse_san(san).from_square
    if not board.is_attacked_by(not board.turn, start):
        return None
    return chess.piece_name(board.piece_type_at(start))


def _did(words: Optional[str]) -> str:
    words = re.sub(r"^put your pawn on ", "pushed your pawn to ", words or "")
    return re.sub(r"^put your (\w+) on ", r"moved your \1 to ", words)


def _happened(text: Optional[str]) -> str:
    text = re.sub(r"^Then your opponent takes ", "That let your opponent take ", text or "")
    text = re.sub(r"^Then your opponent has checkmate", "That let your opponent give checkmate", text)
    text = re.sub(r"^Then the (\w+) on [a-h][1-8] gives check and hits ", r"That let the \1 give check and attack ", text)
    text = re.sub(r"^Then the (\w+) on [a-h][1-8] hits ", r"That let the \1 attack ", text)
    text = text.replace("Your opponent gave checkmate next.", "The next move was checkmate.")
    text = re.sub(r"Your opponent found it\.$", "And your opponent saw it.", text)
    return re.sub(r"(?:Your opponent|They) missed it\.$", "Luckily, they didn’t see it.", text)


def _as_this(text: str) -> str:
    text = text.replace("The better move is to castle. Your king gets safe.", "Now your king is safe.")
    text = re.sub(r"Your (\w+) is under attack\. The better move fixes it\.", r"It saves your \1.", text)
    return text.replace("The better move", "It")
