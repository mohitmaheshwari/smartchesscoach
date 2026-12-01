"""Pawn-structure reads, and the gate every pawn-structure row shares.

The 21 canonical rows in the "Pawn structure" category each describe one
structural idea, and when their "must not fire" columns are read together
the SAME three exclusions appear in almost all of them:

  FORCED      "forced recapture", "forced advance", "forced defense",
              "forced structure change", "forced capture"
  NOMINAL     "any two adjacent pawns", "raw island count alone",
              "nominal structural label change without consequences",
              "any pawn behind neighbors", "any pawn move",
              "meaningless structural difference", "any newly
              unguarded square"
  JUSTIFIED   "sufficient compensation", "justified concession",
              "justified restraint", "justified break", "beneficial
              open files/compensation"

So this module holds the structure reads once, and `discretion` and
`consequence` once, rather than nineteen detectors each inventing their
own version. CG-12-01 and CG-12-05 were measured firing on 36.7% and
19.1% of all decisions before they were given the same treatment; the
point of putting the gate here is that the next row cannot be written
without it.

Everything here is a board read. No engine, no stored analysis, so these
are safe to run on every decision.
"""

from __future__ import annotations

from typing import Dict, List, Optional, Set, Tuple

import chess

#: Files reached by a king castled on each wing, for shield reads.
_KINGSIDE_FILES = (5, 6, 7)
_QUEENSIDE_FILES = (0, 1, 2)
_CENTRE_FILES = (2, 3, 4, 5)

VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3,
         chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}


# ---------------------------------------------------------------------------
# the elementary reads
# ---------------------------------------------------------------------------

def pawn_files(board: chess.Board, colour: chess.Color) -> Dict[int, List[int]]:
    """file index -> the squares this colour has pawns on, rank-ordered."""
    out: Dict[int, List[int]] = {}
    for sq in board.pieces(chess.PAWN, colour):
        out.setdefault(chess.square_file(sq), []).append(sq)
    for f in out:
        out[f].sort(key=chess.square_rank)
    return out


def forward(sq: int, colour: chess.Color, steps: int = 1) -> Optional[int]:
    """The square `steps` ahead of `sq` for `colour`, or None off the board."""
    r = chess.square_rank(sq) + (steps if colour == chess.WHITE else -steps)
    if not 0 <= r <= 7:
        return None
    return chess.square(chess.square_file(sq), r)


def relative_rank(sq: int, colour: chess.Color) -> int:
    """0 on his own back rank, 7 on the promotion rank."""
    r = chess.square_rank(sq)
    return r if colour == chess.WHITE else 7 - r


def isolated_pawns(board: chess.Board, colour: chess.Color) -> Set[int]:
    """No friendly pawn on either adjacent file."""
    files = set(pawn_files(board, colour))
    return {sq for sq in board.pieces(chess.PAWN, colour)
            if (chess.square_file(sq) - 1) not in files
            and (chess.square_file(sq) + 1) not in files}


def doubled_pawns(board: chess.Board, colour: chess.Color) -> Set[int]:
    """Every pawn sharing a file with another of the same colour."""
    out: Set[int] = set()
    for squares in pawn_files(board, colour).values():
        if len(squares) > 1:
            out.update(squares)
    return out


def passed_pawns(board: chess.Board, colour: chess.Color) -> Set[int]:
    """No enemy pawn ahead on its own or either adjacent file.

    The full definition. The catalogue excludes a "candidate passer"
    explicitly, so a candidate must not come back from here.
    """
    out: Set[int] = set()
    enemy = board.pieces(chess.PAWN, not colour)
    for sq in board.pieces(chess.PAWN, colour):
        f, r = chess.square_file(sq), chess.square_rank(sq)
        ahead = range(r + 1, 8) if colour == chess.WHITE \
            else range(r - 1, -1, -1)
        opposed = False
        for cf in (f - 1, f, f + 1):
            if not 0 <= cf <= 7:
                continue
            for cr in ahead:
                if chess.square(cf, cr) in enemy:
                    opposed = True
                    break
            if opposed:
                break
        if not opposed:
            out.add(sq)
    return out


def backward_pawns(board: chess.Board, colour: chess.Color) -> Set[int]:
    """Behind both neighbouring friendly pawns, on a file the opponent can
    use, and unable to step forward without being taken.

    The catalogue excludes "any pawn behind neighbors" and a "pawn able to
    advance safely", so both of those conditions are part of the read
    rather than left to the caller.
    """
    files = pawn_files(board, colour)
    out: Set[int] = set()
    for f, squares in files.items():
        rear = min(squares, key=lambda s: relative_rank(s, colour))
        neighbours = [s for nf in (f - 1, f + 1)
                      for s in files.get(nf, [])]
        if not neighbours:
            continue                 # isolated, which is its own row
        if any(relative_rank(s, colour) <= relative_rank(rear, colour)
               for s in neighbours):
            continue                 # not actually the laggard
        if any(chess.square_file(s) == f
               for s in board.pieces(chess.PAWN, not colour)):
            continue                 # the file is shut, so it cannot be hit
        ahead = forward(rear, colour)
        if ahead is None:
            continue
        if board.piece_at(ahead) is not None:
            out.add(rear)            # cannot advance at all
            continue
        defenders = len(board.attackers(colour, ahead))
        attackers = len(board.attackers(not colour, ahead))
        if attackers > defenders:
            out.add(rear)            # cannot advance safely
    return out


def pawn_islands(board: chess.Board, colour: chess.Color) -> int:
    """Groups of pawns on consecutive files."""
    files = sorted(pawn_files(board, colour))
    if not files:
        return 0
    n = 1
    for a, b in zip(files, files[1:]):
        if b - a > 1:
            n += 1
    return n


def hanging_pawn_pair(board: chess.Board,
                      colour: chess.Color) -> Optional[Tuple[int, int]]:
    """The classic hanging pair: two adjacent central pawns abreast with no
    friendly pawns on the files flanking them, both on files the opponent
    has no pawn on.

    The catalogue excludes "any two adjacent pawns", which is why abreast,
    central and both-files-open are all required.
    """
    files = pawn_files(board, colour)
    enemy_files = set(pawn_files(board, not colour))
    for f in (2, 3):                       # c+d or d+e
        g = f + 1
        if f not in files or g not in files:
            continue
        if (f - 1) in files or (g + 1) in files:
            continue                       # it has neighbours, so not hanging
        if f in enemy_files or g in enemy_files:
            continue                       # the files are not open
        a = files[f][0] if colour == chess.WHITE else files[f][-1]
        b = files[g][0] if colour == chess.WHITE else files[g][-1]
        if len(files[f]) != 1 or len(files[g]) != 1:
            continue                       # doubled is a different structure
        if relative_rank(a, colour) != relative_rank(b, colour):
            continue                       # not abreast
        if relative_rank(a, colour) < 3:
            continue                       # still at home, not hanging yet
        return (a, b)
    return None


def pawn_chains(board: chess.Board,
                colour: chess.Color) -> List[List[int]]:
    """Diagonal chains of two or more pawns, rear square first.

    The rear square is the base, which is what the row calls the chain's
    base, and the front one the head.
    """
    pawns = set(board.pieces(chess.PAWN, colour))
    supports: Dict[int, int] = {}
    for sq in pawns:
        back = forward(sq, colour, -1)
        if back is None:
            continue
        for df in (-1, 1):
            f = chess.square_file(back) + df
            if not 0 <= f <= 7:
                continue
            cand = chess.square(f, chess.square_rank(back))
            if cand in pawns:
                supports[sq] = cand
                break
    chains: List[List[int]] = []
    heads = [sq for sq in pawns if sq in supports
             and sq not in supports.values()]
    for head in heads:
        chain = [head]
        cur = head
        while cur in supports:
            cur = supports[cur]
            chain.append(cur)
        chains.append(list(reversed(chain)))
    return chains


def pawn_tension(board: chess.Board) -> Set[Tuple[int, int]]:
    """Pairs of opposing pawns that can take each other."""
    out: Set[Tuple[int, int]] = set()
    for colour in (chess.WHITE, chess.BLACK):
        for sq in board.pieces(chess.PAWN, colour):
            for df in (-1, 1):
                f = chess.square_file(sq) + df
                if not 0 <= f <= 7:
                    continue
                tgt = forward(chess.square(f, chess.square_rank(sq)), colour)
                if tgt is None:
                    continue
                p = board.piece_at(tgt)
                if p is not None and p.piece_type == chess.PAWN \
                        and p.color != colour:
                    out.add((min(sq, tgt), max(sq, tgt)))
    return out


def wing_counts(board: chess.Board,
                colour: chess.Color) -> Dict[str, int]:
    """Pawns on each wing, for majority and minority reads."""
    q = k = 0
    for sq in board.pieces(chess.PAWN, colour):
        f = chess.square_file(sq)
        if f <= 2:
            q += 1
        elif f >= 5:
            k += 1
    return {"queenside": q, "kingside": k}


def centre_state(board: chess.Board) -> str:
    """closed, open, or mixed, from the central pawns alone.

    closed  at least one blocked pawn pair on the central files and no
            central file free of pawns on both sides
    open    neither side has a pawn on d or e
    """
    blocked = 0
    for sq in board.pieces(chess.PAWN, chess.WHITE):
        if chess.square_file(sq) not in _CENTRE_FILES:
            continue
        ahead = forward(sq, chess.WHITE)
        if ahead is None:
            continue
        p = board.piece_at(ahead)
        if p is not None and p.piece_type == chess.PAWN \
                and p.color == chess.BLACK:
            blocked += 1
    central = {chess.square_file(sq)
               for col in (chess.WHITE, chess.BLACK)
               for sq in board.pieces(chess.PAWN, col)
               if chess.square_file(sq) in (3, 4)}
    if not central:
        return "open"
    if blocked >= 1 and len(central) == 2:
        return "closed"
    return "mixed"


def king_shield(board: chess.Board,
                colour: chess.Color) -> Optional[Set[int]]:
    """The pawns in front of a king that has gone to a wing, or None if the
    king is still central or has left home, where there is no shield to
    damage.

    AT HOME is part of it. Keying off the file alone invented a shield for
    a black king on f5 in an endgame -- file f is "kingside", so g7 and h5
    were called its shield and g7-g5 was called shield damage. A king that
    has walked up the board is not sheltering behind anything.
    """
    k = board.king(colour)
    if k is None:
        return None
    if relative_rank(k, colour) > 1:
        return None
    kf = chess.square_file(k)
    if kf in _KINGSIDE_FILES:
        files = _KINGSIDE_FILES
    elif kf in _QUEENSIDE_FILES:
        files = _QUEENSIDE_FILES
    else:
        return None
    return {sq for sq in board.pieces(chess.PAWN, colour)
            if chess.square_file(sq) in files}


def has_attacking_material(board: chess.Board,
                           colour: chess.Color) -> bool:
    """Does `colour` have enough left to punish a weakened king?

    This is the row's own "safe king" exclusion, made board-provable. A
    hole beside the king is only exploitable if something can come and
    use it, and in a king-and-pawn endgame nothing can. Measured: without
    this, 3 of the 8 shield-damage fires were endgames -- one of them
    `8/6kp/8/r4P2/4K2P/8/8/8`, a pure pawn race with no pieces at all.

    The bar is two pieces with at least one of them heavy, which is the
    least that can combine against a king.
    """
    heavy = len(board.pieces(chess.QUEEN, colour)) \
        + len(board.pieces(chess.ROOK, colour))
    pieces = heavy + len(board.pieces(chess.BISHOP, colour)) \
        + len(board.pieces(chess.KNIGHT, colour))
    return heavy >= 1 and pieces >= 2


def never_guardable(board: chess.Board, sq: int,
                    by: chess.Color) -> bool:
    """Can no pawn of `by` ever control `sq` again?

    A square is only a hole when the pawn that used to cover it cannot
    come back. The catalogue excludes "any newly unguarded square", and
    this is the difference.
    """
    f, r = chess.square_file(sq), chess.square_rank(sq)
    for df in (-1, 1):
        nf = f + df
        if not 0 <= nf <= 7:
            continue
        for s in board.pieces(chess.PAWN, by):
            if chess.square_file(s) != nf:
                continue
            # a pawn can only move forward, so it must still be behind
            if relative_rank(s, by) < relative_rank(sq, by):
                return False
    return True


# ---------------------------------------------------------------------------
# the gate the rows share
# ---------------------------------------------------------------------------

def discretion(board: chess.Board, move: chess.Move) -> Dict[str, object]:
    """Was this move a choice, and were there other kinds of move available?

    "forced recapture", "forced advance", "forced defense" and "forced
    structure change" are excluded by name in these rows. A recapture on
    the square the opponent just took on is the commonest of them, and
    the caller passes `last_capture_square` through `board.move_stack`
    when it has one.
    """
    legal = board.legal_moves.count()
    in_check = board.is_check()
    recapture = False
    if board.move_stack:
        prev = board.peek()
        recapture = (board.is_capture(move)
                     and move.to_square == prev.to_square)
    quiet_alternatives = 0
    for mv in board.legal_moves:
        if mv == move:
            continue
        pc = board.piece_at(mv.from_square)
        if pc is not None and pc.piece_type != chess.PAWN:
            quiet_alternatives += 1
    return {
        "legal_moves": legal,
        "forced": legal <= 1,
        "in_check": in_check,
        "recapture": recapture,
        "non_pawn_alternatives": quiet_alternatives,
        "discretionary": legal > 1 and not in_check and not recapture,
    }


def consequence(board_after: chess.Board, squares: Set[int],
                against: chess.Color) -> Dict[str, object]:
    """Can the opponent actually get at these squares?

    This is the answer to "nominal structural label change without
    consequences". A weakness nobody can reach is a label.

    `legal_moves` belongs to whoever is to move, which in a detector is
    the opponent and so happens to be right. It is only right by
    accident, so the side is made explicit here: if `against` is not on
    the move, hand him the move first.
    """
    probe = board_after
    if against != board_after.turn:
        probe = board_after.copy(stack=False)
        try:
            probe.push(chess.Move.null())
        except Exception:                                      # noqa: BLE001
            probe = board_after            # in check, so a null is illegal
    reachable = set()
    attacked = set()
    for sq in squares:
        if probe.attackers(against, sq):
            attacked.add(sq)
        for mv in probe.legal_moves:
            if mv.to_square == sq:
                reachable.add(sq)
                break
    return {
        "attacked_now": sorted(attacked),
        "reachable_now": sorted(reachable),
        "any": bool(attacked or reachable),
    }


def open_file_for(board: chess.Board, file_index: int,
                  colour: chess.Color) -> bool:
    """Has `colour` no pawn on this file, so its heavy pieces can use it?"""
    return not any(chess.square_file(s) == file_index
                   for s in board.pieces(chess.PAWN, colour))
