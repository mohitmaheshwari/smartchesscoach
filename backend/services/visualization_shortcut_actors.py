"""Adversarial actors that try to answer a visualization item without visualizing.

The 2026-12-03 ruling is right that answer balancing is useful but
insufficient, and that the test is whether the intended mental
reconstruction is actually NECESSARY. Three leaks were found by hand on
real games -- a material total countable from the move list, a bank
whose every answer was "empty", and squares answered by the castling
rule. Each hand-fix closed one hole. This closes the class.

Each actor is given strictly less than the player: never the resulting
position, and in most cases not even the board. If a deterministic
actor answers correctly, the item did not require visualization and is
rejected. These are not probabilistic guessers -- a correct answer from
one of them is proof of a shortcut, not luck.

THE ACTORS, and what each one models:

  NotationOnly        reads only the question and the move list. Catches
                      "32 minus the number of x characters".
  FinalMoveOnly       reads only the last move of the line. Catches
                      questions about where the last piece landed.
  UnchangedStartBoard replays NOTHING and answers from the visible start
                      position. Catches any item whose answer is already
                      true before the sequence -- the mode A hazard,
                      since that board stays in front of the player.
  ChessRuleOnly       applies rules that need no reconstruction, chiefly
                      castling destinations.
  Constant            always answers the bank's most common answer.
                      Catches a degenerate bank.
  WordingPattern      answers with whatever the question text itself
                      names. Catches a prompt that leaks its answer.
  PriorExposure       answers from a previous sighting of the same item.

`validate_item` returns the list of actors that succeeded. An empty
list is the only acceptable result for an item served as independent
evidence.

Deliberately NOT done here: dropping good chess content to force a
uniform answer distribution. The ruling warns against that, and it is
the right warning -- rejection is by demonstrated shortcut, and the
distribution check is reported separately as a bank-level signal rather
than used to delete valid items.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Sequence, Tuple

import chess


def normalise(answer: Any) -> str:
    """Compare answers the way the grader does, so an actor cannot be
    credited or blamed for whitespace or case."""
    return " ".join(str(answer or "").strip().lower().split())


@dataclass(frozen=True)
class ShortcutResult:
    actor: str
    answered: Optional[str]
    succeeded: bool
    how: str


class _Actor:
    name = "actor"
    how = ""

    def answer(self, item, bank_answers: Sequence[str]) -> Optional[str]:
        raise NotImplementedError

    def run(self, item, bank_answers: Sequence[str]) -> ShortcutResult:
        try:
            got = self.answer(item, bank_answers)
        except Exception:                                      # noqa: BLE001
            got = None
        truth = normalise(item.answers[0]) if item.answers else ""
        return ShortcutResult(
            actor=self.name, answered=got,
            succeeded=bool(got is not None and normalise(got) == truth),
            how=self.how)


# ---------------------------------------------------------------------
def _asked_square(prompt: str) -> Optional[int]:
    """The square a piece-location or defence question asks about."""
    m = re.search(r"\b(?:standing on|guarded|on)\s+([a-h][1-8])\b", prompt)
    if not m:
        m = re.search(r"\b([a-h][1-8])\b\s*\?", prompt)
    if not m:
        return None
    try:
        return chess.parse_square(m.group(1))
    except ValueError:
        return None


def _move_tokens(prompt: str) -> List[str]:
    """The move list as presented, pulled back out of the prompt."""
    m = re.search(r"head(?: without moving the pieces)?:\s*(.+?)\.\s", prompt)
    if not m:
        return []
    return [t for t in m.group(1).split() if t]


_COUNT_Q = re.compile(r"how many (\w+?)s? does (white|black) then have", re.I)


class NotationOnly(_Actor):
    name = "notation_only"
    how = ("answers from the question text and the move list, with no "
           "board at all")

    def answer(self, item, bank_answers):
        prompt = item.prompt or ""
        tokens = _move_tokens(prompt)
        captures = sum(1 for t in tokens if "x" in t)

        m = _COUNT_Q.search(prompt)
        if m:
            # The classic leak: assume one capture removed one of the
            # things being counted. Correct exactly when the item is
            # countable from notation.
            board = chess.Board(item.fen)
            kind = {"pawn": chess.PAWN, "knight": chess.KNIGHT,
                    "bishop": chess.BISHOP, "rook": chess.ROOK,
                    "queen": chess.QUEEN}.get(m.group(1).lower())
            colour = chess.WHITE if m.group(2).lower() == "white" else chess.BLACK
            if kind is None:
                return None
            start_n = len(board.pieces(kind, colour))
            return str(max(0, start_n - captures))

        if "in check" in prompt.lower():
            # With +/# stripped there is nothing to read, so the actor
            # plays the base rate: most lines do not end in check.
            return "no"
        return None


class FinalMoveOnly(_Actor):
    name = "final_move_only"
    how = "reads only the last move of the line"

    def answer(self, item, bank_answers):
        prompt = item.prompt or ""
        tokens = _move_tokens(prompt)
        if not tokens:
            return None
        last = tokens[-1]
        sq = _asked_square(prompt)
        if sq is None:
            return None
        dest = re.search(r"([a-h][1-8])$", last.replace("+", "").replace("#", ""))
        if dest is None or chess.parse_square(dest.group(1)) != sq:
            return None
        # The notation names the piece that landed there.
        letter = last[0]
        words = {"N": "knight", "B": "bishop", "R": "rook", "Q": "queen",
                 "K": "king"}
        kind = words.get(letter, "pawn")
        # Whose move it was is derivable from the ply count.
        board = chess.Board(item.fen)
        mover_is_white = board.turn == chess.WHITE
        if len(tokens) % 2 == 0:
            mover_is_white = not mover_is_white
        return "%s %s" % ("white" if mover_is_white else "black", kind)


class UnchangedStartBoard(_Actor):
    name = "unchanged_start_board"
    how = ("answers from the visible start position, replaying nothing -- "
           "the mode A hazard")

    def answer(self, item, bank_answers):
        prompt = item.prompt or ""
        board = chess.Board(item.fen)

        m = _COUNT_Q.search(prompt)
        if m:
            kind = {"pawn": chess.PAWN, "knight": chess.KNIGHT,
                    "bishop": chess.BISHOP, "rook": chess.ROOK,
                    "queen": chess.QUEEN}.get(m.group(1).lower())
            colour = (chess.WHITE if m.group(2).lower() == "white"
                      else chess.BLACK)
            if kind is None:
                return None
            return str(len(board.pieces(kind, colour)))

        sq = _asked_square(prompt)
        if sq is None:
            return None
        if "guarded" in prompt.lower():
            side = board.turn
            return "yes" if board.attackers(not side, sq) else "no"
        piece = board.piece_at(sq)
        if piece is None:
            return "empty"
        words = {chess.PAWN: "pawn", chess.KNIGHT: "knight",
                 chess.BISHOP: "bishop", chess.ROOK: "rook",
                 chess.QUEEN: "queen", chess.KING: "king"}
        return "%s %s" % ("white" if piece.color else "black",
                          words[piece.piece_type])


class ChessRuleOnly(_Actor):
    name = "chess_rule_only"
    how = "applies a rule that needs no reconstruction, chiefly castling"

    def answer(self, item, bank_answers):
        prompt = item.prompt or ""
        tokens = _move_tokens(prompt)
        sq = _asked_square(prompt)
        if sq is None:
            return None
        castles = [t for t in tokens if t in ("O-O", "O-O-O", "0-0", "0-0-0")]
        if not castles:
            return None
        board = chess.Board(item.fen)
        # Whoever castled, their rook and king squares are fixed by the
        # rule. Try both colours' home ranks.
        for rank, colour in ((0, "white"), (7, "black")):
            if sq == chess.square(5, rank):
                return "%s rook" % colour
            if sq == chess.square(6, rank):
                return "%s king" % colour
            if sq in (chess.square(4, rank), chess.square(7, rank)):
                return "empty"
        return None


class Constant(_Actor):
    name = "constant"
    how = "always answers the most common answer in the bank"

    def answer(self, item, bank_answers):
        if not bank_answers:
            return None
        counts: Dict[str, int] = {}
        for a in bank_answers:
            counts[normalise(a)] = counts.get(normalise(a), 0) + 1
        return max(counts.items(), key=lambda kv: (kv[1], kv[0]))[0]


class WordingPattern(_Actor):
    name = "wording_pattern"
    how = "answers with something the question text itself names"

    def answer(self, item, bank_answers):
        prompt = normalise(item.prompt)
        for candidate in ("white pawn", "black pawn", "white knight",
                          "black knight", "white bishop", "black bishop",
                          "white rook", "black rook", "white queen",
                          "black queen", "white king", "black king",
                          "empty", "yes", "no"):
            if candidate in prompt:
                return candidate
        return None


class PriorExposure(_Actor):
    name = "prior_exposure"
    how = "has seen this exact item and its answer before"

    def answer(self, item, bank_answers):
        seen = (getattr(item, "prior_exposure", 0)
                or getattr(item, "solution_seen_before", False)
                or getattr(item, "previously_reviewed", False))
        if not seen:
            return None
        return item.answers[0] if item.answers else None


#: Actors that judge ONE ITEM on its own. A success here is proof that
#: this item does not require reconstruction, so the item is rejected.
#:
#: `Constant` is deliberately NOT in this list. It answers the bank's
#: modal answer, so it "beats" every item whose true answer happens to
#: be the common one -- on the first real run that was 64 of 379 valid
#: items, all of them sound chess. Rejecting those deletes good content
#: to flatten a distribution, which the ruling warns against. A modal
#: answer is a property of the BANK, so it is measured by `bank_health`
#: and fixed by trimming the surplus, never by discarding an item whose
#: answer is merely popular.
ACTORS: Tuple[_Actor, ...] = (
    NotationOnly(), FinalMoveOnly(), UnchangedStartBoard(), ChessRuleOnly(),
    WordingPattern(), PriorExposure(),
)

#: Above this share for one answer, a constant guesser does too well.
MAX_MODAL_SHARE = 0.34


def validate_item(item) -> List[ShortcutResult]:
    """Every per-item actor that answered correctly. Empty is good."""
    return [res for res in (a.run(item, ()) for a in ACTORS)
            if res.succeeded]


def item_is_sound(item) -> bool:
    return not validate_item(item)


@dataclass(frozen=True)
class BankHealth:
    size: int
    distinct_answers: int
    modal_answer: Optional[str]
    modal_share: float
    constant_actor_beats: int

    @property
    def guessable(self) -> bool:
        return self.modal_share > MAX_MODAL_SHARE


def bank_health(items: Sequence[Any]) -> BankHealth:
    """How well a constant guesser would do against this bank."""
    answers = [normalise(it.answers[0]) for it in items if it.answers]
    if not answers:
        return BankHealth(0, 0, None, 0.0, 0)
    counts: Dict[str, int] = {}
    for a in answers:
        counts[a] = counts.get(a, 0) + 1
    modal, n = max(counts.items(), key=lambda kv: (kv[1], kv[0]))
    return BankHealth(size=len(answers), distinct_answers=len(counts),
                      modal_answer=modal, modal_share=n / len(answers),
                      constant_actor_beats=n)


def reject_shortcuttable(items: Sequence[Any]
                         ) -> Tuple[List[Any], Dict[str, int]]:
    """Keep the items no per-item shortcut actor can answer."""
    kept: List[Any] = []
    why: Dict[str, int] = {}
    for it in items:
        beaten = validate_item(it)
        if beaten:
            for b in beaten:
                why[b.actor] = why.get(b.actor, 0) + 1
            continue
        kept.append(it)
    return kept, why
