"""What a student's own words say that the board can check.

chessguru_tasks/HOME_AND_MY_COACH.md, sections 16-18 (Mohit, 14 Dec). The
real talk: "When you played Qd4, what were you looking at?" -- "I was setting
up mate on f2." -- "Thank you. That tells me more than the move does." -- and
the same advice again. Every typed answer got that reply
(home_two_student.reply_turns, "Nothing is read into them").

This file reads the words for what a board can settle -- a square, a move,
a piece, and a few plain words (mate, fork, check, attack, take, defend,
"did not see", the clock) -- and settles it on the position with python-chess. No
model reads chess here. What the words name that a board cannot check is
left as words: the caller asks one follow-up question instead.

Every claim is about HIS idea, so it is read on the position after his move
with the turn handed back to him ("if they did nothing"). That is a null move,
which python-chess plays as a real board; it is not legal when his move gave
check, and then nothing about his next move is claimed.

Pure: the same words and position always read the same, so a reload replays
the same reply (home_two_student._reply).
"""
from __future__ import annotations

import re
from typing import Any, Dict, List, Optional

import chess

PIECES = {"pawn": chess.PAWN, "knight": chess.KNIGHT, "bishop": chess.BISHOP,
          "rook": chess.ROOK, "queen": chess.QUEEN, "king": chess.KING}

# The plain words, in the order a reply looks at them. A student writes
# "checkmate", "mate", "mating"; "check" alone is a different claim.
_GROUPS = (
    ("mate", r"\b(?:check)?mat(?:e|es|ed|ing)\b"),
    ("unsure", r"not sure|\bno idea\b|do ?n[o']?t know|dont know|\bdunno\b"),
    ("missed", r"did ?n[o']?t see|didnt see|never saw|\bmissed\b|overlook|forgot"),
    ("fork", r"\bfork"),
    ("check", r"\bchecks?\b|\bchecking\b"),
    ("attack", r"\battack|\bpressure\b|\baim(?:ing|ed)?\b|\btarget|go(?:ing)? after|\bhit(?:ting)?\b|\bthreat"),
    ("take", r"\btak(?:e|es|ing|en)\b|\btook\b|\bcaptur|\bwin(?:ning)?\b|\bwon\b|\bgrab|\bpick(?:ing|ed)? up\b"),
    ("defend", r"\bdefend|\bprotect|\bguard|\bsav(?:e|ing)\b|\bcover"),
    ("time", r"\btime\b|\bclock\b|\brush|\bhurr|\bquick|\bfast\b|\bseconds?\b|\bblitz\b|\bflag"),
)
_SQUARE = re.compile(r"(?<![a-z0-9])([a-h][1-8])(?![a-z0-9])")
# A move as a student types it: Qxf2, qxf2, Nf3+, exd5, O-O. Plain squares
# are squares, not moves.
_MOVE = re.compile(r"(?<![A-Za-z0-9])(O-O-O|O-O|0-0-0|0-0|[KQRBNkqrbn][a-h]?[1-8]?x?[a-h][1-8](?:=[QRBNqrbn])?"
                   r"|[a-h]x[a-h][1-8](?:=[QRBNqrbn])?)[+#]?(?![A-Za-z0-9])")
_PIECE_WORD = re.compile(r"\b(pawn|knight|bishop|rook|queen|king)s?\b")
# "my knight", "with the knight": the piece that forks, not one it hits.
_OWN_PIECE = re.compile(r"\b(?:my|with(?: (?:my|a|the))?)\s+(?:pawn|knight|bishop|rook|queen|king)s?\b")
# A move written in words: "c1 to a3", "c1-a3", "bishop to a3", "bishop c1 to a3".
# 2026-12-24, Mohit's screenshot: "I wanted to attack the queen with bishop c1 to a3"
# was read as an attack on c1 by the pawn he had just moved ("Your pawn on a4 does
# not reach c1 from there"). The squares of a move are the move's, never a target.
_FROM_TO = re.compile(r"(?<![a-z0-9])([a-h][1-8])\s*(?:-|–|->|to)\s*([a-h][1-8])(?![a-z0-9])")
_PIECE_TO = re.compile(r"\b(knight|bishop|rook|queen|king)\s+(?:to|goes to|on to|into)\s+([a-h][1-8])(?![a-z0-9])")
_LETTER = {"knight": "N", "bishop": "B", "rook": "R", "queen": "Q", "king": "K"}


def words(said: Any) -> Dict[str, Any]:
    """{squares, moves, pieces, groups}, in the order he wrote them."""
    text = str(said or "")
    low = text.lower()
    found = [(m.start(), m.group(1)) for m in _MOVE.finditer(text)]
    # Squares inside a move he typed are that move's, not separate squares.
    bare = _MOVE.sub(" ", text).lower()
    found += [(m.start(), m.group(1) + m.group(2)) for m in _FROM_TO.finditer(bare)]
    bare = _FROM_TO.sub(" ", bare)
    found += [(m.start(), _LETTER[m.group(1)] + m.group(2)) for m in _PIECE_TO.finditer(bare)]
    bare = _PIECE_TO.sub(" ", bare)
    moves = [t for _, t in sorted(found)]
    return {
        "squares": [chess.parse_square(s) for s in _SQUARE.findall(bare)],
        "moves": moves,
        "pieces": [PIECES[p] for p in _PIECE_WORD.findall(low)],
        "groups": [g for g, rx in _GROUPS if re.search(rx, low)],
    }


def his_next(after: chess.Board) -> Optional[chess.Board]:
    """The position after his move with the move handed back to him: what
    his idea threatened if they did nothing. None after a check."""
    if after.is_check():
        return None
    board = after.copy(stack=False)
    board.push(chess.Move.null())
    return board


def parse(board: chess.Board, token: str) -> Optional[chess.Move]:
    """A move as he typed it, on this board, or None. "qxf2" is read as
    Qxf2; a lower-case "b" is tried as a bishop and as the b-pawn."""
    if re.fullmatch(r"[a-h][1-8][a-h][1-8]", token):
        # "c1 to a3": from and to; the piece is whatever stands on c1.
        move = chess.Move.from_uci(token)
        if move in board.legal_moves:
            return move
        promo = chess.Move.from_uci(token + "q")
        return promo if promo in board.legal_moves else None
    token = token.replace("0", "O").rstrip("+#")
    tries = [token]
    if token[:1] in "kqrnb" and len(token) > 2:
        tries.append(token[0].upper() + token[1:])
    for t in tries:
        t = re.sub(r"=([qrbn])", lambda m: "=" + m.group(1).upper(), t)
        try:
            return board.parse_san(t)
        except ValueError:
            continue
    return None


def mates(board: chess.Board, square: Optional[int] = None) -> List[chess.Move]:
    """Every move that is checkmate here, landing on `square` if given."""
    out = []
    for move in board.legal_moves:
        if square is not None and move.to_square != square:
            continue
        board.push(move)
        if board.is_checkmate():
            out.append(move)
        board.pop()
    return out


def mate_threat(board_before: chess.Board, played: chess.Move) -> Optional[chess.Move]:
    """The checkmate his move set up: one he could play next if they did
    nothing, and could not play before his move. None when there is none."""
    after = board_before.copy(stack=False)
    after.push(played)
    nxt = his_next(after)
    if nxt is None:
        return None
    # A mate he could already play before this move is not one it set up.
    already = {m.to_square for m in mates(board_before.copy(stack=False))}
    new = [m for m in mates(nxt) if m.to_square not in already]
    return new[0] if new else None


def describe(board: chess.Board, move: chess.Move) -> str:
    """One true sentence about a move of his on this board (his turn)."""
    from services.progress_two import can_be_won

    san = board.san(move)
    taken = board.piece_type_at(move.to_square) if board.is_capture(move) else None
    if board.is_en_passant(move):
        taken = chess.PAWN
    board.push(move)
    try:
        if board.is_checkmate():
            return f"{san} would be checkmate."
        if taken:
            line = f"{san} takes their {chess.piece_name(taken)}."
        elif board.is_check():
            line = f"{san} is check."
        else:
            line = f"{san} is possible there."
        mover = board.piece_at(move.to_square)
        if mover is not None and mover.piece_type != chess.KING and can_be_won(board, move.to_square):
            line += f" But then your {chess.piece_name(mover.piece_type)} could be taken."
        return line
    finally:
        board.pop()


def _fork_named(said: Any) -> List[int]:
    """The pieces of theirs a fork claim names: "forking their queen and
    rook" -> queen, rook. His own forking piece ("my knight") is left out."""
    low = _OWN_PIECE.sub(" ", str(said or "").lower())
    at = re.search(r"\bfork", low)
    after = _PIECE_WORD.findall(low[at.start():]) if at else []
    return sorted({PIECES[p] for p in (after or _PIECE_WORD.findall(low))})


def _hits(board: chess.Board, square: int, named: List[int]) -> List[int]:
    """Their pieces the piece on `square` attacks: every piece but a pawn,
    and a pawn too when he named pawns. Biggest piece first."""
    me = board.color_at(square)
    out = [sq for sq in board.attacks(square)
           if board.color_at(sq) == (not me)
           and (board.piece_type_at(sq) != chess.PAWN or chess.PAWN in named)]
    return sorted(out, key=lambda sq: (-board.piece_type_at(sq), sq))


def _is_fork(board: chess.Board, hits: List[int], named: List[int]) -> bool:
    """Two pieces of theirs hit at once, and every piece he named among them."""
    kinds = {board.piece_type_at(sq) for sq in hits}
    return len(hits) >= 2 and all(k in kinds for k in named)


def _theirs(board: chess.Board, squares: List[int]) -> str:
    """"their queen on e8 and their rook on a8"; three or more with commas."""
    named = [f"their {chess.piece_name(board.piece_type_at(sq))} on {chess.square_name(sq)}"
             for sq in squares]
    return " and ".join(named) if len(named) < 3 else ", ".join(named[:-1]) + " and " + named[-1]


def _fork(board: chess.Board, move: chess.Move, after: chess.Board,
          nxt: Optional[chess.Board], said: Any, base: Dict[str, Any]) -> Dict[str, Any]:
    """A fork he says he made or set up, settled on the board. True when his
    moved piece now hits two pieces of theirs (all the ones he named), or
    when, if they did nothing, he had a fork next move that this move made
    possible. False: what his piece really hits, in words."""
    named = _fork_named(said)
    piece, on = base["piece"], base["on"]
    hits = _hits(after, move.to_square, named)
    if _is_fork(after, hits, named):
        return {**base, "code": "aim_fork", "true": True, "now": True,
                "words": f"Yes. Your {piece} on {on} attacks {_theirs(after, hits)}."}
    if nxt is not None:
        found = []
        for m in nxt.legal_moves:
            nxt.push(m)
            then = _hits(nxt, m.to_square, named)
            fork = _is_fork(nxt, then, named)
            nxt.pop()
            if not fork:
                continue
            # A fork he could already play before this move is not one it set up.
            if m in board.legal_moves:
                board.push(m)
                had = _is_fork(board, _hits(board, m.to_square, named), named)
                board.pop()
                if had:
                    continue
            found.append((m.from_square != move.to_square, m.uci(), m, then))
        if found:
            _, _, m, then = min(found, key=lambda f: f[:2])
            san = nxt.san(m)
            nxt.push(m)
            text = _theirs(nxt, then)
            nxt.pop()
            return {**base, "code": "aim_fork", "true": True, "now": False, "fork_san": san,
                    "words": f"Yes. If they did nothing, {san} would attack {text}."}
    kinds = {after.piece_type_at(sq) for sq in hits}
    missing = [chess.piece_name(k) for k in named if k not in kinds]
    if hits and missing:
        text = (f"Your {piece} on {on} attacks {_theirs(after, hits)}, "
                f"but not their {' or '.join(missing)}.")
    elif hits:
        text = (f"Your {piece} on {on} attacks only {_theirs(after, hits)}. "
                "A fork attacks two pieces at once.")
    elif missing:
        text = f"Your {piece} on {on} does not attack their {' or '.join(missing)} from there."
    else:
        text = f"Your {piece} on {on} does not attack any of their pieces from there."
    return {**base, "code": "aim_fork_not", "true": False, "words": text}


def _attack_words(board: chess.Board, move: chess.Move, said: Any, plain: str) -> str:
    """The move he named, when he said it attacks a piece of theirs ("attack the queen
    with bishop c1 to a3"): does it? His own piece ("with bishop") is not the target."""
    low = _OWN_PIECE.sub(" ", str(said or "").lower())
    named = sorted({PIECES[p] for p in _PIECE_WORD.findall(low)} - {chess.KING})
    if not named:
        return plain
    san = board.san(move)
    after = board.copy(stack=False)
    after.push(move)
    hits = [sq for sq in after.attacks(move.to_square)
            if after.color_at(sq) == board.turn ^ True and after.piece_type_at(sq) in named]
    if not hits:
        missing = " or ".join(chess.piece_name(k) for k in named)
        return plain.replace(" is possible there.", f" is possible there, but it would not attack their {missing}.", 1)
    hits.sort(key=lambda sq: -after.piece_type_at(sq))
    line = f"{san} would attack {_theirs(after, hits[:1])}."
    rest = plain.split(". ", 1)[1] if ". " in plain else ""
    return line + (" " + rest if rest.startswith("But then") else "")


def claim(fen: str, played_uci: str, said: Any) -> Dict[str, Any]:
    """What his words claim, settled on the board.

    {"code": an answer code coach memory keeps (coaching_relationship,
     answer_kind: aim_* is an intention, missed is not seeing it),
     "true": True | False | None, plus the facts a reply may quote}.

    code "unread": nothing in his words a board can check; "time": he talks
    about the clock. Both are answered with one follow-up question.
    """
    try:
        board = chess.Board(fen)
        move = chess.Move.from_uci(str(played_uci))
    except (ValueError, TypeError):
        return {"code": "unread", "true": None}
    if move not in board.legal_moves:
        return {"code": "unread", "true": None}
    w = words(said)
    me = board.turn
    san = board.san(move)
    after = board.copy(stack=False)
    after.push(move)
    nxt = his_next(after)
    mover = after.piece_at(move.to_square)
    base = {"san": san, "piece": chess.piece_name(mover.piece_type) if mover else "piece",
            "on": chess.square_name(move.to_square)}

    # A move he names: what he meant to play next, or a move he weighed
    # instead of this one.
    for token in w["moves"]:
        if nxt is not None:
            idea = parse(nxt, token)
            if idea is not None:
                said_words = describe(nxt, idea)
                if "attack" in w["groups"]:
                    said_words = _attack_words(nxt, idea, said, said_words)
                return {**base, "code": "aim_move", "true": True, "move": idea.uci(),
                        "said_move": nxt.san(idea), "words": said_words}
        other = parse(board, token)
        if other is not None and other != move:
            return {**base, "code": "considered", "true": True, "move": other.uci(),
                    "said_move": board.san(other)}
        if other == move:
            continue                     # he named the move he played
        return {**base, "code": "aim_move_not", "true": False, "said_move": token}

    groups = w["groups"]
    square = w["squares"][0] if w["squares"] else None

    if "mate" in groups:
        if nxt is None:
            return {**base, "code": "unread", "true": None}
        found = mates(nxt, square)
        if found:
            return {**base, "code": "aim_mate", "true": True,
                    "square": chess.square_name(found[0].to_square), "mate_san": nxt.san(found[0])}
        return {**base, "code": "aim_mate_not", "true": False,
                "square": chess.square_name(square) if square is not None else None}

    if "missed" in groups:
        return {**base, "code": "missed", "true": None}
    if "unsure" in groups:
        return {**base, "code": "unsure", "true": None}

    if "fork" in groups:
        return _fork(board, move, after, nxt, said, base)

    targets = list(w["squares"])
    if not targets and w["pieces"]:
        # "attacking their rook": the squares of that piece of theirs.
        kind = w["pieces"][-1]
        targets = sorted(after.pieces(kind, not me)) if "defend" not in groups else sorted(after.pieces(kind, me))

    if "attack" in groups and targets:
        hits = [sq for sq in targets if sq in after.attacks(move.to_square)]
        sq = hits[0] if hits else targets[0]
        return {**base, "code": "aim_attack" if hits else "aim_attack_not", "true": bool(hits),
                "square": chess.square_name(sq)}

    if "take" in groups and not targets and board.is_capture(move):
        # "I just took it": his move itself was the capture.
        gone = chess.PAWN if board.is_en_passant(move) else board.piece_type_at(move.to_square)
        return {**base, "code": "aim_take", "true": True,
                "words": f"{san} took their {chess.piece_name(gone)}.", "now": True}

    if "take" in groups and targets and nxt is not None:
        hits = [m for m in nxt.legal_moves if nxt.is_capture(m) and m.to_square in targets]
        sq = hits[0].to_square if hits else targets[0]
        return {**base, "code": "aim_take" if hits else "aim_take_not", "true": bool(hits),
                "square": chess.square_name(sq),
                "words": describe(nxt, hits[0]) if hits else None}

    if "defend" in groups and targets:
        mine = [sq for sq in targets if after.color_at(sq) == me and sq != move.to_square]
        hits = [sq for sq in mine if sq in after.attacks(move.to_square)]
        if mine:
            sq = hits[0] if hits else mine[0]
            return {**base, "code": "aim_defend" if hits else "aim_defend_not", "true": bool(hits),
                    "square": chess.square_name(sq)}

    if "check" in groups:
        if after.is_check():
            return {**base, "code": "aim_check", "true": True, "now": True}
        # Only a check his move made possible: one he could already give
        # before it is not what this move was for.
        before = {(m.from_square, m.to_square) for m in board.legal_moves if board.gives_check(m)}
        checks = [m for m in nxt.legal_moves if nxt.gives_check(m)
                  and (m.from_square, m.to_square) not in before] if nxt is not None else []
        if checks:
            return {**base, "code": "aim_check", "true": True, "now": False,
                    "check_san": nxt.san(checks[0])}
        return {**base, "code": "aim_check_not", "true": False}

    if "time" in groups:
        return {**base, "code": "time", "true": None}
    return {**base, "code": "unread", "true": None}
