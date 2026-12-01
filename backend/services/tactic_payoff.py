"""Material a move wins BY FORCE, proved off the board with no engine line.

Why this exists
---------------
Fork, pin, skewer and discovered attack all have good geometry detectors in
`shape_detectors`, and all four are missing from the opportunity denominator
in `tactic_opportunity`. The reason is not the geometry: it is that every
payoff prover in this codebase walks the material along the ENGINE'S stored
line. On 120 positions `tactic_tags` had already tagged as missed forks, the
geometric sieve found the right move in 96 and `build_fork_proof` refused all
120, because a stored PV is present on only 30.9% of moves and those had none.

A denominator may not depend on the engine having been generous. So the payoff
here is proved the only other way it can be: exhaustively.

    ply 1   the candidate move
    ply 2   EVERY legal answer the opponent has
    ply 3   my best follow-up capture, scored by static exchange

The opponent picks the answer that leaves me with least, so the number this
returns is a FLOOR on the material the move wins -- not a hope, and not an
average. That is what makes it a proof rather than a guess: ply 2 is
exhaustive, so there is no reply left unexamined.

What it is not
--------------
It proves MATERIAL, within three plies. It cannot see a positional payoff, a
mate in four, or material won on ply five. So it under-claims, which is the
right direction for a detector that has to earn a grade: a move it refuses
may still be a fine move, but a move it proves really does win that material
against every defence.

The caller keeps the geometry and the payoff apart on purpose
([[feedback_separate_structure_from_its_effect]]): `shape_detectors` says what
shape is on the board, this says what the shape is worth.
"""
from __future__ import annotations

from typing import Dict, List, Optional

import chess

from services.caption_facts import PIECE_VALUE_CP, static_exchange_eval

TACTIC_PAYOFF_VERSION = "tactic_payoff.v1"

# A mate is not a material score. It is kept far outside the material range so
# a caller can test for it, and so `min()` over replies treats being mated as
# the worst thing that can happen -- which it is.
MATE_GAIN = 1_000_000

# What counts as a payoff worth calling a tactic. A knight is the value the
# rest of this codebase already uses for "material won"
# (caption_facts.TARGET_LINE_MIN_PAYOFF_CP), so the default matches it rather
# than inventing a second convention.
MIN_TACTIC_GAIN_CP = PIECE_VALUE_CP[chess.KNIGHT]

_MATERIAL_TYPES = (chess.PAWN, chess.KNIGHT, chess.BISHOP, chess.ROOK,
                   chess.QUEEN)


def material_balance(board: chess.Board, me: chess.Color) -> int:
    """My material minus theirs, in centipawns. The king is not material."""
    total = 0
    for piece_type in _MATERIAL_TYPES:
        value = PIECE_VALUE_CP[piece_type]
        total += value * len(board.pieces(piece_type, me))
        total -= value * len(board.pieces(piece_type, not me))
    return total


def best_followup_capture(board: chess.Board, me: chess.Color) -> int:
    """Most material I can add right now with one capture, or 0.

    Scored by static exchange on the target square, so a capture that merely
    invites a recapture is worth what it is actually worth. Never negative:
    declining to capture is always available.
    """
    if board.turn != me:
        return 0
    best = 0
    for move in board.legal_moves:
        if not board.is_capture(move):
            continue
        gain = static_exchange_eval(board, move.to_square, me)
        if gain > best:
            best = gain
    return best


def best_followup_capture_on(
    board: chess.Board, me: chess.Color, squares
) -> int:
    """Most material I can add with one capture ON one of `squares`.

    The attributable form of `best_followup_capture`. A motif's payoff has
    specific destinations -- a skewer's are the front and rear squares of its
    own alignment -- and material won anywhere else did not come from the
    motif, whatever the engine thinks of the move.
    """
    if board.turn != me or not squares:
        return 0
    best = 0
    for move in board.legal_moves:
        if move.to_square not in squares or not board.is_capture(move):
            continue
        gain = static_exchange_eval(board, move.to_square, me)
        if gain > best:
            best = gain
    return best


def horizon_limited(
    board: chess.Board, move: chess.Move, gain: Optional[int]
) -> bool:
    """Is a sub-par floor evidence of "no payoff", or of too short a search?

    Mohit's ruling, 2026-11-30: a search limitation must produce abstention,
    not semantic drift. So a floor below the bar needs splitting in two: the
    move genuinely wins nothing, or three plies could not see what it wins.

    The signature of the second is a SACRIFICE INSIDE A FORCING LINE -- the
    mover gives material now for a payoff past the horizon. Measured on 882
    Lichess fork positions: 41 came back with a negative floor, and a delay
    theme (sacrifice, attraction, deflection, clearance, interference) was
    12.8x enriched among them, 51% against 4%. That is the population this
    predicate is for.

    Two earlier attempts were near-universally true and so discriminated
    nothing -- "a capture remains" and then "a check remains" are both
    ordinary properties of ordinary positions. The control below is the point:
    a quiet developing move in the opening must return False, or the
    predicate is not a predicate.
    """
    if gain is None or gain >= 0:
        # A non-negative floor settled the question; nothing to abstain over.
        return False
    if move not in board.legal_moves:
        return False
    after = board.copy(stack=False)
    after.push(move)
    # The signal is a SACRIFICE: the mover voluntarily leaves the moved piece
    # where it can be taken. Checking is NOT the signal -- a skewer or a fork
    # normally checks, so "gives check" marked nearly every one of them
    # horizon-limited and produced 202 abstentions against 25 proofs on 4,000
    # real positions. A move that is merely unattributable is not a move
    # whose payoff lies past the horizon.
    them = not board.turn
    if not after.attackers(them, move.to_square):
        return False          # nothing was offered; the floor is the answer
    moved = board.piece_at(move.from_square)
    if moved is None:
        return False
    offered = PIECE_VALUE_CP.get(moved.piece_type, 0)
    taken = 0
    captured = board.piece_at(move.to_square)
    if captured is not None:
        taken = PIECE_VALUE_CP.get(captured.piece_type, 0)
    # Offering more than was won is the shape of a real sacrifice.
    return offered > taken


def forced_material_gain(
    board: chess.Board,
    move: chess.Move,
    *,
    give_up_below: Optional[int] = None,
    must_capture_on=None,
) -> Optional[int]:
    """Centipawns `move` wins against the opponent's BEST defence. Or None.

    None means the move could not be judged at all (not legal here). A
    negative number means the move loses material by force. `give_up_below`
    lets a caller stop as soon as the floor is known to be too low to matter,
    which is what makes an exhaustive ply 2 affordable.
    """
    me = board.turn
    if move not in board.legal_moves:
        return None
    base = material_balance(board, me)

    after_move = board.copy(stack=False)
    after_move.push(move)

    if after_move.is_checkmate():
        return MATE_GAIN
    # Opponent has no move and is not in check: I have stalemated myself out
    # of whatever I was winning. Material is all that is left.
    if not any(after_move.legal_moves):
        return material_balance(after_move, me) - base

    worst: Optional[int] = None
    for reply in after_move.legal_moves:
        after_reply = after_move.copy(stack=False)
        after_reply.push(reply)

        if after_reply.is_checkmate():
            # Their answer mates ME. Whatever the geometry promised, this move
            # is refuted, and nothing below needs checking.
            return -MATE_GAIN

        gain = material_balance(after_reply, me) - base
        if any(after_reply.legal_moves):
            if must_capture_on is None:
                gain += best_followup_capture(after_reply, me)
            else:
                # Attributable: only a capture on the motif's own squares
                # counts towards its payoff.
                gain += best_followup_capture_on(
                    after_reply, me, must_capture_on)

        if worst is None or gain < worst:
            worst = gain
            if give_up_below is not None and worst < give_up_below:
                return worst
    return worst


def proved_payoff_moves(
    board: chess.Board,
    candidates: List[chess.Move],
    *,
    min_gain: int = MIN_TACTIC_GAIN_CP,
) -> Dict[chess.Move, int]:
    """Of these candidate moves, the ones that force `min_gain` -- and by how much.

    The caller supplies the candidates from a geometry detector; this says
    which of them are worth anything. Order is preserved for determinism.
    """
    proved: Dict[chess.Move, int] = {}
    for move in candidates:
        gain = forced_material_gain(board, move, give_up_below=min_gain)
        if gain is not None and gain >= min_gain:
            proved[move] = gain
    return proved


__all__ = [
    "TACTIC_PAYOFF_VERSION",
    "MATE_GAIN",
    "MIN_TACTIC_GAIN_CP",
    "material_balance",
    "best_followup_capture",
    "forced_material_gain",
    "horizon_limited",
    "proved_payoff_moves",
]
