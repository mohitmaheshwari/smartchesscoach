"""What KIND of thing he missed, and where it was.

FOURTEEN DETECTORS, ONE SHAPE. Every row in the attention and
board-awareness category reads the same way: something concrete was
there, he did not see it, and the row names what kind of thing it was or
where it sat. Knight threats, long-range attacks, backward moves, quiet
moves, the far wing, the edge of the board. One mechanism, one
classification of the move he should have played.

NO ENGINE. `best_move_uci` is stored on 100% of the user's analysed
rows, so the thing he missed is already on file; this module only has to
describe it. That keeps the whole family inside the nightly pipeline's
budget instead of behind an engine-tier pass.

THE PRECONDITION IS A REAL MISS. A move that is not the engine's best is
not automatically a miss -- two moves can be equally good. So every
reading here requires a material centipawn loss as well as a different
best move, and the threshold is named rather than buried.

WHAT THIS DOES NOT CLAIM. That he did not SEE it. A detector reads the
board, not the player: "the best move here was a backward knight move and
he played forward" is a fact; "he is blind to backward moves" is a rate
over many such positions, and that belongs to the conditioned-rate
engine. The catalogue's MUST NOT FIRE clauses forbid inferring a mental
state from one move, and these fires say so.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Dict, Optional

import chess

__all__ = ["MissedKind", "describe_miss", "MISS_CP_FLOOR"]

# A move that is merely not-best is not a miss. This is the same floor
# the catalogue uses elsewhere for a meaningful error.
MISS_CP_FLOOR = 100.0

LONG_RANGE = (chess.BISHOP, chess.ROOK, chess.QUEEN)
EDGE_FILES = (0, 7)
EDGE_RANKS = (0, 7)


@dataclass(frozen=True)
class MissedKind:
    """The character of the move he should have played."""
    best_uci: str
    played_uci: str
    cp_loss: float
    piece_type: Optional[int]
    is_knight_move: bool
    is_long_range: bool          # slider travelling three squares or more
    is_backward: bool            # towards his own first rank
    is_quiet: bool               # neither capture nor check
    played_was_forcing: bool
    on_edge: bool                # the destination sits on a rim file/rank
    opposite_wing: bool          # the far side of the board from his move
    is_discovered: bool          # a man steps aside and a slider is unmasked


def _wing(square: int) -> str:
    f = chess.square_file(square)
    if f <= 2:
        return "queenside"
    if f >= 5:
        return "kingside"
    return "centre"


def _is_discovered(board: chess.Board, move: chess.Move) -> bool:
    """Does moving this man unmask a friendly slider onto something new?"""
    mover = board.turn
    before = {sq for sq in chess.SQUARES
              if (p := board.piece_at(sq)) is not None and p.color != mover
              and board.is_attacked_by(mover, sq)}
    after = board.copy(stack=False)
    after.push(move)
    gained = set()
    for sq in chess.SQUARES:
        p = after.piece_at(sq)
        if p is None or p.color == mover or sq in before:
            continue
        if not after.is_attacked_by(mover, sq):
            continue
        # was the new attacker a slider that the moved man had blocked?
        for a in after.attackers(mover, sq):
            if a == move.to_square:
                continue              # the mover itself, not a discovery
            if after.piece_type_at(a) in LONG_RANGE:
                gained.add(sq)
    return bool(gained)


def describe_miss(board: chess.Board, played: chess.Move,
                  best_uci: Optional[str],
                  cp_loss: Optional[float]) -> Optional[MissedKind]:
    """Describe the missed move, or None when nothing was missed."""
    loss = float(cp_loss) if isinstance(cp_loss, (int, float)) else 0.0
    if loss < MISS_CP_FLOOR or not best_uci:
        return None
    try:
        best = chess.Move.from_uci(str(best_uci))
    except (ValueError, TypeError):
        return None
    if best == played or best not in board.legal_moves:
        return None

    mover = board.turn
    piece = board.piece_at(best.from_square)
    ptype = piece.piece_type if piece else None
    distance = chess.square_distance(best.from_square, best.to_square)

    forward = 1 if mover == chess.WHITE else -1
    rank_delta = (chess.square_rank(best.to_square)
                  - chess.square_rank(best.from_square)) * forward

    return MissedKind(
        best_uci=best.uci(),
        played_uci=played.uci(),
        cp_loss=loss,
        piece_type=ptype,
        is_knight_move=ptype == chess.KNIGHT,
        is_long_range=bool(ptype in LONG_RANGE and distance >= 3),
        is_backward=rank_delta < 0,
        is_quiet=not (board.is_capture(best) or board.gives_check(best)),
        played_was_forcing=bool(board.is_capture(played)
                                or board.gives_check(played)),
        on_edge=bool(chess.square_file(best.to_square) in EDGE_FILES
                     or chess.square_rank(best.to_square) in EDGE_RANKS),
        opposite_wing=bool(
            _wing(best.to_square) != "centre"
            and _wing(played.to_square) != "centre"
            and _wing(best.to_square) != _wing(played.to_square)),
        is_discovered=_is_discovered(board, best),
    )


def own_piece_left_hanging(board: chess.Board,
                           played: chess.Move) -> Optional[Dict[str, Any]]:
    """CG-05-03: his move leaves one of his own men free to take, when it
    was not free to take before. A fact about the board, not about care."""
    mover = board.turn
    after = board.copy(stack=False)
    after.push(played)
    loose = []
    for sq, piece in after.piece_map().items():
        if piece.color != mover or piece.piece_type == chess.KING:
            continue
        if not after.is_attacked_by(not mover, sq):
            continue
        if after.is_attacked_by(mover, sq):
            continue                       # defended, so not simply free
        was_safe = (sq != played.to_square
                    and not board.is_attacked_by(not mover, sq))
        loose.append({"square": chess.square_name(sq),
                      "piece": piece.symbol(),
                      "newly_loose": bool(was_safe or sq == played.to_square)})
    newly = [x for x in loose if x["newly_loose"]]
    if not newly:
        return None
    return {"loose": newly, "move": played.uci()}
