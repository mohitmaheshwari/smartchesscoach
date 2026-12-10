"""The coach's note and the tag on a review card agree with its caption, or go.

``card_reason.aligned_question`` compares subjects, which is too wide: a caption
about taking a free bishop and a note about losing a rook are both "material".
Found on 17.Qg3+: the caption said "Qxf6 takes the bishop", the note said "You
didn't calculate the opponent's response. There's a rook you can win back", and
the tag said "missed fork". These read what the caption claims, sentence by
sentence. Plain text work; nothing is added to a card here.
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

from services.card_reason import _motifs, same_reason, subjects

_SAN = r"(?:[KQRBN]?[a-h]?[1-8]?x?[a-h][1-8](?:=[QRBN])?|O-O-O|O-O)[+#]?"

# Sentences that grade the move or name the better one, and give no reason.
_BARE = re.compile(
    rf"^(?:In the [^,]+, )?(?:you played {_SAN}; {_SAN} was (?:the )?stronger(?: move)?(?: here)?"
    rf"|{_SAN} (?:was|is) (?:not the best move|better|stronger|an? [a-z ]*(?:mistake|blunder|inaccuracy))"
    rf"|{_SAN} (?:doesn't change much here|keeps you winning, but it was not the best move)"
    rf"|{_SAN} holds on longer.*|{_SAN} would have made things harder.*"
    rf"|This spot got hard.*|You were .*(?:losing|winning).*|{_SAN})$", re.I)

# The caption says the player loses something.
_LOST = re.compile(
    r"\b(?:wins?|takes?|taking|attacks?|skewer\w*|fork\w*|pins?) your (?!king)\w+"
    r"|\byour \w+ on [a-h][1-8] has nothing guarding it|\bso you lose\b|\bcosts you\b"
    r"|\blos(?:es|ing) (?:to|your|the|a)\b|\bhangs?\b"
    r"|\bguarding the .*? takes it\b", re.I)

_WIN_BACK = re.compile(
    r"\s*(?:There's an? \w+ you can win back|Can you find a way to win material back)[.;?]*")
_KING_FIRST = re.compile(
    r"\s*(?:Get your king safe(?: — castle)?|Think about king safety"
    r"|Your king needs to be safe first)[.;]*")

# Tags that name one tactic: the caption has to name it too.
_TACTIC_TAGS = {
    "missed_fork": "fork", "missed_pin": "pin", "missed_skewer": "skewer",
    "missed_discovered_attack": "discovered", "missed_mate": "mate",
}
_LOSS_TAGS = ("simple_hang", "tactical_seq_loss")
_REPLY_TAGS = ("threat_ignored", "overlooked_immediate_reply", "ignored_forcing_threat",
               "shallow_horizon_2ply", "broken_forcing_sequence")


def _sentences(caption: Optional[str]) -> List[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", caption or "") if s.strip()]


def gives_a_reason(caption: Optional[str]) -> bool:
    return any(not _BARE.match(s.rstrip(".!?")) for s in _sentences(caption))


def says_what_they_do(caption: Optional[str], played_san: str) -> bool:
    """The caption's reason is the opponent's answer to the move that was played."""
    if re.search(r"\b(?:That lets them|out of danger|to safety)\b", caption or ""):
        return True
    if loses_something(caption):
        return True
    for said in _sentences(caption):
        if played_san and re.search(
                rf"(?:^|\s){re.escape(played_san)}\s+(?:lets|allows|loses to|gives|leaves|runs into)\b"
                rf"|\bAfter {re.escape(played_san)},", said):
            return True
    return False


def loses_something(caption: Optional[str]) -> bool:
    return bool(_LOST.search(caption or ""))


def note_that_agrees(caption: Optional[str], note: Optional[Dict[str, Any]], *,
                     played_san: str, best_san: Optional[str]) -> Optional[Dict[str, Any]]:
    """The coach's note with what the caption contradicts taken out, or None."""
    if not note or not gives_a_reason(caption):
        return note
    lead, asked = str(note.get("narrative") or ""), str(note.get("question") or "")
    body = f"{lead} {asked}"
    if re.search(r"calculate the opponent's response|didn't (?:respond to|address) the opponent", body):
        if not says_what_they_do(caption, played_san):
            return None
    elif re.search(r"\bundefended\b|\bis hanging\b", lead):
        square = re.search(r"\bon ([a-h][1-8])\b", lead)
        if square and square.group(1) not in (caption or ""):
            return None
    elif re.search(r"mate threat|double attack|free capture", lead):
        if not same_reason(caption, lead, played_san=played_san, best_san=best_san):
            return None
    elif "doesn't have a clear purpose" in lead:
        return None
    plan = str(note.get("plan") or "")
    if not loses_something(caption):
        plan = _WIN_BACK.sub(" ", plan)
    if "king" not in subjects(caption):
        plan = _KING_FIRST.sub(" ", plan)
    plan = re.sub(r"\s+", " ", plan).strip().rstrip(";")
    return note if plan == note.get("plan") else {**note, "plan": plan}


def tags_that_disagree(caption: Optional[str], played_san: str) -> List[str]:
    """Tag subtypes this card must not show: the caption gives another reason."""
    if not gives_a_reason(caption):
        return []
    named = _motifs(caption)
    out = [tag for tag, motif in _TACTIC_TAGS.items() if motif not in named]
    if not loses_something(caption):
        out += _LOSS_TAGS
    if not says_what_they_do(caption, played_san):
        out += _REPLY_TAGS
    return out
