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
        if (mine or {}).get("question"):
            # Some lines in the library have no question of their own, and a
            # lesson that asks nothing cannot be given on the board.
            step["question"] = mine["question"]
            step["ask"] = step.get("ask") or mine["question"]
        elif step.get("ask"):
            step["question"] = spoken(step["ask"])
    # The closing words are about the last position, so they need the same line.
    chapter["speak_end"] = written.get("end") if whole else None


def add_own_game_speech(chapter: Dict[str, Any], obj: Mapping[str, Any],
                        when: Optional[datetime], now: Optional[datetime] = None,
                        row: Optional[Mapping[str, Any]] = None) -> None:
    """The student's own position: when it was, what they did, what is better.
    `row` is the stored engine row for it, when there is one."""
    from services.opening_coach import allowed_fact, better_fact
    from services.opening_moments import _allowed, put

    last = chapter["play"][-1]
    last["question"] = "What would you play this time?"
    fen, better = obj["fen"], obj["better_san"]
    played, kind = obj.get("played_san"), obj.get("kind")
    moment = obj.get("moment") or {}
    start = when_words(when, now)
    start = start if start.endswith("games") else f"{start}, in one of your games"

    fact = better_fact(fen, played, better, obj.get("line_san")) or {}
    good = _good_reason(fen, played, better, row)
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
            _happened(allowed.get("text")) or _what_was_missed(fen, played, better, fact, good),
            "Let’s find something better.",
        ] if p)

    if moment.get("type") == "mate" and moment.get("allows"):
        words = "It stops the checkmate."
    elif allowed.get("keeps") and allowed.get("piece") and (
            allowed["keeps"] == "left" or fact.get("type") in (None, "move", "capture", "saved")):
        words = f"Now your {allowed['piece']} is safe."
    elif good and not (fact.get("type") == "develop" and good.startswith("it attacks the pawn")):
        words = f"{good[:1].upper()}{good[1:]}."
    elif fact.get("type") == "develop":
        words = _brings_out(fen, better, fact)
    elif fact.get("type") == "move":
        # "it puts your queen on b6" is no news: they just did that.
        words = _steps_away(fen, better)
    elif fact.get("type") == "capture":
        words = _swap(fen, better) or _as_this(fact["text"])
    else:
        words = _as_this(fact.get("text") or "")
    last["speak"] = f"Yes, that’s the move. {words}".strip()


# The game review's reasons for the better move that hold up on their own here.
_GOOD = {"better_attacks", "better_hits_a_pawn", "takes_attacker", "centre_pawn"}


def _good_reason(fen: str, played: Optional[str], better: str,
                 row: Optional[Mapping[str, Any]]) -> Optional[str]:
    """What the better move does, proved by the game review's reasons."""
    from services.card_reason import _better_reason, _parse

    board = chess.Board(fen)
    mine, best = _parse(board, played), _parse(board, better)
    if mine is None or best is None or mine == best:
        return None
    row = row if row and row.get("move") == played and row.get("best_move") == better else {}
    reason = _better_reason(board, mine, best, list(row.get("pv_after_played") or []),
                            list(row.get("pv_after_best") or []))
    return reason["better"] if reason and reason["kind"] in _GOOD else None


def _minors_at_home(board: chess.Board, colour: chess.Color) -> int:
    from services.opening_coach import _MINOR_HOME

    return sum(board.piece_at(square) == chess.Piece(kind, colour)
               for kind, squares in _MINOR_HOME[colour].items() for square in squares)


def _what_was_missed(fen: str, played: str, better: str, fact: Mapping[str, Any],
                     good: Optional[str]) -> str:
    """Why their move was not the best one, from the board. Said before they
    look for the better move, so it never names it. Empty when the board
    shows no reason."""
    from services.opening_coach import _MINOR_HOME, _under_fire

    board = chess.Board(fen)
    mine, best = board.parse_san(played), board.parse_san(better)
    me, mover = board.turn, board.piece_type_at(mine.from_square)
    kind, piece = fact.get("type"), fact.get("piece")
    if kind == "free":
        return f"There was a {piece} you could take for free."
    if kind == "win_back":
        return f"You could have won a {piece} back."
    if kind == "take_back":
        return "You could have taken back."
    if kind == "saved":
        after = board.copy(stack=False)
        after.push(best)
        spots = [sq for sq in _under_fire(board, me)
                 if sq not in _under_fire(after, me) and sq != mine.from_square
                 and chess.piece_name(board.piece_type_at(sq)) == piece]
        if len(spots) == 1:
            return f"Your {piece} on {chess.square_name(spots[0])} was already under attack."
    if kind == "castle" and not board.is_castling(mine):
        return "Your king was still in the middle."
    if good and good.endswith(" at once"):
        return "You had a chance to attack two pieces at once."
    if kind == "attack":
        return f"You had a chance to attack their {piece}."
    new_piece = kind == "develop"
    if new_piece and mover in _MINOR_HOME[me] and mine.from_square not in _MINOR_HOME[me][mover]:
        return f"That {chess.piece_name(mover)} had moved before, and other pieces were still waiting to come out."
    if new_piece and mover == chess.QUEEN and _minors_at_home(board, me) >= 3:
        return "Your queen came out before your other pieces were ready."
    if (mover == chess.PAWN and chess.square_file(mine.from_square) in (5, 6)
            and not board.is_capture(mine) and board.king(me) == (chess.E1 if me else chess.E8)
            and best.from_square != mine.from_square):
        return "That pawn was helping to keep your king safe."
    if new_piece:
        return f"Your {piece} was still waiting to come out."
    return ""


def _brings_out(fen: str, better: str, fact: Mapping[str, Any]) -> str:
    """The better move brings out a piece, and what else it does."""
    from services.card_reason import _better_hits_a_pawn

    board = chess.Board(fen)
    move = board.parse_san(better)
    out = f"It brings out your {fact['piece']}"
    after = board.copy(stack=False)
    after.push(move)
    if after.is_check():
        return f"{out}, and it’s check."
    hit = _better_hits_a_pawn(board, move)
    if hit:
        return f"{out}, and {hit['better']}."

    def can_castle(position: chess.Board) -> bool:
        position = position.copy(stack=False)
        position.turn, position.ep_square = board.turn, None
        return any(position.is_castling(m) for m in position.legal_moves)
    if can_castle(after) and not can_castle(board):
        return f"{out}, so you can castle next."
    return f"{out}, a piece that hadn’t moved yet."


def _steps_away(fen: str, better: str) -> str:
    """The better move takes a piece out of a cheaper piece's reach."""
    board = chess.Board(fen)
    move, me = board.parse_san(better), board.turn
    mover = board.piece_type_at(move.from_square)
    if mover not in _WORTH:
        return ""

    def chased(position: chess.Board, square: chess.Square) -> bool:
        return any(_WORTH.get(position.piece_type_at(s), 99) < _WORTH[mover]
                   for s in position.attackers(not me, square))
    after = board.copy(stack=False)
    after.push(move)
    safe = not after.is_attacked_by(not me, move.to_square)
    if chased(board, move.from_square) and safe:
        return f"Now your {chess.piece_name(mover)} is safe."
    return ""


# What a student counts with. A bishop and a knight are worth the same.
_WORTH = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}


def _swap(fen: str, san: str) -> Optional[str]:
    """A capture they can take back, said as the swap it is. None when they
    can't take back, or when the swap gives up more than it wins."""
    board = chess.Board(fen)
    move, them = board.parse_san(san), not board.turn
    mine, taken = board.piece_type_at(move.from_square), board.piece_type_at(move.to_square)
    attackers = [board.piece_type_at(s) for s in board.attackers(them, move.from_square)]
    board.push(move)
    can_take_back = any(m.to_square == move.to_square for m in board.legal_moves)
    if not (can_take_back and mine in _WORTH and taken in _WORTH):
        return None
    if _WORTH[taken] < _WORTH[mine]:
        return None
    mine_name, taken_name = chess.piece_name(mine), chess.piece_name(taken)
    if _WORTH[taken] > _WORTH[mine]:
        swap = f"swap your {mine_name} for their {taken_name}, and come out ahead"
    else:
        swap = f"swap your {mine_name} for their {taken_name} and lose nothing"
    if not attackers:
        return f"You {swap}."  # allow-noncentral-caption: board fact
    threat = chess.piece_name(min(attackers))
    return f"Their {threat} was attacking your {mine_name}. So you {swap.replace('your ' + mine_name, 'it')}."  # allow-noncentral-caption: board fact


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
