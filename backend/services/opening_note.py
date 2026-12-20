"""What an opening lesson may say about the move that was really played.

The opening tree holds one written note per position. It was written for the
lesson, so it talks about the book move, about the other good moves, and about
the mistake most players make. On a review card that gave (R152, 466 games):

    "g6 was a small mistake. d5 was better. Nf6 stops e4 for a moment."
    "e5 meets White head on. c5, c6 and e6 are all good and popular replies."

Two better moves on one card, and a talk about moves nobody played. So a note
keeps only its opening sentences that are about this card: the move played, or
the book move when that IS the move the card calls better. Nothing left means
no note, and the card gives the engine's own reason.

Board and words only: no engine, no model, no database.
"""
from __future__ import annotations

import re
from typing import Optional, Set

import chess

_SAN = re.compile(r"(?<![\w.])(?:\.\.\.|…)?(O-O-O|O-O|[KQRBN][a-h]?[1-8]?x?[a-h][1-8]"
                  r"|[a-h]x[a-h][1-8]|[a-h][1-8])(?!\w)")
_SENTENCE = re.compile(r"(?<=[.!?])\s+(?=[A-Z0-9]|[a-h]x?[a-h]?[1-8]\b)")
# "Nf3 is just as good here", on a card that calls Nf3 a mistake.
_PRAISE = re.compile(
    r"\b(?:good|fine|sound|playable|reasonable|ok|okay|equally"
    r"|correct|right|better|nothing is lost|not a mistake|none of (?:those|them|these))\b", re.I)


# "e6 is clean -- it prepares d5": d5 is the next step, not another choice now.
_NEXT_STEP = re.compile(r"\b(?:prepar(?:es?|ing)|supports?|supporting)\s+(?:\.\.\.)?\S+?(?=[\s,.;:!?]|$)")
# "d5 stakes the claim in the middle." after the card's own reason says nothing new.
MIN_WORDS = 8


def _moves_named(board: chess.Board, sentence: str) -> Set[chess.Move]:
    """The moves the side to move could really play that this sentence names.
    A bare square ("aims at f7", "holds d4") is not a move unless it is legal."""
    out = set()
    for san in _SAN.findall(_NEXT_STEP.sub(" ", sentence)):
        try:
            out.add(board.parse_san(san))
        except ValueError:
            continue
    return out


def note_for_this_card(note: Optional[str], *, fen_before: str, played_san: str,
                       book_san: str, better_san: Optional[str]) -> Optional[str]:
    """The part of the tree's note that is true of this card, or None."""
    try:
        board = chess.Board(fen_before)
        played, book = board.parse_san(played_san), board.parse_san(book_san)
    except (ValueError, TypeError):
        return None
    try:
        better = board.parse_san(str(better_san or ""))
    except ValueError:
        better = None
    if played in (book, better):
        return None
    may_name = {played} | ({book} if book == better else set())
    kept, about = [], False
    for sentence in _SENTENCE.split(re.sub(r"\s+", " ", note or "").strip()):
        named = _moves_named(board, sentence)
        if not sentence or named - may_name:
            break                       # what follows leans on this sentence
        if named == {played} and _PRAISE.search(sentence):
            break
        about = about or bool(named)
        kept.append(sentence)
    said = " ".join(kept)
    return said if about and len(said.split()) >= MIN_WORDS else None
