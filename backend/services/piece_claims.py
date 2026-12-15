"""Does a sentence that says a piece is taken hold over the whole stored line?

One check for every place that says it: the review's opening words, the card
prover's reasons (services/card_reason.py), the free-piece tactic
(services/tactic_caption.py) and, last of all, whatever caption a card ships.

A sentence like "your rook on c5 has nothing guarding it, and their bishop
takes it" is true of the first move of the line. It is a lesson only when the
whole line leaves the rook lost: on a51c794e the student took a bishop back,
so the rook went for a bishop, not for nothing (services/line_balance.py).

    LOST         the piece really goes: the sentence stands.
    NOT_LOST     the line gives it back: say what the exchange really is, or
                 give another proved reason.
    CANNOT_TELL  no line, too short, or a mate: ask the student instead.

Board only: no engine, no model, no database.
"""
from __future__ import annotations

import re
from typing import Iterable, List, Optional, Sequence, Tuple

import chess

from services.line_balance import CANNOT_TELL, LOST, NOT_LOST, lost_or_not, taken_for_nothing

OK = "ok"

_MENTION = re.compile(r"\b(pawn|knight|bishop|rook|queen)s?(?: on ([a-h][1-8]))?\b")
# A verb that moves a piece from one side to the other, and what follows it.
_VERB = re.compile(
    r"\b(?:takes?|taken|taking|wins?|won|winning|loses?|lost|trap(?:s|ped)?|forks?|forking"
    r"|hangs?|nothing is guarding|nothing guards|grab)\b ?(?:(?:your|the|their|a|an|both|his|her) )?")
# Said after the piece it is about: "...your knight, and it has nowhere safe to go".
# ("attacks the queen and the rook at once" is not one: two pieces attacked is
# what the board shows, and the card says "fork" only when it is proved.)
_AFTER_IT = re.compile(r"nowhere safe|can only save|save both|\bhanging\b|\bundefended\b"
                       r"|nothing guarding it|nothing guards it|is free|for free|for nothing")
# "the exchange on c5 costs you a rook for a pawn", "leave them a knight down".
_COSTS = re.compile(r"\b(?:costs?|leaves?) (you|them) (?:a |an |two )?(knight|bishop|rook|queen)s?\b")
_AND = re.compile(r",? and (?:your |their |the |a |an )?")
_TYPES = {"knight": chess.KNIGHT, "bishop": chess.BISHOP, "rook": chess.ROOK, "queen": chess.QUEEN}

Claim = Tuple[int, Optional[int], Optional[str]]     # (piece type, square, "your"/"their"/None)


def _owner(text: str, start: int) -> Optional[str]:
    head = text[:start].rstrip().lower()
    for word in ("your", "their"):
        if head.endswith(word):
            return word
    return None


def claims(text: str) -> List[Claim]:
    """Each piece the text says may change hands (both, for a fork), with the
    owner word in front of it. Empty when what is taken is a pawn, a move, or
    nothing."""
    text = text or ""
    found: List[Tuple[str, Optional[str], int]] = []     # (piece, square, where)
    for verb in _VERB.finditer(text):
        rest = text[verb.end():]
        if re.match(r"it\b", rest):
            # "it" is in the same sentence as the verb.
            head = text[:verb.start()]
            cut = max(head.rfind(". "), head.rfind("? "), head.rfind("! "))
            cut = cut + 2 if cut >= 0 else 0
            before = [m for m in _MENTION.finditer(head) if m.start() >= cut]
            # "their bishop takes it": the piece just before the verb is the
            # one taking; "it" is the one before that.
            if before and re.fullmatch(r"\s*(?:(?:can|could|will|would|then|now|just|simply)\s*)*",
                                       text[before[-1].end():verb.start()]):
                before.pop()
            if before:
                m = before[-1]
                found.append((m.group(1), m.group(2), m.start()))
            continue
        at = verb.end()
        m = _MENTION.match(rest)
        while m:
            found.append((m.group(1), m.group(2), at + m.start()))
            # "forks your knight on c3 and your rook on a1": both.
            at += m.end()
            joined = _AND.match(text[at:])
            if not joined:
                break
            at += joined.end()
            m = _MENTION.match(text[at:])
    for cue in _AFTER_IT.finditer(text):
        # What is hit, not what hits it: from the last "attacks" before the cue.
        head = text[:cue.start()]
        hits = list(re.finditer(r"\battacks\b", head))
        start = hits[-1].end() if hits else 0
        for m in _MENTION.finditer(head[start:]):
            found.append((m.group(1), m.group(2), start + m.start()))
    for m in _COSTS.finditer(text):
        found.append((m.group(2), None, -1 if m.group(1) == "you" else -2))
    out: List[Claim] = []
    for piece, square, where in found:
        if piece == "pawn":
            continue
        owner = {-1: "your", -2: "their"}.get(where) or _owner(text, where)
        claim = (_TYPES[piece], chess.parse_square(square) if square else None, owner)
        if claim not in out:
            out.append(claim)
    return out


def taken(text: str) -> List[Tuple[int, Optional[int]]]:
    """(piece type, square or None) of each piece the text says may change hands."""
    return [(kind, square) for kind, square, _ in claims(text)]


def verdict(fen: str, line: Sequence[str], said: Iterable, ours_first: bool) -> str:
    """OK when the stored line leaves the claimed piece lost, else line_balance's
    word for it. ours_first: the first move of `line` is the side that takes."""
    found = capture_in(fen, line, said, ours_first)
    if found is None:
        return CANNOT_TELL
    result = lost_or_not(fen, line, found)[0]
    return OK if result == LOST else result


def capture_in(fen: str, line: Sequence[str], said: Iterable, ours_first: bool) -> Optional[int]:
    """Where in `line` the taking side first takes a claimed piece, or None."""
    said = [(c[0], c[1]) for c in said]
    try:
        board = chess.Board(fen)
        for i, move_san in enumerate(line):
            move = board.parse_san(str(move_san))
            takers_move = (i % 2 == 0) if ours_first else (i % 2 == 1)
            piece = board.piece_at(move.to_square)
            if takers_move and piece is not None and any(
                    piece.piece_type == kind and (square is None or move.to_square == square)
                    for kind, square in said):
                return i
            board.push(move)
    except ValueError:
        pass
    return None


def caption_holds(text: str, *, fen_before: str, played_san: str, best_san: Optional[str],
                  pv_after_played: Sequence[str], pv_after_best: Sequence[str],
                  reader_is_mover: bool = True) -> Tuple[str, Optional[Tuple[List[str], int]]]:
    """(OK | NOT_LOST | CANNOT_TELL, (line, where the piece is taken) or None) for
    every piece a card's words say is taken.

    A piece of the side that moved is taken in the line after the move played.
    A piece of the other side is taken by the mover: after the better move when
    there is one, else in the line played. Whose piece it is comes from the
    words ("your", "their", read from the reader's side) or from the board.
    """
    said = claims(text)
    if not said:
        return OK, None
    try:
        before = chess.Board(fen_before)
        played = before.parse_san(played_san)
    except ValueError:
        return CANNOT_TELL, None
    mover = before.turn
    after = before.copy(stack=False)
    after.push(played)
    groups = {True: [], False: [], None: []}      # the mover's, the other side's, unknown
    for kind, square, owner in said:
        side = None
        if owner is not None:
            readers = mover if reader_is_mover else not mover
            side = readers if owner == "your" else (not readers)
        elif square is not None:
            piece = after.piece_at(square) or before.piece_at(square)
            side = piece.color if piece else None
        groups[None if side is None else side == mover].append((kind, square))
    played_line = [played_san, *(pv_after_played or [])]
    best_line = ([best_san, *(pv_after_best or [])]
                 if best_san and best_san != played_san else [])
    # A piece of theirs is taken by the move played when it is a capture
    # ("Nxf6 wins the rook for nothing"), else after the better move.
    theirs_first = [(played_line, True), (best_line, True)] if before.is_capture(played) \
        else [(best_line, True), (played_line, True)]
    tries = {True: [(played_line, False)], False: theirs_first}
    tries[None] = tries[True] + tries[False]
    worst: Tuple[str, Optional[Tuple[List[str], int]]] = (OK, None)
    for key, group in groups.items():
        if not group:
            continue
        result: Tuple[str, Optional[Tuple[List[str], int]]] = (CANNOT_TELL, None)
        for line, ours_first in tries[key]:
            at = capture_in(fen_before, line, group, ours_first) if line else None
            if at is not None:
                word = lost_or_not(fen_before, line, at)[0]
                if word == CANNOT_TELL and at == 0 and line is played_line and len(line) == 1:
                    # No line is stored after the move (the engine stores none
                    # after its own choice, and often none after a good move it
                    # only slightly prefers another to): the board is all there
                    # is, so the piece was there for the taking, and no more.
                    word = LOST if taken_for_nothing(fen_before, line[:1]) else CANNOT_TELL
                result = (OK if word == LOST else word, (list(line), at))
                break
        if result[0] != OK and (worst[0] == OK
                                or (worst[0] == NOT_LOST and result[0] == CANNOT_TELL)):
            worst = result
    return worst


def reason_holds(*, fen_before: str, played_san: str, best_san: str,
                 pv_after_played: Sequence[str], pv_after_best: Sequence[str],
                 reason) -> str:
    """OK, or NOT_LOST / CANNOT_TELL, for the piece a card_reason reason says is
    taken. The capture is looked for in the stored line: ours after the better
    move ({"better": ...}), theirs after the move played ({"played": ...})."""
    text = " ".join(str(reason.get(k) or "") for k in ("played", "better", "then"))
    said = taken(text)
    if not said:
        return OK
    theirs = bool(reason.get("played"))
    line = ([played_san, *(pv_after_played or [])] if theirs
            else [best_san, *(pv_after_best or [])])
    return verdict(fen_before, line, said, ours_first=not theirs)


_VALUE = {"pawn": 1, "knight": 3, "bishop": 3, "rook": 5, "queen": 9}
_ORDER = ("queen", "rook", "bishop", "knight", "pawn")


def _some(names: Sequence[str]) -> str:
    """"a bishop", "a bishop and a pawn", "two pawns"."""
    words = {2: "two", 3: "three", 4: "four"}
    parts = []
    for name in _ORDER:
        count = list(names).count(name)
        if count == 1:
            parts.append(f"{'an' if name[0] in 'aeiou' else 'a'} {name}")
        elif count > 1:
            parts.append(f"{words.get(count, str(count))} {name}s")
    return " and ".join(parts)


def what_comes_back(fen_before: str, line: Sequence[str], at: int) -> Optional[str]:
    """For a piece taken at `line[at]` that the line does NOT leave lost: what its
    side gets back, when that is clearly less than it gave: "a bishop" for a
    rook, or "a bishop for a knight and two pawns" when more than the one piece
    went. None for a fair trade, a tangle of captures, or no line."""
    from services.line_balance import exchange

    if lost_or_not(fen_before, line, at)[0] != NOT_LOST:
        return None
    swap = exchange(fen_before, line, at)
    if not swap:
        return None
    gave, got = swap
    if len([n for n in gave if n != "pawn"]) != 1 or not got:
        return None
    if sum(_VALUE[n] for n in gave) - sum(_VALUE[n] for n in got) < 2:
        return None
    if len(gave) == 1:
        return _some(got)
    return f"{_some(got)} for {_some(gave)}"


def _sentences(text: str) -> List[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", (text or "").strip()) if s]


# The words that call a piece free: the claim class this check guards.
FREE = re.compile(
    r"free piece|nothing guard|for nothing|for free|nothing (?:can )?takes? (?:it )?back"
    r"|nothing of (?:theirs|yours) guards|no defender|\bhang(?:s|ing)?\b|unguarded|undefended"
    r"|nothing is guarding|\bgrab it\b"
    r"|\blets? \S+ (?:take|win) your|\btakes it\b|\bwins? (?:your|their|the) (?:knight|bishop|rook|queen)"
    r"|\b(?:costs?|leaves?) (?:you|them) (?:a |an |two )?(?:knight|bishop|rook|queen)",
    re.I)


_UNEVEN_LESSON = "Before you take or leave a piece, count what you give and what you get back."
# A lesson that only makes sense if the piece really was free.
_FREE_LESSON = re.compile(r"nothing guarding them|no defender|nothing guards|nothing of theirs"
                          r"|undefended|pieces are guarded|leaves a piece", re.I)
_SAID_BETTER = re.compile(r"^\S+ was (?:better|stronger)(?: here)?\.$")


def hold_caption(caption: Optional[str], *, fen_before: str, played_san: str,
                 best_san: Optional[str], pv_after_played: Sequence[str],
                 pv_after_best: Sequence[str], reader_is_mover: bool,
                 ask: bool) -> Optional[str]:
    """The caption with every sentence that calls a piece free held over the
    whole stored line, or None when every such sentence holds.

    LOST: the sentence stays. NOT_LOST: it says what really comes back, when
    the line shows that plainly. Otherwise the sentence goes, and on a fault
    card with a better move (`ask`) the better move gets the reason the card
    prover proves over the same line, or the student is asked what it does."""
    from services.caption_pipeline import _ends_with_lesson

    parts = _sentences(caption or "")
    lesson = parts.pop() if len(parts) > 1 and _ends_with_lesson(" ".join(parts)) else None
    # "Their Rxe5 allows a free piece: play Kxe5." names no piece itself; it
    # stands or falls with the sentence after it.
    joined: List[List[str]] = []
    for sentence in parts:
        if joined and re.search(r"free piece", joined[-1][-1], re.I) and not claims(joined[-1][-1]):
            joined[-1].append(sentence)
        else:
            joined.append([sentence])
    out: List[str] = []
    changed = unsure = uneven = False
    for group in joined:
        text = " ".join(group)
        if not (FREE.search(text) and claims(text)):
            out.append(text)
            continue
        word, where = caption_holds(text, fen_before=fen_before, played_san=played_san,
                                    best_san=best_san, pv_after_played=pv_after_played,
                                    pv_after_best=pv_after_best, reader_is_mover=reader_is_mover)
        if word == OK:
            out.append(text)
            continue
        changed = True
        said = (_what_really_happens(fen_before, where, reader_is_mover, played_san)
                if word == NOT_LOST and where else None)
        if said:
            out.append(said)
            uneven = True
        else:
            unsure = True
    if not changed:
        return None
    if unsure and ask and best_san and best_san != played_san:
        named = any(re.match(rf"{re.escape(best_san)} was (?:better|stronger) \S", s) for s in out)
        out = [s for s in out if not _SAID_BETTER.match(s)]
        than = "" if any(played_san in s for s in out) else f" than {played_san}"
        reason = None if named else _better_reason(fen_before, played_san, best_san,
                                                   pv_after_played, pv_after_best)
        if named:
            pass                       # the card already gives the better move and its reason
        elif reason and reason.get("better"):
            out.append(f"{best_san} was better{than} \u2014 {reason['better']}.")
        elif reason and reason.get("played"):
            out.append(f"{reason['played']} {best_san} was better{than}.")
        else:
            out.append(f"{best_san} was better{than}. What does it do that {played_san} does not?")
    # A lesson about free pieces, left after the free piece is gone, goes too.
    out = [s for s in out if claims(s) or not _FREE_LESSON.search(s)]
    if lesson and _FREE_LESSON.search(lesson):
        lesson = _UNEVEN_LESSON if uneven else None
    if not out:
        # Never a blank card: the capture itself is still true.
        out = [_what_it_took(fen_before, played_san, reader_is_mover)]
    return " ".join(out + ([lesson] if lesson else [])).strip()


def _what_it_took(fen_before: str, played_san: str, reader_is_mover: bool) -> str:
    """"Kxd5 takes the knight." -- what the move did, with no claim about after."""
    try:
        board = chess.Board(fen_before)
        move = board.parse_san(played_san)
        kind = (chess.PAWN if board.is_en_passant(move)
                else board.piece_type_at(move.to_square))
    except ValueError:
        kind = None
    if not kind:
        return f"Count what each side can take after {played_san}."
    whose = "the" if reader_is_mover else "your"
    return f"{played_san} takes {whose} {chess.piece_name(kind)}."


def _better_reason(fen_before, played_san, best_san, pv_after_played, pv_after_best):
    """The card prover's reason, held over the same whole line."""
    from services.card_reason import proved_reason

    try:
        return proved_reason(fen_before, played_san, best_san, list(pv_after_played or []),
                             list(pv_after_best or []))
    except Exception:                                   # noqa: BLE001
        return None


def _what_really_happens(fen_before: str, where: Tuple[List[str], int],
                         reader_is_mover: bool, played_san: str) -> Optional[str]:
    """"Their bishop takes your rook on c5, and you get only a bishop back.\""""
    line, at = where
    back = what_comes_back(fen_before, line, at)
    if not back:
        return None
    try:
        board = chess.Board(fen_before)
        mover = board.turn
        for san in line[:at]:
            board.push_san(str(san))
        move = board.parse_san(str(line[at]))
    except ValueError:
        return None
    taker, victim = board.piece_at(move.from_square), board.piece_at(move.to_square)
    if taker is None or victim is None:
        return None
    reader = mover if reader_is_mover else (not mover)
    own = "Your" if taker.color == reader else "Their"
    other = "your" if victim.color == reader else "their"
    loser = "you" if victim.color == reader else "they"
    sq = chess.square_name(move.to_square)
    first = f"After {played_san}, " if at == 1 else ""
    own = own if not first else own.lower()
    return (f"{first}{own} {chess.piece_name(taker.piece_type)} takes {other} "
            f"{chess.piece_name(victim.piece_type)} on {sq}, and {loser} get only {back}"
            f"{'' if ' for ' in back else ' back'}.")
