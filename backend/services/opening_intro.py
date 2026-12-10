"""What to say about an opening move: a name only when the whole game so far
IS that opening, otherwise a sentence read off the board.

Mohit, 2026-12-10, on 1.e4 d6 2.d4: the card said "Philidor-style ... defends
e5 ... stays blocked behind the d6 and e5 pawns". Black had no pawn on e5 and
the opening was a Pirc. The text had been picked by the move's name ("d6") and
nothing looked at the position. The same table called 1.d4 c5 a Sicilian,
1.d4 e6 a French, 1.e4 Nf6 an Indian, and said "Bg5 pins the knight" with no
knight there.

Rules here:
  * A name needs the exact move order from the normal starting position.
  * Every other sentence is checked on the board before it is said.
  * Sides are "White" and "Black", so the words are right for both players.
  * A capture, a check, a castle or a queen/king/rook move gets nothing from
    here. Other rules speak about those.
"""
from __future__ import annotations

from typing import Dict, List, Optional, Sequence, Tuple

import chess

# Exact move orders the curated book (decryption_voice/opening_book.py) does not
# hold. The book is asked second, so an entry here wins when both know the line.
_NAMED: Dict[Tuple[str, ...], Tuple[Optional[str], str]] = {
    ("e4",): (
        "King's Pawn Opening",
        "White takes a share of the center, and the queen and the f1-bishop can now come out.",
    ),
    ("d4",): (
        "Queen's Pawn Opening",
        "White puts a pawn in the center and lets the c1-bishop out.",
    ),
    ("c4",): (
        "English Opening",
        "White covers d5 from the side and keeps the center pawns at home for now.",
    ),
    ("Nf3",): (
        "Réti Opening",
        "White brings a knight out first and covers d4 and e5. It can turn into many other openings.",
    ),
    ("e4", "e5"): (
        "Open Game",
        "Both sides put a pawn in the center, and both bishops can come out quickly.",
    ),
    ("e4", "c5"): (
        "Sicilian Defense",
        "Black fights for d4 with the c-pawn instead of copying White.",
    ),
    ("e4", "e6"): (
        "French Defense",
        "Black gets ready to play d5. It is solid, but the c8-bishop is shut in behind the e6 pawn.",
    ),
    ("e4", "c6"): (
        "Caro-Kann Defense",
        "Black gets ready to play d5, and the c8-bishop is not shut in the way it is after e6.",
    ),
    ("e4", "d5"): (
        "Scandinavian Defense",
        "Black challenges e4 at once. If White takes and the queen takes back, Nc3 attacks the queen and it has to move again.",
    ),
    ("e4", "d6"): (
        "Pirc setup",
        "Black covers e5 and lets the c8-bishop out. White gets the center for now, and Black plans to attack it later.",
    ),
    ("e4", "g6"): (
        "Modern Defense",
        "Black clears g7 for the bishop. White gets the center for now, and Black plans to attack it later.",
    ),
    ("d4", "d5"): (
        "Closed Game",
        "Both sides put a pawn in the center. These games are often slow and need a plan.",
    ),
    ("d4", "Nf6"): (
        "Indian Defense",
        "Black stops White playing e4 for free and keeps the pawns flexible.",
    ),
    ("d4", "e5"): (
        "Englund Gambit",
        "Black offers a pawn to get the pieces out fast. White can take it and keep the advantage with careful play.",
    ),
    ("d4", "f5"): (
        "Dutch Defense",
        "Black covers e4 with the f-pawn. It is bold, because it also opens a line to Black's own king.",
    ),
    ("d4", "c5"): (
        "Benoni Defense",
        "Black attacks d4 with the c-pawn straight away.",
    ),
    ("e4", "e5", "Nf3", "d6"): (
        "Philidor Defense",
        "The d6 pawn defends e5. It is solid, but the f8-bishop can now only get as far as e7.",
    ),
    ("e4", "e5", "Bc4"): (
        "Bishop's Opening",
        "The bishop points at f7, which only the king guards.",
    ),
    ("e4", "e5", "Bc4", "Nf6"): (
        None,
        "Black brings a knight out and attacks e4. White has not played Nf3, so e5 is not under attack.",
    ),
    ("e4", "e5", "Bc4", "Nf6", "d3"): (
        "Bishop's Opening",
        "White defends e4 and lets the c1-bishop out. Black often answers with c6, to push d5.",
    ),
    ("e4", "e5", "Bc4", "Nf6", "d3", "Bc5"): (
        None,
        "The bishop comes out before d6 is played, so that pawn cannot shut it in. Black can castle next.",
    ),
}

# A plan for Black against White's first move, shown to a student playing Black.
_HINTS: Dict[str, str] = {
    "e4": "You can match with e5 (Open Game) or hit back with c5 (Sicilian), e6 (French), c6 (Caro-Kann), or d5 (Scandinavian).",
    "d4": "d5 is solid (closed games), Nf6 is flexible (Indian systems), f5 is aggressive (Dutch).",
    "c4": "c5 for symmetry, e5 to take space, Nf6 for flexibility.",
    "Nf3": "d5 is the strongest choice. Nf6 copies White's plan.",
}

_CENTER = (chess.E4, chess.D4, chess.E5, chess.D5)
_VALUE = {
    chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3,
    chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 100,
}


def _bare(san: str) -> str:
    return (san or "").rstrip("+#!?")


def _exact_history(
    board: chess.Board, history_san: Optional[Sequence[str]],
) -> Optional[List[str]]:
    """The moves so far, but only if playing them from the normal start really
    gives this position. Anything else (a set-up position, a short or mixed-up
    list) returns None, and then no opening is named."""
    if history_san is None:
        return None
    replay = chess.Board()
    try:
        for san in history_san:
            replay.push_san(san)
    except Exception:
        return None
    if replay.board_fen() != board.board_fen() or replay.turn != board.turn:
        return None
    return [_bare(s) for s in history_san]


def _named(history: List[str]) -> Optional[Dict[str, Optional[str]]]:
    hit = _NAMED.get(tuple(history))
    if hit:
        return {"name": hit[0], "idea": hit[1]}
    try:
        from services.decryption_voice.opening_book import recognize_opening_from_history
        rec = recognize_opening_from_history(history)
    except Exception:
        rec = None
    if not rec or not rec.get("caption"):
        return None
    name, _, idea = rec["caption"].strip().partition(". ")
    if not name or not idea:
        return None
    return {"name": name, "idea": idea.strip()}


def _is_london(after: chess.Board, move: chess.Move) -> bool:
    """White's d4 pawn and Bf4 with the e- and c-pawns and the b1-knight at home
    and no pawn on e4."""
    if move.to_square != chess.F4 or not after.piece_at(chess.F4):
        return False
    w = chess.WHITE
    p = chess.Piece(chess.PAWN, w)
    return (
        after.piece_at(chess.F4) == chess.Piece(chess.BISHOP, w)
        and after.piece_at(chess.D4) == p
        and after.piece_at(chess.C2) == p
        and after.piece_at(chess.E2) == p
        and after.piece_at(chess.B1) == chess.Piece(chess.KNIGHT, w)
    )


def _list(squares: Sequence[int]) -> str:
    names = [chess.square_name(s) for s in squares]
    return names[0] if len(names) == 1 else ", ".join(names[:-1]) + " and " + names[-1]


def _first_two_on_ray(board: chess.Board, start: int, through: int) -> List[int]:
    """The first two occupied squares going from `start` through `through`."""
    df = (chess.square_file(through) > chess.square_file(start)) - (chess.square_file(through) < chess.square_file(start))
    dr = (chess.square_rank(through) > chess.square_rank(start)) - (chess.square_rank(through) < chess.square_rank(start))
    f, r = chess.square_file(start) + df, chess.square_rank(start) + dr
    out: List[int] = []
    while 0 <= f <= 7 and 0 <= r <= 7 and len(out) < 2:
        sq = chess.square(f, r)
        if board.piece_at(sq):
            out.append(sq)
        f, r = f + df, r + dr
    return out


def _pinned_by_bishop(after: chess.Board, sq: int, us: chess.Color) -> Optional[str]:
    """A knight this bishop holds in place, with the piece it would expose."""
    for target in after.attacks(sq):
        piece = after.piece_at(target)
        if not piece or piece.color == us or piece.piece_type != chess.KNIGHT:
            continue
        ray = _first_two_on_ray(after, sq, target)
        if len(ray) < 2 or ray[0] != target:
            continue
        behind = after.piece_at(ray[1])
        if behind and behind.color != us and behind.piece_type in (chess.KING, chess.QUEEN):
            return (f"pins the knight on {chess.square_name(target)} to the "
                    f"{chess.piece_name(behind.piece_type)}")
    return None


def _attack(
    after: chess.Board, sq: int, us: chess.Color,
) -> Tuple[Optional[str], bool]:
    """The best enemy piece the moved piece now hits, and whether that is worth
    leading with. A bishop on f5 does "attack" a guarded pawn on c2, but nobody
    would call that the point of the move."""
    mover = after.piece_at(sq)
    best = None
    for target in after.attacks(sq):
        piece = after.piece_at(target)
        if not piece or piece.color == us or piece.piece_type == chess.KING:
            continue
        loose = not after.is_attacked_by(not us, target)
        key = (_VALUE[piece.piece_type], loose)
        if best is None or key > best[0]:
            best = (key, target, piece)
    if best is None:
        return None, False
    (_, loose), target, piece = best
    where = chess.square_name(target)
    weak = chess.F7 if us == chess.WHITE else chess.F2
    if target == weak and piece.piece_type == chess.PAWN:
        king = after.king(not us)
        if list(after.attackers(not us, target)) == [king]:
            return f"points at {where}, which only the king guards", True
    at_home = chess.square_rank(target) in (0, 7)
    worth_it = (
        loose
        or _VALUE[piece.piece_type] > _VALUE[mover.piece_type]
        or (target in _CENTER)
        or (piece.piece_type != chess.PAWN and not at_home)
    )
    return f"attacks the {chess.piece_name(piece.piece_type)} on {where}", worth_it


def _defend(before: chess.Board, after: chess.Board, sq: int, us: chess.Color) -> Optional[str]:
    """An own pawn or piece that was under attack and has one more guard now."""
    for target in after.attacks(sq):
        piece = after.piece_at(target)
        if not piece or piece.color != us or piece.piece_type == chess.KING:
            continue
        if target == sq or not after.is_attacked_by(not us, target):
            continue
        if not before.is_attacked_by(not us, target):
            continue
        if before.is_attacked_by(us, target) and target not in _CENTER:
            continue  # it already had a guard; one more is not the point
        return f"defends the {chess.piece_name(piece.piece_type)} on {chess.square_name(target)}"
    return None


def _covers(after: chess.Board, sq: int) -> Optional[str]:
    empty = [s for s in _CENTER if s in after.attacks(sq) and after.piece_at(s) is None]
    return f"covers {_list(empty)}" if empty else None


def _bishop_let_out(before: chess.Board, after: chess.Board, us: chess.Color) -> Optional[str]:
    """A home bishop that had no move before this pawn step and has one now."""
    home = (chess.C1, chess.F1) if us == chess.WHITE else (chess.C8, chess.F8)

    def free(board: chess.Board, sq: int) -> bool:
        return any(
            not (p := board.piece_at(t)) or p.color != us for t in board.attacks(sq)
        )

    for sq in home:
        if after.piece_at(sq) == chess.Piece(chess.BISHOP, us):
            if not free(before, sq) and free(after, sq):
                return f"lets the {chess.square_name(sq)}-bishop out"
    return None


def _fianchetto_room(after: chess.Board, move: chess.Move, us: chess.Color) -> Optional[str]:
    spots = (
        {chess.G3: (chess.G2, chess.F1), chess.B3: (chess.B2, chess.C1)}
        if us == chess.WHITE else
        {chess.G6: (chess.G7, chess.F8), chess.B6: (chess.B7, chess.C8)}
    )
    hit = spots.get(move.to_square)
    if not hit:
        return None
    spot, home = hit
    if after.piece_at(spot) is None and after.piece_at(home) == chess.Piece(chess.BISHOP, us):
        return f"clears {chess.square_name(spot)} for the bishop"
    return None


def _can_castle_short_now(before: chess.Board, after: chess.Board, us: chess.Color) -> bool:
    if not after.has_kingside_castling_rights(us):
        return False
    squares = (chess.F1, chess.G1) if us == chess.WHITE else (chess.F8, chess.G8)
    return (
        all(after.piece_at(s) is None for s in squares)
        and any(before.piece_at(s) is not None for s in squares)
        and not any(after.is_attacked_by(not us, s) for s in squares)
        and not after.is_attacked_by(not us, after.king(us))
    )


def _sentence(first: str, *more: Optional[str]) -> str:
    parts = [p for p in (first, *more) if p][:2]
    # Same verb twice reads badly ("covers d5 and covers e5"); keep the first.
    if len(parts) == 2 and parts[0].split()[0] == parts[1].split()[0]:
        parts = parts[:1]
    text = " and ".join(parts)
    return text[0].upper() + text[1:] + "."


def _read_the_board(board: chess.Board, move: chess.Move) -> Optional[str]:
    piece = board.piece_at(move.from_square)
    if piece is None or piece.piece_type not in (chess.PAWN, chess.KNIGHT, chess.BISHOP):
        return None
    if board.is_capture(move) or move.promotion or board.gives_check(move):
        return None
    us, sq = piece.color, move.to_square
    after = board.copy(stack=False)
    after.push(move)

    if piece.piece_type == chess.PAWN:
        hit, _ = _attack(after, sq, us)
        room = _fianchetto_room(after, move, us)
        facts = [
            hit,
            _defend(board, after, sq, us),
            "takes space in the center" if sq in _CENTER else None,
            room,
            None if room else _bishop_let_out(board, after, us),
            _covers(after, sq),
        ]
        facts = [f for f in facts if f]
        if not facts:
            side = chess.square_rank(sq) if us == chess.WHITE else 7 - chess.square_rank(sq)
            if side >= 3:
                wing = "queenside" if chess.square_file(sq) < 4 else "kingside"
                return f"Gains space on the {wing}."
            them = "Black" if us == chess.WHITE else "White"
            for target in (chess.B5, chess.G5) if us == chess.BLACK else (chess.B4, chess.G4):
                if target in after.attacks(sq) and after.piece_at(target) is None:
                    return f"Guards {chess.square_name(target)}, so {them}'s pieces can't settle there for free."
            return None
        return _sentence(*facts)

    rank = chess.square_rank(move.from_square)
    from_home = rank == (0 if us == chess.WHITE else 7)
    noun = chess.piece_name(piece.piece_type)
    lead = f"brings a {noun} out" if from_home else f"moves the {noun} to {chess.square_name(sq)}"
    pin = _pinned_by_bishop(after, sq, us) if piece.piece_type == chess.BISHOP else None
    long_diagonal = (
        "takes the long diagonal"
        if piece.piece_type == chess.BISHOP and sq in (chess.B2, chess.G2, chess.B7, chess.G7)
        else None
    )
    castle = "clears the way to castle" if _can_castle_short_now(board, after, us) else None
    hit, worth_it = _attack(after, sq, us)
    facts = [
        pin, hit if worth_it else None, _defend(board, after, sq, us), long_diagonal,
        castle, _covers(after, sq),
    ]
    facts = [f for f in facts if f]
    if not facts and not from_home:
        return None
    return _sentence(lead, *facts)


def opening_intro(
    board: chess.Board,
    move: chess.Move,
    move_san: str,
    history_san: Optional[Sequence[str]],
) -> Optional[Dict[str, Optional[str]]]:
    """{"name", "idea"} (and on White's first move "hint") for this move, or None when there is nothing certain to
    say. `history_san` is every move BEFORE this one; without it (or when it
    does not lead to this position) no opening is named."""
    history = _exact_history(board, history_san)
    if history is not None:
        named = _named(history + [_bare(move_san)])
        if named:
            if not history:
                named["hint"] = _HINTS.get(_bare(move_san))
            return named
    try:
        after = board.copy(stack=False)
        after.push(move)
        idea = _read_the_board(board, move)
        if _is_london(after, move):
            return {
                "name": "London System",
                "idea": "White brings the bishop out before e3 would shut it in. Solid and easy to play.",
            }
    except Exception:
        return None
    return {"name": None, "idea": idea} if idea else None
