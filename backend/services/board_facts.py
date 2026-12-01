"""Board facts the attack, defence and fundamentals rows are made of.

Each function answers one question about one position and move, with no
engine and no evaluation beyond the centipawn loss already stored. They
are small on purpose: a catalogue row is a thin reading of one or two of
these, so the facts can be tested once and reused across many rows.

WHAT A FACT IS AND IS NOT. "Three of his men bear on the squares round
the enemy king and two of the defender's do" is a fact. "He is an
attacking player" is not, and nothing here says it. The rate over many
positions is the finding, and that belongs to the conditioned-rate
engine.

THE KING ZONE is the eight squares around the king plus the king's own
square. Three ranks forward would catch more real attacks and would also
catch every middlegame, so the tighter definition is used and named
rather than tuned.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional, Tuple

import chess

__all__ = [
    "king_zone", "zone_pressure", "hanging_men", "winning_capture",
    "square_is_losing", "opens_line_to_king", "centre_control",
    "is_special_move", "threat_against",
]

VALUE = {chess.PAWN: 100, chess.KNIGHT: 300, chess.BISHOP: 320,
         chess.ROOK: 500, chess.QUEEN: 900, chess.KING: 0}
CENTRE = (chess.D4, chess.E4, chess.D5, chess.E5)


def king_zone(board: chess.Board, colour: chess.Color) -> List[int]:
    """The king's square and the squares it could step to."""
    k = board.king(colour)
    if k is None:
        return []
    f, r = chess.square_file(k), chess.square_rank(k)
    out = [k]
    for df in (-1, 0, 1):
        for dr in (-1, 0, 1):
            nf, nr = f + df, r + dr
            if (df or dr) and 0 <= nf <= 7 and 0 <= nr <= 7:
                out.append(chess.square(nf, nr))
    return out


def zone_pressure(board: chess.Board,
                  attacker: chess.Color) -> Tuple[int, int]:
    """(attackers, defenders) bearing on the enemy king's zone.

    Counts distinct MEN, not squares: a queen covering four zone squares
    is one attacker, which is what "more attackers than defenders" means
    to a coach.
    """
    zone = king_zone(board, not attacker)
    att, dfn = set(), set()
    for sq in zone:
        for a in board.attackers(attacker, sq):
            att.add(a)
        for d in board.attackers(not attacker, sq):
            dfn.add(d)
    return len(att), len(dfn)


def hanging_men(board: chess.Board, colour: chess.Color) -> List[int]:
    """This side's men that are attacked and not defended."""
    out = []
    for sq, piece in board.piece_map().items():
        if piece.color != colour or piece.piece_type == chess.KING:
            continue
        if board.is_attacked_by(not colour, sq) and \
                not board.is_attacked_by(colour, sq):
            out.append(sq)
    return out


def square_is_losing(board: chess.Board, move: chess.Move) -> bool:
    """Does this move put a man where it can be taken for less than it is
    worth? The plain attacker/defender count a beginner is taught, not a
    full exchange evaluation."""
    piece = board.piece_at(move.from_square)
    if piece is None or piece.piece_type == chess.KING:
        return False
    victim = board.piece_at(move.to_square)
    gained = VALUE.get(victim.piece_type, 0) if victim else 0
    after = board.copy(stack=False)
    after.push(move)
    mover = piece.color
    if not after.is_attacked_by(not mover, move.to_square):
        return False
    cheapest = min(
        (VALUE.get(after.piece_type_at(a), 0)
         for a in after.attackers(not mover, move.to_square)),
        default=None)
    if cheapest is None:
        return False
    defended = after.is_attacked_by(mover, move.to_square)
    mine = VALUE.get(piece.piece_type, 0)
    if not defended:
        return mine > gained
    return cheapest < mine and (mine - cheapest) > gained


def capture_gain(board: chess.Board, mv: chess.Move) -> int:
    """Material this capture plainly wins: what it takes, less what it
    gives back if the square is defended. Zero or less for a quiet move
    or an even trade.

    Extracted from `winning_capture` so that a caller can ask about ONE
    move -- "is the threat that stood against him still there?" -- without
    restating the arithmetic. `winning_capture` is this, maximised.
    """
    if not board.is_capture(mv):
        return 0
    victim = board.piece_at(mv.to_square)
    taken = VALUE.get(victim.piece_type, 0) if victim else VALUE[chess.PAWN]
    mine = VALUE.get(board.piece_type_at(mv.from_square), 0)
    after = board.copy(stack=False)
    after.push(mv)
    recaptured = after.is_attacked_by(not board.turn, mv.to_square)
    return taken - (mine if recaptured else 0)


def winning_capture(board: chess.Board) -> Optional[chess.Move]:
    """A capture that plainly wins material: an undefended man, or a
    cheaper attacker taking a dearer one."""
    best = None
    best_gain = 0
    for mv in board.legal_moves:
        gain = capture_gain(board, mv)
        if gain > best_gain:
            best, best_gain = mv, gain
    return best


def opens_line_to_king(board: chess.Board, move: chess.Move) -> bool:
    """After this move, does a slider of the mover's newly bear on the
    enemy king's zone that did not before?"""
    mover = board.turn
    zone = set(king_zone(board, not mover))
    def sliders_on_zone(b: chess.Board) -> set:
        out = set()
        for sq in zone:
            for a in b.attackers(mover, sq):
                if b.piece_type_at(a) in (chess.BISHOP, chess.ROOK,
                                          chess.QUEEN):
                    out.add(a)
        return out
    before = sliders_on_zone(board)
    after_board = board.copy(stack=False)
    after_board.push(move)
    after = sliders_on_zone(after_board)
    return bool(after - before - {move.to_square})


def centre_control(board: chess.Board, colour: chess.Color) -> int:
    """How many of the four central squares this side bears on."""
    return sum(1 for sq in CENTRE if board.is_attacked_by(colour, sq))


def is_special_move(board: chess.Board, move: chess.Move) -> Optional[str]:
    """Castling, promotion or en passant, named."""
    if board.is_castling(move):
        return "castling"
    if move.promotion:
        return "promotion"
    if board.is_en_passant(move):
        return "en_passant"
    return None


def threat_against(board: chess.Board,
                   colour: chess.Color) -> Optional[Dict[str, Any]]:
    """Does the side to move have a plain material threat against
    `colour`? Used to ask whether he answered a real threat rather than
    an imagined one."""
    if board.turn == colour:
        return None
    mv = winning_capture(board)
    if mv is None:
        return None
    victim = board.piece_at(mv.to_square)
    return {
        "threat_move": mv.uci(),
        "target": chess.square_name(mv.to_square),
        "target_piece": victim.symbol() if victim else None,
    }
