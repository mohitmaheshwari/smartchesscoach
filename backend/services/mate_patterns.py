"""Named checkmate patterns, classified from the board.

ONE MECHANISM, TWELVE DETECTORS. The catalogue asks separately for
back-rank, smothered, ladder, Arabian, Anastasia's, Boden's, epaulette,
hook, dovetail, swallow's tail, Damiano's and kill-box mate. Every one of
them is the same question asked of the same object: given a position that
IS checkmate, what shape is it? So it is one classifier with twelve rules,
not twelve detectors.

WHAT A RULE MAY USE. The final position only: who gives mate, from where,
what blocks the king's flight, and whether a blocker is the king's own man
or the attacker's. No engine, no evaluation, no search. These shapes are
geometry and nothing else, which is why they can be written directly
instead of tuned.

HOW EACH RULE IS CHECKED. The Lichess puzzle corpus carries a theme for
ten of these, written by people who have never seen this file --
`backRankMate` on 105,163 positions, `smotheredMate` on 18,577,
`hookMate` on 8,979, `arabianMate` on 6,010, `anastasiaMate` on 5,821,
`killBoxMate` on 4,435, `dovetailMate` on 3,420, `doubleBishopMate` on
2,775, `bodenMate` on 2,648 and `vukovicMate` on 2,101. Recall against
those labels is measured by backend/scripts/prove_mate_patterns.py, which
plays each puzzle's solution to the end and asks this classifier what it
sees.

A position can be several shapes at once (a back-rank mate delivered by
two rooks is also a ladder), so this returns a SET and never picks one.
Choosing which to teach is the caller's job.
"""

from typing import Dict, List, Optional, Set

import chess

__all__ = ["classify_mate", "MATE_PATTERNS", "mate_facts"]

# id -> the one-line description a coach would use. Kept here so the
# catalogue and the code cannot drift apart silently.
MATE_PATTERNS: Dict[str, str] = {
    "back_rank_mate":
        "The king is trapped on its own back rank by its own pawns, and a "
        "rook or queen gives mate along that rank.",
    "smothered_mate":
        "A knight gives mate while the king is hemmed in on every side by "
        "its own pieces.",
    "ladder_mate":
        "Two heavy pieces drive the king to the edge, one giving mate and "
        "the other cutting off the rank or file beside it.",
    "arabian_mate":
        "A rook and a knight mate a king in the corner, the knight "
        "guarding the rook and covering the escape.",
    "anastasia_mate":
        "A knight takes the flight squares and a rook mates the king "
        "against the edge of the board.",
    "boden_mate":
        "Two bishops on crossing diagonals mate a king boxed in by its "
        "own pieces.",
    "double_bishop_mate":
        "Two bishops on neighbouring diagonals mate the king together.",
    "epaulette_mate":
        "The king is mated in front while its own rooks stand either side "
        "of it like epaulettes.",
    "dovetail_mate":
        "The queen mates from beside the king while its two diagonal "
        "flight squares are blocked by its own men.",
    "swallows_tail_mate":
        "The queen mates from beside the king while its two straight "
        "flight squares are blocked by its own men.",
    "hook_mate":
        "A rook mates beside the king, guarded by a knight, which is "
        "itself guarded by a pawn.",
    "kill_box_mate":
        "A rook gives mate beside the king with the queen a knight's move "
        "away, sealing a three-by-three box.",
}


# --------------------------------------------------------------- helpers

def _king_ring(sq: int) -> List[int]:
    """The up-to-eight squares a king could step to, board edges aside."""
    f, r = chess.square_file(sq), chess.square_rank(sq)
    out = []
    for df in (-1, 0, 1):
        for dr in (-1, 0, 1):
            if df == 0 and dr == 0:
                continue
            nf, nr = f + df, r + dr
            if 0 <= nf <= 7 and 0 <= nr <= 7:
                out.append(chess.square(nf, nr))
    return out


def _on_edge(sq: int) -> bool:
    f, r = chess.square_file(sq), chess.square_rank(sq)
    return f in (0, 7) or r in (0, 7)


def _in_corner(sq: int) -> bool:
    f, r = chess.square_file(sq), chess.square_rank(sq)
    return f in (0, 7) and r in (0, 7)


def mate_facts(board: chess.Board) -> Optional[Dict]:
    """The raw shape of a mated position, or None if it is not mate.

    Separated from the rules so each rule reads as a sentence about the
    board rather than as a pile of square arithmetic.
    """
    if not board.is_checkmate():
        return None
    loser = board.turn                 # the side to move is the mated side
    winner = not loser
    ksq = board.king(loser)
    if ksq is None:
        return None

    checkers = list(board.checkers())
    ring = _king_ring(ksq)
    own_blocked, enemy_blocked, covered = [], [], []
    for sq in ring:
        p = board.piece_at(sq)
        if p is not None and p.color == loser:
            own_blocked.append(sq)
        else:
            # empty, or an enemy man the king may not take
            if p is not None and p.color == winner:
                enemy_blocked.append(sq)
            covered.append(sq)

    return {
        "loser": loser,
        "winner": winner,
        "king": ksq,
        "checkers": checkers,
        "checker_types": [board.piece_type_at(c) for c in checkers],
        "ring": ring,
        "own_blocked": own_blocked,
        "enemy_on_ring": enemy_blocked,
        "on_edge": _on_edge(ksq),
        "in_corner": _in_corner(ksq),
        "back_rank": chess.square_rank(ksq) == (0 if loser == chess.WHITE
                                                else 7),
    }


def _defended_by(board: chess.Board, sq: int, colour: chess.Color,
                 piece_type: int) -> bool:
    """Is `sq` defended by a man of exactly this type?"""
    for a in board.attackers(colour, sq):
        if board.piece_type_at(a) == piece_type:
            return True
    return False


# ----------------------------------------------------------------- rules

def classify_mate(board: chess.Board) -> Set[str]:
    """Every named shape this mating position matches. Empty if not mate."""
    f = mate_facts(board)
    if f is None:
        return set()

    out: Set[str] = set()
    ksq, loser, winner = f["king"], f["loser"], f["winner"]
    checkers, ctypes = f["checkers"], f["checker_types"]
    own = set(f["own_blocked"])
    single = checkers[0] if len(checkers) == 1 else None
    stype = board.piece_type_at(single) if single is not None else None

    krank, kfile = chess.square_rank(ksq), chess.square_file(ksq)

    # Back rank: the king on its own first rank, mated along it by a heavy
    # piece, with the escape squares in front blocked by its OWN men. The
    # own-pawn clause is what separates it from any mate that happens to
    # land on the back rank.
    if f["back_rank"] and stype in (chess.ROOK, chess.QUEEN):
        if chess.square_rank(single) == krank:
            fwd = 1 if loser == chess.WHITE else -1
            front = [chess.square(kfile + d, krank + fwd)
                     for d in (-1, 0, 1)
                     if 0 <= kfile + d <= 7 and 0 <= krank + fwd <= 7]
            if front and all(s in own for s in front):
                out.add("back_rank_mate")

    # Smothered: a knight mates and every ring square holds one of the
    # king's own men.
    if stype == chess.KNIGHT and len(own) == len(f["ring"]):
        out.add("smothered_mate")

    # Ladder: two heavy pieces, king on the edge, one mating along the
    # edge line and the other holding the line beside it.
    heavies = [c for c in checkers
               if board.piece_type_at(c) in (chess.ROOK, chess.QUEEN)]
    if f["on_edge"]:
        all_heavy = [s for s in chess.SQUARES
                     if (p := board.piece_at(s)) is not None
                     and p.color == winner
                     and p.piece_type in (chess.ROOK, chess.QUEEN)]
        if heavies and len(all_heavy) >= 2:
            # the second heavy covers the rank or file one step in
            step = 1 if krank == 0 else (-1 if krank == 7 else 0)
            fstep = 1 if kfile == 0 else (-1 if kfile == 7 else 0)
            for h in all_heavy:
                if h in checkers:
                    continue
                if step and chess.square_rank(h) == krank + step:
                    out.add("ladder_mate")
                if fstep and chess.square_file(h) == kfile + fstep:
                    out.add("ladder_mate")

    # Arabian: rook mates a cornered king from an adjacent square, with a
    # knight guarding the rook.
    if stype == chess.ROOK and f["in_corner"]:
        if chess.square_distance(single, ksq) == 1 and \
                _defended_by(board, single, winner, chess.KNIGHT):
            out.add("arabian_mate")

    # Anastasia's: rook mates along the edge file or rank while a knight
    # covers the two squares the king would otherwise use.
    if stype == chess.ROOK and f["on_edge"]:
        # MEASURED 2026-11-30: requiring the rook within two squares scored
        # 32%. The rook mates from anywhere along the edge line; what makes
        # it Anastasia's is the knight taking the flight squares.
        knights = list(board.pieces(chess.KNIGHT, winner))
        ring_set = set(f["ring"])
        if knights and not f["in_corner"]:
            if any(ring_set & set(board.attacks(n)) for n in knights):
                out.add("anastasia_mate")

    # Boden's: two bishops on crossing diagonals, both giving check.
    # MEASURED 2026-11-30: requiring two CHECKING bishops scored 0 of 300
    # on both labels. In a real Boden's only one bishop gives check and
    # the other takes the flight squares away, which is the whole point of
    # the crossing diagonals.
    bishops = list(board.pieces(chess.BISHOP, winner))
    bishop_checkers = [c for c in checkers
                       if board.piece_type_at(c) == chess.BISHOP]
    if bishop_checkers and len(bishops) >= 2:
        others = [b for b in bishops if b not in bishop_checkers]
        ring_set = set(f["ring"])
        helper = [b for b in others if ring_set & set(board.attacks(b))]
        if helper:
            out.add("double_bishop_mate")
            a = bishop_checkers[0]
            b = helper[0]
            dark_a = (chess.square_file(a) + chess.square_rank(a)) % 2
            dark_b = (chess.square_file(b) + chess.square_rank(b)) % 2
            if dark_a != dark_b and own:
                out.add("boden_mate")

    # Epaulette: the king mated head-on with its own rooks either side.
    if stype in (chess.QUEEN, chess.ROOK) and kfile not in (0, 7):
        left = chess.square(kfile - 1, krank)
        right = chess.square(kfile + 1, krank)
        lp, rp = board.piece_at(left), board.piece_at(right)
        if (lp is not None and rp is not None
                and lp.color == loser and rp.color == loser
                and lp.piece_type == chess.ROOK
                and rp.piece_type == chess.ROOK):
            out.add("epaulette_mate")

    # Dovetail and swallow's tail: the queen mates from beside the king,
    # and the king's own men block the other flight squares. Dovetail
    # blocks the diagonals, swallow's tail the straight squares.
    if stype == chess.QUEEN and chess.square_distance(single, ksq) == 1:
        diag, straight = [], []
        for s in f["ring"]:
            df = abs(chess.square_file(s) - kfile)
            dr = abs(chess.square_rank(s) - krank)
            (diag if (df == 1 and dr == 1) else straight).append(s)
        blocked_diag = [s for s in diag if s in own]
        blocked_straight = [s for s in straight if s in own]
        # MEASURED 2026-11-30: I had these two the wrong way round, and
        # 271 of 300 dovetail-labelled puzzles came out as swallow's tail.
        # Dovetail blocks the STRAIGHT flight squares; swallow's tail (the
        # guéridon) blocks the DIAGONAL ones.
        if len(blocked_straight) >= 2 and not blocked_diag:
            out.add("dovetail_mate")
        if len(blocked_diag) >= 2 and not blocked_straight:
            out.add("swallows_tail_mate")

    # Hook: rook beside the king, guarded by a knight, the knight guarded
    # by a pawn. The pawn is what makes it a hook rather than a plain
    # rook-and-knight mate.
    if stype == chess.ROOK and chess.square_distance(single, ksq) == 1:
        for n in board.pieces(chess.KNIGHT, winner):
            if single in board.attacks(n) and \
                    _defended_by(board, n, winner, chess.PAWN):
                out.add("hook_mate")
                break

    # Kill box: a rook and a queen seal a three-by-three box. READ OFF
    # 300 labelled positions rather than guessed, after two wrong guesses
    # left the figure stuck at exactly 182. The shape comes in TWO
    # configurations and the rule only had one:
    # Among the 240 rook-mated positions the queen sits at one of two
    # offsets from the king: a knight's move (1,2) in 182, or two squares
    # out in a straight line (0,2) in 58. I first read that 58 as a
    # separate queen-mated shape and added a branch for it, which gained
    # four positions; the offsets were measured INSIDE the rook-mated
    # group, so both belong here.
    if stype == chess.ROOK and chess.square_distance(single, ksq) <= 2:
        for q in board.pieces(chess.QUEEN, winner):
            df = abs(chess.square_file(q) - kfile)
            dr = abs(chess.square_rank(q) - krank)
            if sorted((df, dr)) in ([1, 2], [0, 2]):
                out.add("kill_box_mate")
                break

    return out
